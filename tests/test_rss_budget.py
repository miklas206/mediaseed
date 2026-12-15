"""Feed reservations use the actual SQLite schema and synthetic qBittorrent inventory."""

import asyncio
import json
import os
import sqlite3
from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_app import sign_in

from mediaseed.app import create_app
from mediaseed.cleanup import source_hashes
from mediaseed.rss_budget import MAX_BYTES, allocated_bytes, install_budget_api
from mediaseed.rss_worker import RssWorker
from mediaseed.storage import Storage
from mediaseed.update_gate import UpdateGate


def torrent(name, size):
    return f"d4:infod6:lengthi{size}e4:name{len(name)}:{name}12:piece lengthi16384e6:pieces20:aaaaaaaaaaaaaaaaaaaaee".encode()


class Environment:
    def __init__(self, tmp):
        self.target = tmp / "downloads"
        self.target.mkdir()
        self.data = tmp / "rss.sqlite"
        self.feeds = []
        self.entries = {}
        self.clients = []
        self.calls = []
        self.offline = False
        self.lost = False
        self.storage = Storage(self.target, "[]")
        self.live = False
        self.worker = self.restart()

    @contextmanager
    def database(self):
        with sqlite3.connect(self.data) as db:
            yield db

    def restart(self):
        self.worker = RssWorker(
            self.database, lambda _: self.feeds, self.request, self.vpn, self.storage
        )
        return self.worker

    def feed(self, name, sizes):
        code = chr(97 + len(self.feeds)) * 24
        url = "https://nordicbytes.org/rss/" + name
        feed = {
            "id": code,
            "url": url,
            "name": name,
            "enabled": True,
            "location": "local",
            "folder": "",
        }
        self.feeds.append(feed)
        articles = []
        for i, size in enumerate(sizes):
            key = name + str(i)
            articles.append(
                {
                    "id": key,
                    "title": key,
                    "torrentURL": "https://nordicbytes.org/torrents/download/" + key,
                    "contentlength": "1",
                }
            )
            self.entries[key] = torrent(key, size) if size else b"invalid"
        self.entries["MediaSeed-RSS-" + code] = {"url": url, "articles": articles}
        return feed

    async def vpn(self):
        return {"downloadsEnabled": not self.offline}

    async def request(self, path, method="GET", payload=None, files=None):
        if path.endswith("/items"):
            return httpx.Response(
                200, json={k: v for k, v in self.entries.items() if isinstance(v, dict)}
            )
        if path.endswith("/torrent"):
            key = payload["url"].split("/")[-1]
            self.calls.append(("metadata", key))
            return httpx.Response(200, content=self.entries[key])
        if path.endswith("/info"):
            self.calls.append(("count", ""))
            assert payload["limit"] > 500
            return httpx.Response(200, json=self.clients)
        if path.endswith("/add"):
            data = files["torrents"][1]
            meta = source_hashes(content=data, include_metadata=True)
            identifier = meta["hashes"][0]
            assert payload["stopped"] == "true"
            if self.worker.budget.config()[0] is not None:
                with self.database() as db:
                    assert db.execute(
                        "SELECT COUNT(*) FROM rss_reservations WHERE size=?",
                        (meta["size"],),
                    ).fetchone()[0]
            self.calls.append(("add", meta["name"]))
            if self.lost:
                raise httpx.TimeoutException("unverified")
            if self.live:
                self.clients.append(
                    {
                        "hash": identifier,
                        "download_path": "/downloads/.incomplete",
                        "save_path": "/downloads",
                        "amount_left": meta["size"],
                        "state": "stoppedDL",
                    }
                )
            return httpx.Response(
                200,
                json={
                    "success_count": 1,
                    "failure_count": 0,
                    "added_torrent_ids": [identifier],
                },
            )
        assert path.endswith(("/start", "/topPrio"))
        self.calls.append((path.split("/")[-1], payload["hashes"]))
        return httpx.Response(204)

    def report(self):
        return asyncio.run(self.worker.budget.report(self.feeds, self.worker.revision))

    def tick(self):
        asyncio.run(self.worker.tick())

    def additions(self):
        return [v for k, v in self.calls if k == "add"]


