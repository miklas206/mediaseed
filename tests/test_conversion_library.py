"""Synthetic library, transport and worker receipts. No user media."""

import asyncio
import json
import shutil
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from mediaseed.app import create_app
from mediaseed.conversion import Conversions, atomic, fingerprint
from mediaseed.conversion_library import Scan, Add, Skip, Restore, metadata, series_for
from mediaseed.conversion_originals import OriginalRemoval
from test_app import sign_in
from test_conversion import setup, HASH


def scan(m, folder=""):
    async def run():
        await m.library.start(Scan(location="local", folder=folder))
        await m.library.task

    asyncio.run(run())
    return m.library.listing("local", "first")


def add(m, rows):
    return asyncio.run(
        m.library.enqueue(
            Add(location="local", items=[r["id"] for r in rows], destination="local"),
            "first",
        )
    )


@pytest.fixture
def valid(monkeypatch):
    header = Mock(
        return_value={
            "videoBps": 24_000_000,
            "totalBps": 27_100_000,
            "codec": "hevc",
            "height": 1080,
        }
    )
    monkeypatch.setattr("mediaseed.conversion_library.metadata", header)
    return header


def test_inventory_cache_is_bounded_to_approved_videos_and_refreshes_when_changed(
    setup, valid
):
    m, root, *_ = setup
    for folder in ("media", "Seedingmappe", ".incomplete", ".private", "other"):
        f = root / folder / "ignored.mkv"
        f.parent.mkdir()
        f.write_bytes(b"ignored")
    (root / "other/.mediaseed-converted.json").write_text("{}")
    (root / "link.mp4").symlink_to(root / "Release/Film.mkv")
    (root / "dir").symlink_to(root / "Release")
    first = scan(m)
    assert first["total"] == first["counts"]["remaining"] == 1
    assert first["rows"][0]["header"]["videoBps"] == 24_000_000
    assert str(root) not in json.dumps(first) and "identity" not in first["rows"][0]
    scan(m)
    assert valid.call_count == 1
    (root / "Release/Film.mkv").write_bytes(b"changed")
    latest = scan(m)
    assert valid.call_count == 2
    assert latest["rows"][0]["id"] != first["rows"][0]["id"]
    with pytest.raises(HTTPException):
        add(m, first["rows"])
    for folder in ["media", "..", "dir", ".private", ".incomplete", "/tmp"]:
        with pytest.raises(HTTPException):
            scan(m, folder)


@pytest.mark.parametrize("kind", ["file", "series", "folder"])
def test_skip_persists_across_refresh_and_is_scoped_to_user_and_show(
    setup, kind, valid
):
    m, root, queue, _, _, db = setup

    def episode(show, season, episode):
        p = (
            root
            / show
            / ("Season " + str(season))
            / f"{show}.S{season:02d}E{episode:02d}.mp4"
        )
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"video")

    episode("North", 1, 1)
    episode("North", 2, 1)
    episode("South", 1, 1)
    item = next(r for r in scan(m)["rows"] if r["name"].startswith("North/Season 1"))
    m.library.skip(Skip(kind=kind, location="local", item=item["id"]), "first")
    episode("North", 1, 2)
    m = Conversions(db, m.qbit, m.storage, m.cleanup, queue)
    current = scan(m)
    expected = {"file": 1, "series": 3, "folder": 2}[kind]
    assert (
        current["counts"]["skipped"] == expected
        and current["counts"]["remaining"] == 5 - expected
    )
    assert m.library.listing("local", "second")["counts"]["remaining"] == 5
    with pytest.raises(HTTPException):
        add(m, [item])
    body = Restore(location="local", rule=current["rules"][0]["id"])
    with pytest.raises(HTTPException):
        m.library.restore(body, "second")
    m.library.restore(body, "first")
    assert m.library.listing("local", "first")["counts"]["remaining"] == 5


