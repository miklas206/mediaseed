"""One persistent intake budget for all feeds, including paused and in-flight adds."""

import asyncio
import json
import os
import re
import shutil
import stat
import time
from pathlib import PurePosixPath

import httpx
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

MAX_BYTES = 2**53 - 1
MAX_ROWS = 10000
HASH = re.compile(r"[a-f0-9]{40}(?:[a-f0-9]{24})?")


class BudgetSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limitBytes: int | None = Field(strict=True, ge=1, le=MAX_BYTES)


def limit_remaining(status):
    return status["limitBytes"] - status["usedBytes"] - status["reservedBytes"]


def live_hashes(row):
    return {
        value.lower()
        for key in ("hash", "infohash_v1", "infohash_v2")
        if isinstance(value := row.get(key), str)
        and HASH.fullmatch(value.lower())
        and value.strip("0")
    }


def allocated_bytes(paths):
    """Count allocated blocks once, including orphaned temporary files. Never follow links."""
    total = 0
    visited = set()

    def fail(error):
        raise error

    for parent in set(paths):
        staging = parent / ".incomplete"
        try:
            root = staging.lstat()
        except FileNotFoundError:
            continue
        if (
            not stat.S_ISDIR(root.st_mode)
            or root.st_dev != parent.stat().st_dev
            or staging.is_mount()
        ):
            raise ValueError("Invalid temporary storage")
        for _, folders, files, fd in os.fwalk(
            staging, follow_symlinks=False, onerror=fail
        ):
            if os.fstat(fd).st_dev != root.st_dev:
                raise ValueError("Unexpected mount in temporary storage")
            for name in folders + files:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if info.st_dev != root.st_dev or not (
                    stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)
                ):
                    raise ValueError("Unexpected entry in temporary storage")
                if (
                    stat.S_ISREG(info.st_mode)
                    and (info.st_dev, info.st_ino) not in visited
                ):
                    visited.add((info.st_dev, info.st_ino))
                    total += (
                        getattr(info, "st_blocks", 0) * 512
                        if hasattr(info, "st_blocks")
                        else info.st_size
                    )
    return total


