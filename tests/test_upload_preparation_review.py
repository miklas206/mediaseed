"""Synthetic jobs only. No tracker or media service is contacted."""

import json
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient

from mediaseed.app import create_app
from mediaseed.upload_engine import preparation_review as review

BASE = "/api/upload/upload-helper"
ACCOUNT = {"username": "tester", "password": "synthetic-password-only"}
TOKEN = "test-app-key-" + "x" * 48
HEADERS = {}
MOVIE = "Skagen.2026.1080p.WEB-DL.H264.mkv"
BODY = {
    "title": "Skagen.2026.1080p.WEB-DL.H264",
    "tmdb": 12,
    "location": "src",
    "videos": [MOVIE],
    "source_credit": "Synthetic film",
    "media_mode": "copy",
    "profile": "generic",
    "source_service": "none",
    "screenshots": False,
    "destination_location": "movies",
    "destination_name": "Skagen",
    "include_nfo": True,
    "torrent_mode": "local",
    "announce": "https://tracker.invalid/announce/private-synthetic",
}


def fixture(root, monkeypatch):
    folder = root / "source"
    exports = root / "exports"
    if not folder.exists():
        folder.mkdir()
        (folder / MOVIE).write_bytes(b"synthetic film data")
        exports.mkdir()
    sources = json.dumps([{"id": "src", "label": "Kilde", "path": str(folder)}])
    destinations = json.dumps(
        [
            {
                "id": "movies",
                "label": "Film",
                "path": str(exports),
                "clientPath": "/downloads/media/movies",
            }
        ]
    )
    monkeypatch.setenv("MEDIASEED_UPLOAD_SOURCE_ROOTS", sources)
    monkeypatch.setenv("MEDIASEED_UPLOAD_DESTINATION_ROOTS", destinations)
    app = create_app(root / "data", "http://testserver", downloads_dir=folder)
    helper = app.state.native_uploader.helper
    monkeypatch.setattr(
        helper,
        "capabilities",
        lambda: {"mediainfo": True, "ffmpeg": True, "mkvmerge": True},
    )
    tracks = [
        {"@type": "General", "Format": "Matroska", "Duration": "1"},
        {"@type": "Video", "Format": "AVC", "Width": "1920", "Height": "1080"},
    ]
    monkeypatch.setattr(
        "mediaseed.upload_engine.upload_helper.command",
        lambda args, **kw: (
            json.dumps({"media": {"track": tracks}})
            if "--Output=JSON" in args
            else "Synthetic report"
        ),
    )
    monkeypatch.setattr(
        helper.metadata,
        "details",
        lambda body: {
            "status": "ok",
            "kind": "movie",
            "tmdb": 12,
            "title": "Skagen",
            "overview": "Synthetic film",
        },
    )
    monkeypatch.setattr(helper.metadata, "release", lambda name: {"status": "unknown"})
    return app, helper, folder / MOVIE, exports


def sign_in(client, fresh=True):
    if fresh:
        assert client.post("/api/auth/setup", json=ACCOUNT).status_code == 200
    assert client.post("/api/auth/login", json=ACCOUNT).status_code == 200
    assert client.post(BASE + "/review", json=BODY).status_code == 403
    current = client.get("/api/auth/me").json()
    assert client.get("/healthz").json()["version"] == current["version"]
    client.headers["X-MediaSeed-CSRF"] = current["csrf"]