def test_queue_receipt_restart_and_history_cleanup_do_not_recommend_completed_movie(
    setup, valid
):
    m, root, queue, row, calls, db = setup
    row["content_path"] = "/downloads/Release"
    item = scan(m)["rows"]
    result = add(m, item)
    job = m.records()[0]
    assert result == {"queued": 1, "jobs": [job["id"]]}
    assert m.library.listing("local", "first")["counts"]["queued"] == 1
    with pytest.raises(HTTPException):
        m.guard("/api/v2/torrents/delete", {"hashes": HASH})
    with pytest.raises(HTTPException):
        add(m, item)
    with pytest.raises(HTTPException):
        m.library.skip(Skip(location="local", item=item[0]["id"], kind="file"), "first")
    (queue / (job["id"] + ".request.json")).unlink()
    asyncio.run(m.tick())
    assert (queue / (job["id"] + ".request.json")).exists()
    work = Path(job["work"]) / "result"
    work.mkdir()
    video = work / job["files"][0]["output"]
    video.write_bytes(b"compressed")
    sub = work / job["companions"][0]["output"]
    sub.write_bytes((root / "Release/Film.da.srt").read_bytes())
    atomic(
        work / ".mediaseed-converted.json",
        dict(
            id=job["id"],
            verified=True,
            audioVerified=True,
            measured=[{"audioCount": 1}],
            files=[video.name],
            identities={video.name: fingerprint(video)},
            companionIdentities={sub.name: fingerprint(sub)},
            audioAc3Backup=True,
        ),
    )
    atomic(queue / (job["id"] + ".status.json"), dict(id=job["id"], state="ready"))
    asyncio.run(m.tick())
    assert m.records()[0]["status"] == "complete"
    with pytest.raises(HTTPException):
        OriginalRemoval(m).job(job["id"])
    assert (Path(job["destination"]) / video.name).read_bytes() == b"compressed"
    assert (root / "Release/Film.mkv").read_bytes() == b"x" * 1000
    assert (root / "Release/Film.da.srt").read_bytes() == b"subtitle original"
    m.clear_history()
    restarted = Conversions(db, m.qbit, m.storage, m.cleanup, queue)
    assert restarted.visible_records() == []
    result = scan(restarted)
    assert result["counts"]["complete"] == 1 and result["rows"] == []
    assert (
        restarted.library.listing("local", "first", "complete")["rows"][0]["name"]
        == item[0]["name"]
    )
    assert all(method == "GET" for _, method, _ in calls)
    (root / "Release/Film.mkv").write_bytes(b"new film")
    assert scan(restarted)["counts"]["remaining"] == 1


def test_errors_and_cancellation_preserve_source_and_reopen_queue(setup, valid):
    m, root, queue, *_ = setup
    items = scan(m)["rows"]
    add(m, items)
    job = m.records()[0]
    atomic(queue / (job["id"] + ".status.json"), dict(id=job["id"], state="ready"))
    asyncio.run(m.tick())
    assert m.library.listing("local", "first", "queued")["counts"]["failed"] == 1
    asyncio.run(m.cancel(job["id"]))
    assert m.library.listing("local", "first")["counts"]["remaining"] == 1
    assert (root / "Release/Film.mkv").exists()


def test_unsafe_queue_requests_collisions_and_torrent_in_progress_have_no_side_effects(
    setup, valid
):
    m, root, queue, row, *_ = setup
    with pytest.raises(ValidationError):
        Add(location="local", items=["../film"], destination="local")
    items = scan(m)["rows"]
    with pytest.raises(HTTPException):
        add(m, items * 2)
    (root / "Release/Film.mkv").write_bytes(b"changed")
    with pytest.raises(HTTPException):
        add(m, items)
    items = scan(m)["rows"]
    row.update(content_path="/downloads/Release", progress=0.2)
    with pytest.raises(HTTPException):
        add(m, items)
    row.update(progress=1)
    (root / "Other").mkdir()
    (root / "Other/Film.mkv").write_bytes(b"another film")
    with pytest.raises(HTTPException):
        add(m, scan(m)["rows"])
    assert m.records() == [] and not list(queue.glob("*.request.json"))


def test_scan_is_explicit_csrf_required_and_worker_is_optional(tmp_path, monkeypatch):
    root = tmp_path / "downloads"
    root.mkdir()
    monkeypatch.delenv("MEDIASEED_CONVERSION_QUEUE", raising=False)
    app = create_app(tmp_path, "http://testserver", downloads_dir=root)
    path = "/api/conversions/library"
    with TestClient(app) as c:
        assert c.get(path + "?location=local").status_code == 401
        sign_in(c)
        assert c.get(path + "?location=local").json()["at"] is None
        assert (
            c.post(
                path + "/scan",
                json={"location": "local"},
                headers={"X-MediaSeed-CSRF": "bad"},
            ).status_code
            == 403
        )
        assert (
            c.post(
                path + "/scan", json={"location": "local", "folder": "../"}
            ).status_code
            == 422
        )
        assert c.post(path + "/scan", json={"location": "local"}).status_code == 200
        assert c.get(path + "?location=local").json()["ready"] is False
        assert (
            c.post(
                path + "/queue",
                json={"location": "local", "destination": "local", "items": ["1" * 64]},
            ).status_code
            == 409
        )