@pytest.mark.parametrize("bad", [0, -1, False, True, 1.2, "5", MAX_BYTES + 1])
def test_budget_input_is_strict_and_admin_only(tmp_path, bad):
    app = create_app(tmp_path, "http://testserver")
    client = TestClient(app)
    assert client.get("/api/rss-budget").status_code == 401
    sign_in(client)
    assert client.put("/api/rss-budget", json={"limitBytes": bad}).status_code == 422
    assert (
        client.put(
            "/api/rss-budget", json={"limitBytes": 200, "erase": True}
        ).status_code
        == 422
    )
    assert client.put("/api/rss-budget", json={}).status_code == 422
    assert client.get("/api/rss-budget").json() == {
        "state": "off",
        "limitBytes": None,
        "waiting": [],
    }


def test_migrate_without_changing_enabled_choice_or_credentials(tmp_path):
    app = create_app(tmp_path, "http://testserver")
    client = TestClient(app)
    sign_in(client)
    source = {
        "name": "Test",
        "url": "https://nordicbytes.org/rss/123?passkey=secret-test",
    }
    key = client.post("/api/feeds", json=source).json()["id"]
    with sqlite3.connect(tmp_path / "mediaseed.sqlite") as db:
        raw = json.loads(
            db.execute("SELECT payload FROM settings WHERE id=?", (key,)).fetchone()[0]
        )
        raw["enabled"] = True
        db.execute("UPDATE settings SET payload=? WHERE id=?", (json.dumps(raw), key))
    for value in (1024**3, 2 * 1024**4, None):
        response = client.put("/api/rss-budget", json={"limitBytes": value})
        assert response.status_code == 200 and response.json()["limitBytes"] == value
        assert "secret-test" not in response.text and "hashes" not in response.text
        assert response.json()["state"] == ("off" if value is None else "unavailable")
        worker = create_app(tmp_path, "http://testserver").state.rss_worker
        assert worker.budget.config()[0] == value
        assert (
            worker.rows("feeds")[0]["url"] == source["url"]
            and worker.rows("feeds")[0]["enabled"]
        )


def test_two_feeds_skip_large_report_exact_bytes_then_retry_on_restart(tmp_path):
    env = Environment(tmp_path)
    env.feed("First", [650, 700])
    env.feed("Second", [200])
    env.worker.budget.configure(1000)
    env.tick()
    assert env.additions() == ["First0", "Second0"]
    assert len([1 for k, v in env.calls if k == "start"]) == 2
    assert env.report()["waiting"][0]["missingBytes"] == 550
    env.restart()
    env.tick()
    report = env.report()
    assert report["reservedBytes"] == 850 and report["availableBytes"] == 150
    assert report["waiting"][0]["missingBytes"] == 550
    assert report["waiting"][0]["feed"] == "First"
    assert report["pending"] == 2
    assert all(f["enabled"] for f in env.feeds)
    assert "private" not in str(report) and "nordicbytes" not in str(report)
    with env.database() as db:
        assert db.execute("SELECT COUNT(*) FROM rss_history").fetchone()[0] == 4
    env.worker.budget.configure(1550)
    env.tick()
    assert env.additions() == ["First0", "Second0", "First1"]
    assert env.report()["reservedBytes"] == 1550
    assert env.report()["state"] == "full" and not env.report()["waiting"]