class RssBudget:
    def __init__(self, database, qbit, storage, vpn_status):
        self.database, self.qbit, self.storage, self.vpn_status = (
            database,
            qbit,
            storage,
            vpn_status,
        )
        self.lock = asyncio.Lock()
        with database() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS rss_budget(
              id INTEGER PRIMARY KEY CHECK(id=1), ceiling INTEGER, generation INTEGER NOT NULL DEFAULT 0,
              cursor INTEGER NOT NULL DEFAULT 0);
            INSERT OR IGNORE INTO rss_budget(id) VALUES(1);
            CREATE TABLE IF NOT EXISTS rss_reservations(
              token TEXT PRIMARY KEY, hashes TEXT NOT NULL, size INTEGER NOT NULL, destination TEXT NOT NULL,
              created REAL NOT NULL, confirmed TEXT);
            CREATE TABLE IF NOT EXISTS rss_waiting(
              token TEXT PRIMARY KEY, feed TEXT NOT NULL, revision TEXT NOT NULL, title TEXT NOT NULL,
              size INTEGER, missing INTEGER, reason TEXT NOT NULL, updated REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS rss_budget_folders(destination TEXT PRIMARY KEY);
            """)

    def config(self):
        with self.database() as db:
            return tuple(
                db.execute(
                    "SELECT ceiling,generation FROM rss_budget WHERE id=1"
                ).fetchone()
            )

    def configure(self, limit):
        with self.database() as db:
            db.execute(
                "UPDATE rss_budget SET ceiling=?,generation=generation+1 WHERE id=1",
                (limit,),
            )
            # A change in the ceiling requests a fresh check for every waiting
            # item, without changing feed enablement, reservations or history.
            db.execute("DELETE FROM rss_waiting")

    def order(self, feeds):
        if len(feeds) < 2 or self.config()[0] is None:
            return feeds
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            index = db.execute("SELECT cursor FROM rss_budget").fetchone()[0] % len(
                feeds
            )
            db.execute(
                "UPDATE rss_budget SET cursor=? WHERE id=1", ((index + 1) % len(feeds),)
            )
        return feeds[index:] + feeds[:index]

    def priorities(self, feed):
        with self.database() as db:
            return dict(
                db.execute(
                    "SELECT token,updated FROM rss_waiting WHERE feed=?", (feed,)
                )
            )

    async def reconcile(self):
        with self.database() as db:
            pending = db.execute("SELECT 1 FROM rss_reservations LIMIT 1").fetchone()
        if pending and self.config()[0] is not None:
            await self.check(decision=lambda db, status, capacity, ids: None)

    def remember(self, destination):
        with self.database() as db:
            db.execute(
                "INSERT OR IGNORE INTO rss_budget_folders VALUES(?)", (destination,)
            )

    def resolve(self, destination):
        if self.storage is None or not (item := self.storage.describe(destination)):
            raise ValueError("Unverified folder")
        return self.storage.directory(item["location"], item["folder"])[1]

    def measure(self, rows, destination):
        if not isinstance(rows, list) or len(rows) > MAX_ROWS or self.storage is None:
            raise ValueError("Incomplete client inventory")
        with self.database() as db:
            known = {
                r[0] for r in db.execute("SELECT destination FROM rss_budget_folders")
            }
            reserved_paths = (
                {
                    r[0]
                    for r in db.execute(
                        "SELECT DISTINCT destination FROM rss_reservations"
                    )
                }
                if destination
                else set()
            )
        # Query filesystems before acquiring a write lock. A concurrent change
        # to reservations invalidates this entire sample via generation.
        devices = {path: self.resolve(path).stat().st_dev for path in reserved_paths}
        parents = {self.resolve(row["path"]) for row in self.storage.locations}
        for path in known:
            try:
                parents.add(self.resolve(path))
            except (HTTPException, ValueError):
                # Removed subfolders no longer have a buffer. Never treat a
                # missing configured volume or active destination as empty.
                if (desc := self.storage.describe(path)) and not (
                    self.storage.downloads
                    / PurePosixPath(desc["path"]).relative_to("/downloads")
                ).exists():
                    continue
                raise
        wanted = self.resolve(destination) if destination else None
        if wanted:
            parents.add(wanted)
        current = set()
        remaining = 0
        completed = 0
        on_disk = {}
        for row in rows:
            if not isinstance(row, dict) or not (ids := live_hashes(row)):
                raise ValueError("Invalid torrent status")
            current.update(ids)
            left = row.get("amount_left")
            if (
                type(left) is not int
                or not 0 <= left <= MAX_BYTES
                or row.get("state") in {"metaDL", "forcedMetaDL"}
            ):
                raise ValueError("Unknown temporary size")
            target = None
            for key in ("download_path", "content_path", "save_path"):
                path = row.get(key)
                if not isinstance(path, str) or not path.startswith("/downloads/"):
                    continue
                parts = PurePosixPath(path).parts
                if ".incomplete" in parts:
                    target = str(PurePosixPath(*parts[: parts.index(".incomplete")]))
                    break
            # Older clients omit download_path while the client is paused.
            if not target and (
                row.get("category", "").startswith("MediaSeed-RSS-")
                or row.get("amount_left", 0)
            ):
                target = row.get("save_path")
            if not target:
                if left:
                    raise ValueError("Unknown metadata")
                continue
            parent = self.resolve(target)
            parents.add(parent)
            remaining += left
            dev = parent.stat().st_dev
            on_disk[dev] = on_disk.get(dev, 0) + left
            done = row.get("completed")
            if left and type(done) is int and done > 0:
                completed += done
        # Inventory precedes the disk walk. Concurrent writes can only make us
        # more conservative. Completed files in the library are outside the cap.
        used = max(completed, allocated_bytes(parents))
        free = shutil.disk_usage(wanted).free if wanted else None
        return (
            current,
            used,
            remaining,
            on_disk,
            free,
            wanted.stat().st_dev if wanted else None,
            devices,
        )

    async def snapshot(self, destination=None):
        if not (await self.vpn_status()).get("downloadsEnabled"):
            raise ValueError("Unavailable client")
        reply = await self.qbit(
            "/api/v2/torrents/info", payload={"filter": "all", "limit": MAX_ROWS + 1}
        )
        if not reply.is_success:
            raise ValueError("Unavailable inventory")
        return await asyncio.to_thread(self.measure, reply.json(), destination)

    def totals(self, db, limit, sample, reconcile=False):
        live, used, reserved, disks, free, dev, devices = sample
        pending = 0
        disk_reserved = disks.get(dev, 0)
        unseen = set()
        seen = []
        for token, hashes, size, location, confirmed in db.execute(
            "SELECT token,hashes,size,destination,confirmed FROM rss_reservations"
        ):
            aliases = set(json.loads(hashes))
            if confirmed:
                aliases.add(confirmed)
            if aliases & live:
                seen.append(token)
            else:
                pending += 1
                unseen.update(aliases)
                reserved += size
                if dev is not None and devices[location] == dev:
                    disk_reserved += size
        if reconcile and seen:
            db.executemany(
                "DELETE FROM rss_reservations WHERE token=?",
                [(token,) for token in seen],
            )
            db.execute("UPDATE rss_budget SET generation=generation+1 WHERE id=1")
        available = limit - used - reserved
        capacity = available if free is None else min(available, free - disk_reserved)
        return (
            {
                "limitBytes": limit,
                "usedBytes": used,
                "reservedBytes": reserved,
                "availableBytes": max(0, available),
                "pending": pending,
                "checkedAt": time.time(),
                "state": "full" if available <= 0 else "ready",
            },
            capacity,
            live | unseen,
        )

    async def check(self, destination=None, decision=None):
        """Read external systems outside SQLite. Verify the epoch again at commit."""
        async with self.lock:
            for _ in range(3):
                limit, generation = self.config()
                sample = None
                if limit is not None:
                    try:
                        sample = await self.snapshot(destination)
                    except (
                        ValueError,
                        OSError,
                        TypeError,
                        KeyError,
                        AttributeError,
                        HTTPException,
                        httpx.HTTPError,
                    ):
                        pass
                with self.database() as db:
                    db.execute("BEGIN IMMEDIATE" if decision else "BEGIN")
                    if (limit, generation) != tuple(
                        db.execute(
                            "SELECT ceiling,generation FROM rss_budget WHERE id=1"
                        ).fetchone()
                    ):
                        continue
                    status = {
                        "limitBytes": limit,
                        "state": "off" if limit is None else "unavailable",
                    }
                    capacity = None
                    ids = set()
                    if sample is not None:
                        try:
                            status, capacity, ids = self.totals(
                                db, limit, sample, reconcile=decision is not None
                            )
                        except (OSError, ValueError, TypeError, HTTPException):
                            pass
                    if decision:
                        return decision(db, status, capacity, ids)
                    return status
            raise HTTPException(409, "RSS settings changed. Refresh and retry.")

    async def report(self, feeds, revision):
        status = await self.check()
        if status["state"] == "off":
            return {**status, "waiting": []}
        enabled = {
            f["id"]: (revision(f), f.get("name", "RSS"))
            for f in feeds
            if f.get("enabled")
        }
        waiting = []
        with self.database() as db:
            for feed, rev, title, size, missing, reason in db.execute(
                "SELECT feed,revision,title,size,missing,reason FROM rss_waiting ORDER BY updated DESC LIMIT 500"
            ):
                if feed in enabled and enabled[feed][0] == rev:
                    if status["state"] == "unavailable":
                        missing, reason = None, "unavailable"
                    elif reason == "space" and size:
                        missing = max(0, size - limit_remaining(status))
                        if not missing:
                            reason = "retry"
                    waiting.append(
                        {
                            "feed": enabled[feed][1],
                            "title": title,
                            "sizeBytes": size,
                            "missingBytes": missing,
                            "reason": reason,
                        }
                    )
        return {**status, "waiting": waiting[:25], "waitingCount": len(waiting)}

    def remember_wait(
        self, db, token, feed, revision, title, size, reason, missing=None
    ):
        db.execute(
            "INSERT OR REPLACE INTO rss_waiting VALUES(?,?,?,?,?,?,?,?)",
            (
                token,
                feed,
                revision,
                str(title)[:180],
                size,
                missing,
                reason,
                time.time(),
            ),
        )
        db.execute(
            "DELETE FROM rss_waiting WHERE rowid NOT IN (SELECT rowid FROM rss_waiting ORDER BY updated DESC LIMIT 500)"
        )

    async def claim(
        self,
        *,
        token,
        file_token,
        feed,
        revision,
        title,
        destination,
        metadata,
        unchanged,
    ):
        def reserve(db, status, capacity, ids):
            if not unchanged():
                return "changed"
            if db.execute(
                "SELECT 1 FROM rss_history WHERE token IN (?,?)", (token, file_token)
            ).fetchone():
                return "duplicate"
            if status["state"] != "off":
                size = (metadata or {}).get("size")
                aliases = (metadata or {}).get("hashes", [])
                if ids.intersection(aliases):
                    db.execute("DELETE FROM rss_waiting WHERE token=?", (token,))
                    db.execute(
                        "INSERT OR IGNORE INTO rss_history VALUES (?,?,?,?,?)",
                        (token, feed, "duplicate", time.time(), aliases[0]),
                    )
                    return "duplicate"
                if type(size) is not int or not 1 <= size <= MAX_BYTES or not aliases:
                    self.remember_wait(
                        db, token, feed, revision, title, None, "unknown_size"
                    )
                    return "unknown_size"
                if capacity is None or capacity < size:
                    reason = "unavailable" if capacity is None else "space"
                    if capacity is not None and capacity < limit_remaining(status):
                        reason = "disk_space"
                    self.remember_wait(
                        db,
                        token,
                        feed,
                        revision,
                        title,
                        size,
                        reason,
                        None if capacity is None else size - capacity,
                    )
                    return reason
                db.execute(
                    "INSERT INTO rss_reservations VALUES(?,?,?,?,?,NULL)",
                    (token, json.dumps(aliases), size, destination, time.time()),
                )
                db.execute("UPDATE rss_budget SET generation=generation+1 WHERE id=1")
            db.execute("DELETE FROM rss_waiting WHERE token=?", (token,))
            db.executemany(
                "INSERT INTO rss_history VALUES (?,?,?,strftime('%s','now'),NULL)",
                [(key, feed, "intent") for key in (token, file_token)],
            )
            return "reserved"

        return await self.check(destination, reserve)

    async def may_start(self, identifier, destination):
        def check(db, status, capacity, ids):
            return status["state"] == "off" or (
                capacity is not None and capacity >= 0 and identifier in ids
            )

        return await self.check(destination, check)

    def confirm(self, db, token, identifier):
        if db.execute(
            "UPDATE rss_reservations SET confirmed=? WHERE token=?", (identifier, token)
        ).rowcount:
            db.execute("UPDATE rss_budget SET generation=generation+1 WHERE id=1")

    def rejected(self, token):
        # A specific negative acknowledgement frees the reservation. An
        # ambiguous or lost reply must stay reserved until reconciled.
        with self.database() as db:
            if db.execute(
                "DELETE FROM rss_reservations WHERE token=? AND confirmed IS NULL",
                (token,),
            ).rowcount:
                db.execute("UPDATE rss_budget SET generation=generation+1 WHERE id=1")

    def removed(self, identifier):
        with self.database() as db:
            if db.execute(
                "DELETE FROM rss_reservations WHERE confirmed=?", (identifier,)
            ).rowcount:
                db.execute("UPDATE rss_budget SET generation=generation+1 WHERE id=1")


def install_budget_api(app, worker, authorized):
    app.state.rss_worker = worker
    session_dependency = Depends(authorized)

    @app.get("/api/rss-budget")
    async def status(session=session_dependency):
        return await worker.budget.report(worker.rows("feeds"), worker.revision)

    @app.put("/api/rss-budget")
    async def configure(body: BudgetSettings, session=session_dependency):
        if session.get("role") != "administrator":
            raise HTTPException(403, "App administrator access required")
        worker.budget.configure(body.limitBytes)
        return await status(session)