def test_series_key_handles_bare_episode_and_different_shows():
    assert (
        series_for("Mole/Sæson 1/S01E01.mkv")
        == series_for("Mole/Sæson 2/S02E01.mkv")
        == "Mole"
    )
    assert series_for("Mole.S01E01.mkv") == series_for("Mole.2x01.mp4") == "Mole"
    assert series_for("Movie (2026).mp4") == series_for("S01E01.mkv") == ""


@pytest.mark.skipif(
    not all(shutil.which(n) for n in ("ffmpeg", "ffprobe")),
    reason="media tools unavailable",
)
def test_real_probe_measures_video_and_total_without_sending_the_file(tmp_path):
    p = tmp_path / "video.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=128x72:duration=2",
            "-c:v",
            "mpeg4",
            "-threads",
            "1",
            str(p),
        ],
        check=True,
    )
    data = metadata(p, fingerprint(p))
    assert data["videoBps"] > 0 and data["totalBps"] > data["videoBps"]
    assert data["duration"] == 2 and data["height"] == 72


def test_close_during_measurement_preserves_inventory_and_recovers_on_rescan(
    setup, valid, monkeypatch
):
    m, root, *_ = setup
    import threading

    gate = threading.Event()
    entered = threading.Event()
    original = m.library.measure

    def waiting(*args):
        entered.set()
        gate.wait(4)

    monkeypatch.setattr(m.library, "measure", waiting)

    async def close():
        await m.library.start(Scan(location="local"))
        assert await asyncio.to_thread(entered.wait, 3)
        with pytest.raises(HTTPException):
            await m.library.start(Scan(location="local"))
        await m.library.close()
        gate.set()

    asyncio.run(close())
    assert m.library.listing("local", "first")["counts"]["pending"] == 1
    monkeypatch.setattr(m.library, "measure", original)
    assert scan(m)["counts"]["pending"] == 0


def test_measurement_errors_are_explicit_and_retried_and_lists_are_paginated(
    setup, valid
):
    m, root, *_ = setup
    valid.side_effect = ValueError()
    for i in range(38):
        (root / f"Film {i}.mkv").write_bytes(b"v" * (i + 1))
    first = scan(m)
    assert (
        first["counts"]["unknown"] == 39
        and len(first["rows"]) == 30
        and first["pages"] == 2
    )
    assert len(m.library.listing("local", "first", page=2)["rows"]) == 9
    assert (
        m.library.listing("local", "first", query="film 3", order="size")["rows"][0][
            "bytes"
        ]
        == 38
    )
    valid.side_effect = None
    assert scan(m)["counts"]["unknown"] == 0
    assert valid.call_count == 78


def test_disallowed_subfolder_source_and_substitution_preserve_files(setup, valid):
    m, root, *_ = setup
    marker = root / "Release/.mediaseed-converted.json"
    marker.write_text("{}")
    assert scan(m)["total"] == 0
    with pytest.raises(HTTPException):
        scan(m, "Release")
    marker.unlink()
    original = scan(m)["rows"]
    replacement = root.with_name("before")
    root.rename(replacement)
    root.mkdir()
    assert m.library.listing("local", "first")["at"] is None
    with pytest.raises(HTTPException):
        add(m, original)
    assert (replacement / "Release/Film.mkv").is_file()


def test_library_archives_source_nfo_separately(setup, valid):
    from mediaseed.conversion_nfo import archived
    manager, root, *_ = setup
    (root / "Release/Film.nfo").write_bytes(b"source")
    (root / "Release/Film.jpg").write_bytes(b"image")
    add(manager, scan(manager)["rows"])
    job = manager.records()[0]
    assert archived(manager.database, job['id'], 'Film.mkv') == [('Film.nfo', b'source')]
    assert [f['name'] for f in job['companions']] == ['Film.da.srt']
    assert '_source_nfos' not in job