def test_uncertain_import_never_reuses_reserved_bytes_or_sends_duplicate(tmp_path):
    env = Environment(tmp_path)
    env.feed("Lost", [800])
    env.feed("Next", [300])
    env.lost = True
    env.worker.budget.configure(1000)
    env.tick()
    env.lost = False
    env.restart()
    env.tick()
    assert env.additions() == ["Lost0"]
    assert env.report()["reservedBytes"] == 800
    assert env.report()["waiting"][0]["missingBytes"] == 100
    env.clients = [
        {
            "hash": "d" * 40,
            "infohash_v1": source_hashes(content=env.entries["Lost0"])[0],
            "amount_left": 500,
            "completed": 300,
            "state": "stoppedDL",
            "download_path": "/downloads/.incomplete",
        }
    ]
    env.tick()
    report = env.report()
    assert (report["usedBytes"], report["reservedBytes"], report["pending"]) == (
        300,
        500,
        0,
    )
    env.clients = []
    env.tick()
    assert env.additions() == ["Lost0", "Next0"]


def test_two_independent_workers_cannot_reserve_one_slot(tmp_path):
    env = Environment(tmp_path)
    first, second = env.feed("First", [600]), env.feed("Other", [600])
    a = env.worker
    a.budget.configure(1000)
    b = env.restart()

    async def scenario():
        await asyncio.gather(
            a.process(first, env.entries), b.process(second, env.entries)
        )

    asyncio.run(scenario())
    assert len(env.additions()) == 1
    assert env.report()["reservedBytes"] == 600
    assert env.report()["waiting"][0]["missingBytes"] == 200


def test_limit_is_opt_in_and_does_not_query_client_when_disabled(tmp_path):
    env = Environment(tmp_path)
    env.feed("Legacy", [150])
    env.tick()
    assert env.additions() == ["Legacy0"] and env.report()["state"] == "off"
    assert ("count", "") not in env.calls


def test_metadata_bounds_cannot_starve_small_later_entry(tmp_path):
    env = Environment(tmp_path)
    env.feed("Large", [2000] * 8 + [100])
    env.feed("Small", [100])
    env.worker.budget.configure(1000)
    env.tick()
    assert (
        len([i for k, i in env.calls if k == "metadata"]) == 6 and not env.additions()
    )
    env.restart()
    env.tick()
    assert env.additions() == ["Small0", "Large8"]


def test_unknown_metadata_and_offline_inventory_do_not_consume_history(tmp_path):
    env = Environment(tmp_path)
    env.feed("Unknown", [None, 150])
    env.worker.budget.configure(1000)
    env.clients = [
        {
            "hash": "b" * 40,
            "download_path": "/downloads/.incomplete",
            "state": "metaDL",
            "amount_left": 0,
        }
    ]
    env.tick()
    assert not env.additions() and env.report()["state"] == "unavailable"
    with env.database() as db:
        assert not db.execute("SELECT 1 FROM rss_history").fetchone()
    env.clients = []
    env.tick()
    assert env.additions() == ["Unknown1"]
    assert env.report()["waiting"][0]["reason"] == "unknown_size"
    env.offline = True
    assert env.report()["state"] == "unavailable"


def test_real_staging_count_manual_paused_hardlinks_and_unsafe_paths(tmp_path):
    env = Environment(tmp_path)
    env.worker.budget.configure(10**7)
    sub = env.target / "other"
    staging = sub / ".incomplete"
    staging.mkdir(parents=True)
    file = staging / "buffer"
    file.write_bytes(b"a" * 4096)
    os.link(file, staging / "again")
    (sub / "completed").write_bytes(b"b" * 6000)
    env.clients = [
        {
            "hash": "b" * 40,
            "state": "stoppedDL",
            "download_path": "/downloads/other/.incomplete",
            "amount_left": 200,
        }
    ]
    observed = file.stat().st_blocks * 512
    assert allocated_bytes([sub, sub]) == observed
    report = env.report()
    assert report["usedBytes"] == observed and report["reservedBytes"] == 200
    (staging / "link").symlink_to(tmp_path)
    assert env.report()["state"] == "unavailable"


