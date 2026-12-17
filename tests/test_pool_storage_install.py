"""Synthetic mergerfs branch layout. No live mounts, service actions or client."""
import errno
import importlib.util
import os
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest


@pytest.fixture
def ms():
    spec = importlib.util.spec_from_file_location(
        "pool", Path(__file__).parents[1] / "deploy/install_pool_rename.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def simulated_pool(tmp_path, monkeypatch, ms):
    branches = [tmp_path / name for name in ("first", "second", "third")]
    for root in branches:
        (root / "media").mkdir(parents=True)
    free = dict(zip(branches, [0, 40, 100]))
    monkeypatch.setattr(ms.shutil, "disk_usage", lambda root: SimpleNamespace(free=free[root]))
    return branches, free


@pytest.mark.parametrize("upgrade", [False, True])
def test_storage_preserves_original_data_and_permissions(ms, tmp_path, monkeypatch, upgrade):
    branches, free = simulated_pool(tmp_path, monkeypatch, ms)
    source, small, roomiest = branches
    if not upgrade:
        # A fresh host can run the boot helper before the app creates any paths.
        assert ms.prepare_pool_directories(source, branches, 20) == []
        free[source] = 45
    for rel in ms.APP_DIRS:
        (source / rel).mkdir(mode=0o700)
    original = source / ms.UPLOAD / "data" / "mediaupload.sqlite"
    with sqlite3.connect(original) as db:
        db.execute("CREATE TABLE history(id INTEGER)")
        db.execute("INSERT INTO history VALUES(5)")
    contents = original.read_bytes()
    item = source / ms.CONVERTED / ".incomplete" / "sample"
    item.write_bytes(b"synthetic only")
    os.chmod(source / ms.CONVERTED / ".incomplete", 0o2710)
    expected = list(map(str, ms.APP_DIRS))
    assert ms.prepare_pool_directories(source, branches, 20, preview=True) == expected
    assert not (roomiest / ms.UPLOAD).exists()
    assert ms.prepare_pool_directories(source, branches, 20) == expected
    assert ms.prepare_pool_directories(source, branches, 20) == []
    for rel in ms.APP_DIRS:
        assert ms.directory_access(source, rel) == ms.directory_access(roomiest, rel)
        assert not (small / rel).exists()
    assert not [p for p in roomiest.rglob("*") if p.is_file()]
    assert item.read_bytes() == b"synthetic only" and original.read_bytes() == contents
    with sqlite3.connect(original) as db:
        assert db.execute("SELECT id FROM history").fetchall() == [(5,)]


def test_storage_respects_reserve_and_checks_again_before_creating(ms, tmp_path, monkeypatch):
    branches, free = simulated_pool(tmp_path, monkeypatch, ms)
    (branches[0] / ms.UPLOAD).mkdir()
    with pytest.raises(OSError) as exc:
        ms.prepare_pool_directories(branches[0], branches, 100)
    assert exc.value.errno == errno.ENOSPC
    values = iter([0, 40, 100, 19])
    monkeypatch.setattr(ms.shutil, "disk_usage", lambda root: SimpleNamespace(free=next(values)))
    with pytest.raises(OSError) as exc:
        ms.prepare_pool_directories(branches[0], branches, 20)
    assert exc.value.errno == errno.ENOSPC
    assert not (branches[2] / ms.UPLOAD).exists()


def test_link_and_unexpected_capacity_do_not_redirect_writes(ms, tmp_path, monkeypatch):
    branches, _ = simulated_pool(tmp_path, monkeypatch, ms)
    outside = tmp_path / "outside"
    outside.mkdir()
    (branches[0] / ms.UPLOAD / "data").mkdir(parents=True)
    (branches[2] / ms.UPLOAD).symlink_to(outside, target_is_directory=True)
    with pytest.raises(OSError):
        ms.prepare_pool_directories(branches[0], branches, 20)
    assert not list(outside.iterdir())
    assert not (branches[1] / ms.UPLOAD).exists()


def test_storage_does_not_replace_preexisting_branches(ms, tmp_path, monkeypatch):
    branches, _ = simulated_pool(tmp_path, monkeypatch, ms)
    (branches[0] / ms.UPLOAD).mkdir(mode=0o700)
    (branches[2] / ms.UPLOAD).mkdir()
    (branches[2] / ms.UPLOAD).chmod(0o755)
    with pytest.raises(ValueError, match="Different access"):
        ms.prepare_pool_directories(branches[0], branches, 20)
    assert (branches[2] / ms.UPLOAD).stat().st_mode & 0o777 == 0o755


def test_non_path_preserving_pool_needs_no_changes(ms, tmp_path, monkeypatch):
    monkeypatch.setattr(ms, "control", lambda pool: ("control", b"true"))
    monkeypatch.setattr(ms.os, "getxattr", lambda *args: b"mfs")
    assert ms.ensure_pool_storage(tmp_path) == []
