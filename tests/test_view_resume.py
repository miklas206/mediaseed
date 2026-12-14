import base64

from fastapi.testclient import TestClient

from mediaseed.app import create_app
from test_app import sign_in, PASSWORD


def test_new_session_restores_view_key_but_cannot_read_with_stale_tab_header(tmp_path):
    with TestClient(create_app(tmp_path, "http://testserver")) as client:
        sign_in(client)
        old = client.get("/api/auth/me")
        assert old.headers["Cache-Control"] == "no-store"
        assert len(base64.b64decode(old.json()["viewKey"])) == 32
        assert "viewKey" not in client.get("/api/auth/status").text
        assert client.post("/api/auth/logout", json={}).is_success
        assert client.get("/api/auth/me").status_code == 401
        auth = client.post("/api/auth/login", json={"username": "tester", "password": PASSWORD})
        client.headers["X-MediaSeed-Session"] = client.headers["X-MediaSeed-CSRF"]
        assert client.get("/api/auth/me").status_code == 401
        assert client.get("/api/storage").status_code == 401
        client.headers["X-MediaSeed-Session"] = auth.json()["csrf"]
        client.headers["X-MediaSeed-CSRF"] = auth.json()["csrf"]
        assert client.get("/api/auth/me").json()["viewKey"] == old.json()["viewKey"]
    with TestClient(create_app(tmp_path, "http://testserver")) as new:
        assert new.post("/api/auth/login", json={"username": "tester", "password": PASSWORD}).is_success
        assert new.get("/api/auth/me").json()["viewKey"] == old.json()["viewKey"]
    with TestClient(create_app(tmp_path / "second", "http://testserver")) as second:
        sign_in(second)
        assert second.get("/api/auth/me").json()["viewKey"] != old.json()["viewKey"]
