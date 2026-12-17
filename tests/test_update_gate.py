"""Synthetic update, conversion and upload races; never start a client or tunnel."""

import hmac
import sqlite3
import time

from fastapi.testclient import TestClient
from mediaseed.app import create_app
from test_app import sign_in


def test_gate_counts_active_work_and_seals_intake_during_installation(
    tmp_path, monkeypatch
):
    token = b"synthetic-only" * 4
    path = tmp_path / "key"
    path.write_bytes(token)
    monkeypatch.setenv("MEDIASEED_VPN_TOKEN_FILE", str(path))
    app = create_app(tmp_path, "http://testserver")
    client = TestClient(app)
    sign_in(client)
    endpoint = "/api/hub/maintenance"

    def post(action="check", app="mediaseed", owner="a" * 32, age=0, key=token):
        at = int(time.time()) - age
        data = {"action": action, "owner": owner, "app": app, "at": at}
        message = f"mediahub-maintenance-v1:{app}:{action}:{owner}:{at}"
        signature = hmac.digest(key, message.encode(), "sha256").hex()
        return client.post(endpoint, json=data, headers={"X-MediaHub-Job": signature})

    assert post("hold", age=90).status_code == 403
    assert post("hold", key=b"wrong").status_code == 403
    assert post("hold", owner="bad").status_code == 422
    assert post().json() == {"held": False, "blockers": {}}
    with sqlite3.connect(tmp_path / "mediaseed.sqlite") as db:
        for index, state in enumerate(
            ["queued", "encoding", "error", "complete", "cancelled"]
        ):
            db.execute(
                "INSERT INTO media_conversions VALUES(?,?,?,?)",
                (str(index), 1, state, '{"name":"secret filename"}'),
            )
        db.execute("INSERT INTO torrent_moves VALUES ('move',1,'queued','{}')")
    with app.state.native_uploader.database() as db:
        db.execute("INSERT INTO upload_jobs VALUES ('id','user','working','{}',1)")
    reply = post("hold")
    assert reply.json() == {
        "held": False,
        "blockers": {"conversions": 2, "moves": 1, "uploads": 1},
    }
    assert "secret" not in reply.text
    with sqlite3.connect(tmp_path / "mediaseed.sqlite") as db:
        db.execute("UPDATE media_conversions SET status='complete'")
        db.execute("UPDATE torrent_moves SET status='complete'")
    assert post("hold").json()["blockers"] == {"uploads": 1}
    with app.state.native_uploader.database() as db:
        db.execute("UPDATE upload_jobs SET state='complete'")
    with app.state.update_gate.admission():
        assert post("hold").json()["blockers"] == {"requests": 1}
    assert post("hold").json() == {"held": True, "blockers": {}}
    assert post("hold", owner="b" * 32).json()["blockers"] == {"maintenance": 1}
    assert post("hold", app="mediavpn").json()["blockers"] == {"maintenance": 1}
    post("release", app="mediavpn")
    assert client.get("/api/storage").is_success
    assert (
        client.post(
            "/api/torrents", json={"url": "magnet:?xt=urn:btih:" + "a" * 40}
        ).status_code
        == 409
    )
    assert post("hold").json()["held"] is True
    post("release")
    assert not app.state.update_gate.held
    assert post("hold", app="mediavpn").json()["held"]
    app.state.update_gate.until = time.monotonic() - 0.1
    assert post("hold").json()["held"]
    assert client.post("/api/auth/logout", json={}).is_success


def test_vpn_update_waits_for_downloads_and_frees_failed_lease(tmp_path):
    import httpx
    import pytest
    from fastapi import FastAPI, HTTPException
    from unittest.mock import AsyncMock, Mock
    from mediaseed.update_gate import install_update_gate

    token = b"synthetic-only" * 4
    path = tmp_path / "key"
    path.write_bytes(token)
    app = FastAPI()
    app.state.native_uploader = None
    status = AsyncMock(return_value={"downloadsEnabled": True})
    torrents = AsyncMock(
        side_effect=[
            httpx.Response(
                200,
                json=[
                    {"state": state}
                    for state in [
                        "downloading",
                        "forcedDL",
                        "metaDL",
                        "pausedDL",
                        "stalledDL",
                    ]
                ],
            ),
            httpx.Response(200, json=[{}]),
            httpx.Response(200, json=[]),
        ]
    )
    gate = install_update_gate(app, None, path, status, torrents)
    gate.counts = Mock(side_effect=lambda *args: {})
    client = TestClient(app)

    def hold():
        at = int(time.time())
        owner = "a" * 32
        data = {"action": "hold", "owner": owner, "app": "mediavpn", "at": at}
        message = f"mediahub-maintenance-v1:mediavpn:hold:{owner}:{at}"
        signature = hmac.digest(token, message.encode(), "sha256").hex()
        return client.post(
            "/api/hub/maintenance", json=data, headers={"X-MediaHub-Job": signature}
        )

    assert hold().json() == {"held": False, "blockers": {"downloads": 3}}
    assert not gate.held
    assert hold().status_code == 503
    assert not gate.held
    assert hold().json() == {"held": True, "blockers": {}}
    with pytest.raises(HTTPException) as exc, gate.admission():
        raise AssertionError("A new RSS job slipped into a reserved update")
    assert exc.value.status_code == 409
    assert hold().json()["held"] is True
    assert torrents.await_count == 3


def test_unreadable_upload_queue_never_grants_maintenance(tmp_path, monkeypatch):
    token = b"synthetic-only" * 4
    path = tmp_path / "key"
    path.write_bytes(token)
    monkeypatch.setenv("MEDIASEED_VPN_TOKEN_FILE", str(path))
    app = create_app(tmp_path, "http://testserver")
    client = TestClient(app)

    def unavailable():
        raise sqlite3.OperationalError("private path")

    monkeypatch.setattr(app.state.native_uploader, "database", unavailable)
    for action in ("hold", "check"):
        now, owner = int(time.time()), "d" * 32
        message = f"mediahub-maintenance-v1:mediaseed:{action}:{owner}:{now}"
        signature = hmac.digest(token, message.encode(), "sha256").hex()
        response = client.post(
            "/api/hub/maintenance",
            json={"action": action, "owner": owner, "app": "mediaseed", "at": now},
            headers={"X-MediaHub-Job": signature},
        )
        assert response.status_code == 503
        assert "write access" in response.json()["detail"]
        assert "private path" not in response.text
        assert not app.state.update_gate.held