def test_preparation_reviews_access_capacity_and_stale_sources(tmp_path, monkeypatch):
    app, _helper, original, exports = fixture(tmp_path, monkeypatch)
    with TestClient(app, headers=HEADERS) as client:
        sign_in(client)
        result = client.post(BASE + "/review", json=BODY)
        assert result.status_code == 200, result.text
        check = result.json()
        assert (
            "private-synthetic" not in result.text and str(tmp_path) not in result.text
        )
        assert check["items"][0]["filename"] == MOVIE
        assert check["items"][0]["destination"] == "Film / Skagen"
        assert check["requiredBytes"] >= 1024**3 + original.stat().st_size
        assert not list(exports.iterdir())
        with monkeypatch.context() as patch:
            patch.setattr(
                review.shutil, "disk_usage", lambda _: SimpleNamespace(free=100)
            )
            assert client.post(BASE + "/review", json=BODY).status_code == 409
            assert client.post(BASE, json=BODY).status_code == 409
        with monkeypatch.context() as patch:
            access = review.os.access
            patch.setattr(
                review.os,
                "access",
                lambda path, *a, **kw: (
                    False if path == exports else access(path, *a, **kw)
                ),
            )
            assert client.post(BASE + "/review", json=BODY).status_code == 409
        original.write_bytes(b"changed")
        assert (
            client.post(BASE + "?approved=" + check["review"], json=BODY).status_code
            == 409
        )
        assert not list(exports.iterdir())
        assert not client.get(BASE).json()["jobs"]


def interrupt(tmp_path, monkeypatch):
    app, helper, _original, _exports = fixture(tmp_path, monkeypatch)
    with TestClient(app, headers=HEADERS) as client:
        sign_in(client)
        helper.stop()
        result = client.post(BASE, json=BODY)
        assert result.status_code == 202, result.text
        identifier = result.json()["id"]
        with helper.database() as db:
            db.execute(
                "UPDATE upload_jobs SET state='working' WHERE id=?", (identifier,)
            )
    return BASE + "/" + identifier + "/resume"


def test_resume_preserves_partial_copy_and_rejects_repeated_submission(
    tmp_path, monkeypatch
):
    path = interrupt(tmp_path, monkeypatch)
    partial = tmp_path / "exports/Skagen" / MOVIE
    partial.parent.mkdir()
    partial.write_bytes(b"partial")
    app, helper, original, exports = fixture(tmp_path, monkeypatch)
    with TestClient(app, headers=HEADERS) as client:
        sign_in(client, False)
        state = client.get(BASE)
        assert "private-synthetic" not in state.text
        assert state.json()["jobs"][0]["canResume"]
        result = client.post(path, json={})
        assert result.status_code == 200, result.text
        confirmation = result.json()
        assert (
            confirmation["redirected"]
            and "Genoptaget" in confirmation["items"][0]["destination"]
        )
        assert len(client.get(BASE).json()["jobs"]) == 1
        approved = path + "?approved=" + confirmation["review"]
        assert client.post(path + "?approved=invalid", json={}).status_code == 409
        job = client.post(approved, json={})
        assert job.status_code == 200, job.text
        assert client.post(approved, json={}).status_code == 409
        for _ in range(120):
            row = client.get(BASE + "/" + job.json()["id"]).json()
            if row["state"] not in ("working", "queued"):
                break
            time.sleep(0.025)
        assert row["state"] == "done", row.get("message")
        assert partial.read_bytes() == b"partial"
        assert (
            next(exports.glob("Genoptaget-*/*.mkv")).read_bytes()
            == original.read_bytes()
            == b"synthetic film data"
        )
        assert client.get(BASE).json()["jobs"][0]["missingAttachments"] == []
        nfo = helper.data / "upload-helper" / row["id"] / "captain-quack.nfo"
        nfo.unlink()
        assert client.get(BASE).json()["jobs"][0]["missingAttachments"] == ["NFO"]
        assert client.get(BASE + "/" + row["id"] + "/download").status_code == 200


def test_resume_stops_on_source_change_and_forget_removes_private_request(
    tmp_path, monkeypatch
):
    path = interrupt(tmp_path, monkeypatch)
    app, helper, original, exports = fixture(tmp_path, monkeypatch)
    original.write_bytes(b"changed")
    with TestClient(app, headers=HEADERS) as client:
        sign_in(client, False)
        assert client.post(path, json={}).status_code == 409
        assert not list(exports.iterdir())
        assert client.delete(path.removesuffix("/resume")).status_code == 200
        assert client.post(path, json={}).status_code == 404
        with helper.database() as db:
            assert not db.execute("SELECT id FROM upload_queue").fetchall()
        assert original.read_bytes() == b"changed"