def test_drop_to_smaller_budget_does_not_start_pending_or_change_paused_choice(
    tmp_path,
):
    env = Environment(tmp_path)
    feed = env.feed("Wait", [400])
    env.worker.budget.configure(1000)
    env.live = True

    class Cleanup:
        def public(self, key):
            return {"status": "pending"}

    env.worker.cleanup = Cleanup()
    env.tick()
    env.restart()
    env.worker.budget.configure(300)
    env.tick()
    assert not any(k == "start" for k, v in env.calls)
    feed["enabled"] = False
    env.worker.budget.configure(1000)
    env.tick()
    assert not any(k == "start" for k, v in env.calls)


def test_budget_readonly_for_nonadmin(tmp_path):
    env = Environment(tmp_path)
    api = FastAPI()
    install_budget_api(api, env.worker, lambda: {"role": "viewer"})
    client = TestClient(api)
    assert client.get("/api/rss-budget").status_code == 200
    assert client.put("/api/rss-budget", json={"limitBytes": 200}).status_code == 403
    assert env.worker.budget.config()[0] is None


def test_storage_free_space_accounts_for_reservations_on_same_disk(
    tmp_path, monkeypatch
):
    env = Environment(tmp_path)
    env.feed("Two", [300, 400])
    env.worker.budget.configure(1000)
    monkeypatch.setattr(
        "mediaseed.rss_budget.shutil.disk_usage", lambda _: SimpleNamespace(free=550)
    )
    env.tick()
    assert env.additions() == ["Two0"]
    item = env.report()["waiting"][0]
    assert item["reason"] == "disk_space" and item["missingBytes"] == 150


def test_update_hold_stops_entire_admission_until_released(tmp_path):
    env = Environment(tmp_path)
    env.feed("Check", [100])
    gate = env.worker.gate = UpdateGate()
    env.worker.budget.configure(250)
    assert gate.claim("a" * 32)
    env.tick()
    assert not env.calls
    gate.release("a" * 32)
    real = env.worker.qbit

    async def verify(*args, **kwargs):
        assert not gate.claim("b" * 32)
        return await real(*args, **kwargs)

    env.worker.qbit = verify
    env.tick()
    assert env.additions() == ["Check0"] and gate.writes == 0


def test_changed_limit_during_inventory_forces_new_sample(tmp_path):
    env = Environment(tmp_path)
    env.feed("Test", [220])
    budget = env.worker.budget
    budget.configure(550)

    async def change(*args, **kwargs):
        if budget.config()[0] == 550:
            budget.configure(150)
        return await env.request(*args, **kwargs)

    budget.qbit = change
    env.tick()
    assert not env.additions()
    assert env.report()["waiting"][0]["missingBytes"] == 70


def test_unknown_left_without_download_path_holds_budget(tmp_path):
    env = Environment(tmp_path)
    env.feed("Small", [100])
    env.worker.budget.configure(500)
    env.clients = [{"hash": "a" * 40, "state": "stoppedDL"}]
    env.tick()
    assert not env.additions() and env.report()["state"] == "unavailable"


def test_rejected_add_releases_only_explicitly_rejected_bytes(tmp_path):
    env = Environment(tmp_path)
    env.feed("First", [800])
    env.feed("Other", [400])
    env.worker.budget.configure(1000)

    async def rejected(path, *args, **kwargs):
        result = await env.request(path, *args, **kwargs)
        if path.endswith("/add") and env.additions() == ["First0"]:
            return httpx.Response(
                200,
                json={
                    "success_count": 0,
                    "pending_count": 0,
                    "failure_count": 1,
                    "added_torrent_ids": [],
                },
            )
        return result

    env.worker.qbit = rejected
    env.tick()
    env.restart()
    env.tick()
    assert env.additions() == ["First0", "Other0"]
    assert env.report()["reservedBytes"] == 400


def test_waiting_entry_now_in_client_removed_without_duplicate(tmp_path):
    env = Environment(tmp_path)
    env.feed("First", [700])
    env.worker.budget.configure(600)
    env.tick()
    assert env.report()["waiting"][0]["missingBytes"] == 100
    env.clients = [
        {"hash": source_hashes(content=env.entries["First0"])[0], "amount_left": 0}
    ]
    env.tick()
    assert not env.additions() and not env.report()["waiting"]
