import asyncio
import sqlite3
from contextlib import contextmanager

from mediaseed.rss_worker import RssWorker


def test_receipt_is_bounded_private_and_retained_through_pause_and_restart(tmp_path):
    @contextmanager
    def database():
        with sqlite3.connect(tmp_path / "receipt.sqlite") as db:
            yield db

    feed = {"id": "test", "url": "https://example.invalid/private", "enabled": True}

    async def vpn():
        return {"downloadsEnabled": True}

    async def failed(path, *args, **kwargs):
        if path.endswith("rss/items"):
            raise OSError("sensitive source details")
        raise AssertionError(path)

    def worker():
        return RssWorker(database, lambda kind: [feed], failed, vpn)

    before = worker()
    assert before.last_checks([feed]) == {}
    asyncio.run(before.tick())
    outcome = worker().last_checks([{**feed, "enabled": False}])["test"]
    assert outcome == {"outcome": "unavailable", "added": 0, "at": outcome["at"]}
    assert worker().last_checks([{**feed, "url": "changed"}]) == {}
    assert worker().last_checks([]) == {}
    cursor = before.check_cursor()
    with database() as db:
        data = str(db.execute("SELECT * FROM rss_checks").fetchall())
        assert "private" not in data and "sensitive" not in data
        for token in ("article", "file"):
            db.execute("INSERT INTO rss_history VALUES (?,?,?,?,?)",
                       (token, "test", "added", 125, "a" * 40))
    before.save_check(feed, cursor, "checked")
    assert worker().last_checks([feed])["test"]["added"] == 1
    before.save_check(feed, before.check_cursor(), "checked")
    assert worker().last_checks([feed])["test"]["added"] == 0
