"""Server authority for explicitly offered library jobs.

Only the original, opted-in worker can resume a claim. A PC ownership row
can never become a local GPU request, even during an extended disconnect.
"""

import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Literal

from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from mediaseed.conversion import fingerprint
from mediaseed.conversion_library import check_original
from mediaseed.moves import file_path

BLOCK = 4 * 1024**2
GRACE = 45
ADMIN = "/api/conversions/pcs"
DEVICE = "/api/conversion-worker"
NAME = r"^[^\x00-\x1f\x7f]{1,60}$"
KEY = r"^[A-Za-z0-9_-]{43}$"
JOB = r"^[0-9a-f]{32}$"
SUM = r"^[a-f0-9]{64}$"


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class NewDevice(Input):
    name: str = Field(pattern=NAME)


class Join(Input):
    key: str = Field(pattern=KEY)


class Heartbeat(Input):
    ready: bool
    idle: bool
    encoder: Literal["cpu", "nvidia", "none"]
    job: str | None = Field(default=None, pattern=JOB)
    progress: float = Field(default=0, ge=0, le=100, allow_inf_nan=False)
    phase: Literal["idle", "download", "encoding", "upload", "waiting"] = "idle"


class Result(Input):
    size: int = Field(gt=0)
    sha256: str = Field(pattern=SUM)


def digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def admin(session):
    if session.get("role") != "administrator":
        raise HTTPException(403, "Only an administrator can manage conversion PCs")


def blocked():
    return HTTPException(409, "This conversion is no longer assigned to this PC")


def private_path(job):
    work = Path(job["work"])
    if (
        work.resolve(strict=True) != work
        or work.parent.name != ".incomplete"
        or work.name != "mediaseed-conversion-" + job["id"]
    ):
        raise ValueError()
    return work / "pc-video.mkv"


def media(job):
    path = file_path(Path(job["source"]), job["files"][0]["name"])
    if fingerprint(path) != job["files"][0]["identity"]:
        raise ValueError()
    return path


def read_block(job, offset):
    path = media(job)
    if not 0 <= offset < job["originalBytes"]:
        raise HTTPException(416, "Invalid source offset")
    with open(path, "rb", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW)) as source:
        s = os.fstat(source.fileno())
        if [s.st_size, s.st_mtime_ns, s.st_dev, s.st_ino] != job["files"][0][
            "identity"
        ]:
            raise ValueError()
        source.seek(offset)
        block = source.read(BLOCK)
    if len(block) != min(BLOCK, job["originalBytes"] - offset) or media(job) != path:
        raise ValueError()
    return block


def received(job):
    path = private_path(job)
    if path.is_symlink():
        raise ValueError()
    if not path.exists():
        return 0
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError()
    return path.stat().st_size


def write_block(job, offset, block):
    size = received(job)
    end = offset + len(block)
    if (
        not block
        or len(block) > BLOCK
        or offset < 0
        or offset > size
        or end >= job["originalBytes"]
    ):
        raise HTTPException(409, "Check the result size and resume offset")
    path = private_path(job)
    if size == offset and shutil.disk_usage(path.parent).free < len(block) + 1024**3:
        raise HTTPException(507, "Working storage is full")
    flags = os.O_RDWR | os.O_NOFOLLOW
    if not path.exists():
        flags |= os.O_CREAT | os.O_EXCL
    with os.fdopen(os.open(path, flags, 0o600), "r+b") as out:
        s = os.fstat(out.fileno())
        if s.st_nlink != 1 or s.st_size != size:
            raise ValueError()
        out.seek(offset)
        if offset < size:
            if end > size or out.read(len(block)) != block:
                raise HTTPException(409, "Uploaded block differs from the saved copy")
        else:
            out.write(block)
            out.flush()
            os.fsync(out.fileno())
    return max(size, end)


class Broker:
    def __init__(self, manager):
        self.manager = manager
        self.db = manager.database
        self.verifying = {}
        with self.db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS conversion_pcs (
                id TEXT PRIMARY KEY, label TEXT NOT NULL, pairing TEXT UNIQUE, expires REAL,
                token TEXT UNIQUE, last REAL DEFAULT 0, ready INTEGER DEFAULT 0,
                idle INTEGER DEFAULT 0, encoder TEXT DEFAULT 'none');
            CREATE TABLE IF NOT EXISTS conversion_owners (
                id TEXT PRIMARY KEY, device TEXT NOT NULL, label TEXT NOT NULL,
                state TEXT NOT NULL, offered REAL NOT NULL, started REAL, updated REAL,
                phase TEXT, progress REAL DEFAULT 0, bytes INTEGER, digest TEXT);
            CREATE UNIQUE INDEX IF NOT EXISTS single_pc_job ON conversion_owners(device)
                WHERE state IN ('claimed','checking','verified');
            """)

    def enroll(self, name):
        code = secrets.token_urlsafe(24)
        device = uuid.uuid4().hex
        now = time.time()
        expires = now + 600
        if not name.strip():
            raise HTTPException(422, "Choose a PC name")
        with self.db() as db:
            db.execute(
                "DELETE FROM conversion_pcs WHERE token IS NULL AND expires<=?", (now,)
            )
            if db.execute("SELECT COUNT(*) FROM conversion_pcs").fetchone()[0] >= 12:
                raise HTTPException(409, "Remove an unused PC first")
            db.execute(
                "INSERT INTO conversion_pcs(id,label,pairing,expires) VALUES (?,?,?,?)",
                (device, name.strip(), digest(code), expires),
            )
        return {"id": device, "code": code, "expires": expires}

    def join(self, code, token):
        if not re.fullmatch(r"[A-Za-z0-9_-]{32}", code):
            raise HTTPException(401, "Invalid or expired pairing code")
        with self.db() as db:
            try:
                row = db.execute(
                    "UPDATE conversion_pcs SET token=?,pairing=NULL,expires=NULL WHERE pairing=? AND token IS NULL AND expires>? RETURNING id",
                    (digest(token), digest(code), time.time()),
                ).fetchone()
            except sqlite3.IntegrityError:
                row = None
        if not row:
            raise HTTPException(401, "Invalid or expired pairing code")
        return {"id": row[0], "block": BLOCK}

    def device(self, key):
        if re.fullmatch(KEY, key):
            with self.db() as db:
                row = db.execute(
                    "SELECT id FROM conversion_pcs WHERE token=?", (digest(key),)
                ).fetchone()
            if row:
                return row[0]
        raise HTTPException(401, "Pair this PC again")

    def devices(self):
        now = time.time()
        with self.db() as db:
            rows = db.execute(
                """SELECT id,label,token IS NOT NULL,last,ready,idle,encoder,
                 (SELECT COUNT(*) FROM conversion_owners WHERE device=p.id AND state IN ('claimed','checking','verified')),
                 (SELECT COUNT(*) FROM conversion_owners WHERE device=p.id AND state='offered')
                 FROM conversion_pcs p WHERE token IS NOT NULL OR expires>? ORDER BY label,id""",
                (now,),
            ).fetchall()
        return [
            {
                "id": i,
                "name": n,
                "paired": bool(p),
                "last": last,
                "online": 0 <= now - last < GRACE and last > 0,
                "ready": bool(ready),
                "idle": bool(idle),
                "encoder": encoder,
                "reserved": reserved,
                "waiting": waiting,
            }
            for i, n, p, last, ready, idle, encoder, reserved, waiting in rows
        ]

    def offer(self, db, job):
        device = job["pc"]
        row = db.execute(
            "SELECT label FROM conversion_pcs WHERE id=? AND token IS NOT NULL",
            (device,),
        ).fetchone()
        if not row:
            raise HTTPException(409, "Choose a paired PC")
        db.execute(
            """INSERT INTO conversion_owners(id,device,label,state,offered)
                      VALUES(?,?,?,'offered',?)""",
            (job["id"], device, row[0], time.time()),
        )

    def revoke(self, device):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute(
                "DELETE FROM conversion_pcs WHERE id=?", (device,)
            ).rowcount:
                raise HTTPException(404, "PC not found")
            db.execute(
                """UPDATE conversion_owners SET state='revoked' WHERE device=?
                        AND state IN ('offered','claimed','checking','verified')""",
                (device,),
            )
        return {"removed": True}

    def pulse(self, device, body):
        now = time.time()
        with self.db() as db:
            if not db.execute(
                "UPDATE conversion_pcs SET last=?,ready=?,idle=?,encoder=? WHERE id=? AND token IS NOT NULL",
                (
                    now,
                    body.ready and body.encoder != "none",
                    body.idle,
                    body.encoder,
                    device,
                ),
            ).rowcount:
                raise HTTPException(401, "Pair this PC again")
            state = None
            if body.job:
                row = db.execute(
                    "SELECT state FROM conversion_owners WHERE id=? AND device=?",
                    (body.job, device),
                ).fetchone()
                if not row:
                    raise blocked()
                state = row[0]
                if state == "claimed":
                    db.execute(
                        "UPDATE conversion_owners SET updated=?,phase=?,progress=? WHERE id=?",
                        (now, body.phase, min(100, body.progress), body.job),
                    )
        return {"state": state}

    def claim(self, device):
        now = time.time()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            info = db.execute(
                "SELECT last,ready,idle,label FROM conversion_pcs WHERE id=? AND token IS NOT NULL",
                (device,),
            ).fetchone()
            if not info or not info[1] or not 0 <= now - info[0] < GRACE:
                raise blocked()
            row = db.execute(
                """SELECT id,state FROM conversion_owners
                        WHERE device=? AND state IN ('claimed','checking','verified')""",
                (device,),
            ).fetchone()
            if row and row[1] != "claimed":
                return None
            if not row:
                if not info[2]:
                    return None
                row = db.execute(
                    """SELECT o.id,o.state FROM conversion_owners o JOIN media_conversions m USING(id)
                       WHERE device=? AND o.state='offered' AND m.status='queued' ORDER BY m.created,m.id LIMIT 1""",
                    (device,),
                ).fetchone()
                if not row:
                    return None
                updated = db.execute(
                    """UPDATE conversion_owners SET state='claimed',started=?,updated=?,phase='download'
                           WHERE id=? AND state='offered'""",
                    (now, now, row[0]),
                )
                if updated.rowcount != 1:
                    raise blocked()
            job = self.owned(db, device, row[0])
            try:
                check_original(self.manager, job)
                offset = received(job)
            except (OSError, ValueError, HTTPException):
                # Commit the refusal. Rolling this transaction back would offer
                # the same stale file on every poll and starve the next job.
                self.changed(db, job["id"])
                return None
            return {
                "id": job["id"],
                "size": job["originalBytes"],
                "bitrate": job["bitrate"],
                "block": BLOCK,
                "received": offset,
            }

    @staticmethod
    def changed(db, ident):
        db.execute(
            "UPDATE conversion_owners SET state='changed' WHERE id=? AND state='claimed'",
            (ident,),
        )

    def owned(self, db, device, ident):
        row = db.execute(
            """SELECT m.document FROM conversion_owners o
                         JOIN conversion_pcs p ON p.id=o.device JOIN media_conversions m ON m.id=o.id
                         WHERE o.id=? AND o.device=? AND o.state='claimed'
                         AND m.status IN ('queued','encoding')""",
            (ident, device),
        ).fetchone()
        if not row:
            raise blocked()
        job = json.loads(row[0])
        if (
            job.get("pc") != device
            or job.get("kind") != "library"
            or len(job["files"]) != 1
        ):
            raise blocked()
        return job

    def transfer(self, device, ident, offset, block=None):
        with self.db() as db:
            job = self.owned(db, device, ident)
            try:
                check_original(self.manager, job)
            except (OSError, ValueError, HTTPException):
                self.changed(db, ident)
            else:
                if block is not None:
                    return write_block(job, offset, block)
                try:
                    return read_block(job, offset)
                except (OSError, ValueError):
                    self.changed(db, ident)
        raise blocked()

    def finish(self, device, ident, body):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT state,bytes,digest FROM conversion_owners WHERE id=? AND device=?",
                (ident, device),
            ).fetchone()
            if (
                row
                and row[0] in ("checking", "verified", "complete")
                and row[1:] == (body.size, body.sha256)
            ):
                return {"accepted": True}
            job = self.owned(db, device, ident)
            if body.size != received(job):
                raise HTTPException(409, "Check the result size and resume offset")
            db.execute(
                "UPDATE conversion_owners SET state='checking',bytes=?,digest=?,updated=? WHERE id=?",
                (body.size, body.sha256, time.time(), ident),
            )
        return {"accepted": True}

    def fail(self, device, ident):
        with self.db() as db:
            if not db.execute(
                "UPDATE conversion_owners SET state='failed' WHERE device=? AND id=? AND state='claimed'",
                (device, ident),
            ).rowcount:
                raise blocked()
        return {"accepted": True}

    def decide(self, ident, available):
        """The only hand-off to the local worker occurs before any claim."""
        now = time.time()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT o.state,o.label,o.offered,p.last,p.ready,p.idle,o.phase,o.progress,o.updated,o.bytes,o.digest
                       FROM conversion_owners o LEFT JOIN conversion_pcs p ON p.id=o.device WHERE o.id=?""",
                (ident,),
            ).fetchone()
            if not row:
                raise ValueError("Missing assignment")
            (
                state,
                label,
                offered,
                last,
                ready,
                idle,
                phase,
                progress,
                updated,
                size,
                checksum,
            ) = row
            online = bool(last and 0 <= now - last < GRACE)
            if (
                state == "offered"
                and available
                and now - offered >= GRACE
                and not (online and ready and idle)
            ):
                if (
                    db.execute(
                        "UPDATE conversion_owners SET state='server' WHERE id=? AND state='offered'",
                        (ident,),
                    ).rowcount
                    != 1
                ):
                    raise blocked()
                state = "server"
        return {
            "state": state,
            "label": label,
            "online": online,
            "phase": phase,
            "progress": progress,
            "updated": updated,
            "size": size,
            "checksum": checksum,
        }

    async def cancel(self, job):
        ident = job["id"]
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT state FROM conversion_owners WHERE id=?", (ident,)
            ).fetchone()
            if not row:
                raise blocked()
            if row[0] == "server":
                return False
            if row[0] == "complete":
                raise blocked()
            db.execute(
                "UPDATE conversion_owners SET state='cancelling' WHERE id=?", (ident,)
            )
        if self.settled(ident):
            await self.discard(job)
        return True

    async def discard(self, job):
        path = Path(job["work"])
        if path.exists():
            from mediaseed.conversion_library import scope_for

            location = job["libraryOutput"]
            _, root = self.manager.storage.directory(location, writable=True)
            if scope_for(root, location) != job[
                "outputScope"
            ] or path != root / ".incomplete" / ("mediaseed-conversion-" + job["id"]):
                raise HTTPException(
                    409, "Restore the output library before cancelling this job"
                )
            private_path(job)
            await asyncio.to_thread(shutil.rmtree, path)
        with self.db() as db:
            db.execute(
                "UPDATE conversion_owners SET state='cancelled' WHERE id=?",
                (job["id"],),
            )
        job.update(status="cancelled", error=None, pcPhase="cancelled")
        self.manager.save(job)

    def settled(self, ident):
        task = self.verifying.get(ident)
        if task and not task.done():
            return False
        if task:
            self.verifying.pop(ident)
            task.result()
        return True

    def verify(self, job, size, checksum):
        from mediaseed.conversion_pc_media import prepare

        try:
            check_original(self.manager, job)
            prepare(job, private_path(job), size, checksum)
            destination = "verified"
        except Exception:  # noqa: BLE001 - mark any failed external validation invalid
            destination = "invalid"
        with self.db() as db:
            db.execute(
                "UPDATE conversion_owners SET state=? WHERE id=? AND state='checking'",
                (destination, job["id"]),
            )

    async def close(self):
        if self.verifying:
            await asyncio.gather(*self.verifying.values(), return_exceptions=True)

    def save(self, job, **values):
        if any(job.get(k) != v for k, v in values.items()):
            job.update(values)
            self.manager.save(job)

    async def advance(self, job):
        ident = job["id"]
        worker = self.manager.readiness()
        info = self.decide(
            ident,
            worker["ready"] and "conversion-audio-v2" in worker.get("capabilities", []),
        )
        state = info["state"]
        if state == "server":
            if job.get("pcPhase") != "server":
                self.save(job, pcPhase="server", pcOffline=False, worker=None)
            return False
        if not self.settled(ident):
            return True
        if state in ("cancelled", "cancelling"):
            await self.discard(job)
        elif state in ("revoked", "failed", "invalid", "changed"):
            self.save(
                job,
                status="error",
                pcPhase=state,
                pcOffline=False,
                error={
                    "changed": "The original or storage location changed. Cancel this job and scan the library again.",
                    "revoked": "PC access was removed. The original is preserved. Cancel this job before choosing another worker.",
                    "failed": "The PC could not convert the file. Check its storage and encoder, then cancel this job to try again.",
                    "invalid": "The server could not verify the PC result. The original is preserved. Cancel this job and try the server.",
                }[state],
            )
        elif state == "offered":
            self.save(
                job,
                worker=info["label"],
                pcPhase="offered",
                pcOffline=not info["online"],
            )
        elif state == "claimed":
            self.save(
                job,
                status="encoding",
                progress=round(info["progress"] * 0.92, 1),
                worker=info["label"],
                pcPhase=info["phase"],
                pcOffline=not info["online"],
                updated=info["updated"],
            )
        elif state == "checking":
            self.save(
                job,
                status="verifying",
                progress=95,
                pcPhase="checking",
                pcOffline=False,
                worker=info["label"],
            )
            # Verification is restartable and bounded to one result at a time.
            if not any(not task.done() for task in self.verifying.values()):
                self.verifying[ident] = asyncio.create_task(
                    asyncio.to_thread(
                        self.verify, job.copy(), info["size"], info["checksum"]
                    )
                )
        elif state in ("verified", "complete"):
            try:
                await self.manager.publish(job, {"state": "ready"})
            except Exception:
                with self.db() as db:
                    db.execute(
                        "UPDATE conversion_owners SET state='invalid' WHERE id=?",
                        (ident,),
                    )
                raise
            self.save(job, pcPhase="complete", pcOffline=False, worker=info["label"])
            with self.db() as db:
                db.execute(
                    "UPDATE conversion_owners SET state='complete' WHERE id=?", (ident,)
                )
            # The verified copy is already published. Remove only the temporary PC video.
            try:
                private_path(job).unlink(missing_ok=True)
            except (OSError, ValueError):
                pass
        else:
            raise ValueError("Unexpected owner")
        return True


def bearer(request):
    if (
        request.url.scheme != "https"
        or request.headers.get("origin")
        or request.headers.get("cookie")
    ):
        raise HTTPException(403, "Use HTTPS from the Windows worker")
    scheme, _, key = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not key or len(key) > 72:
        raise HTTPException(401, "Pair this PC again")
    return key


def install_routes(app, authorized, broker):
    session = Depends(authorized)

    @app.get(ADMIN)
    async def devices(user=session):
        admin(user)
        return {"devices": broker.devices(), "grace": GRACE}

    @app.post(ADMIN)
    async def create(body: NewDevice, user=session):
        admin(user)
        return broker.enroll(body.name)

    @app.delete(ADMIN + "/{device}")
    async def remove(device: str, user=session):
        admin(user)
        async with broker.manager.lock:
            return broker.revoke(device)

    @app.get(ADMIN + "/windows.zip")
    async def installer(user=session):
        from mediaseed.conversion_pc_package import windows_zip

        admin(user)
        return Response(
            windows_zip(),
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="MediaSeed-Windows.zip"'
            },
        )

    async def gate(request: Request):
        auth = bearer(request)
        if request.method != "GET":
            request.state.lifetime.enter_context(app.state.update_gate.admission())
        return auth

    credential = Depends(gate)

    def auth(token=credential):
        return broker.device(token)

    identity = Depends(auth)

    @app.post(DEVICE + "/join")
    async def join(body: Join, code=credential):
        return broker.join(code, body.key)

    @app.post(DEVICE + "/heartbeat")
    async def heartbeat(body: Heartbeat, device=identity):
        return broker.pulse(device, body)

    @app.post(DEVICE + "/claim")
    async def claim(device=identity):
        async with broker.manager.lock:
            try:
                return {"job": broker.claim(device)}
            except (OSError, ValueError):
                raise HTTPException(
                    409, "The original changed. Scan the library again."
                ) from None

    @app.get(DEVICE + "/{ident}/source")
    async def source(ident: str, offset: int, device=identity):
        async with broker.manager.lock:
            try:
                data = await asyncio.to_thread(broker.transfer, device, ident, offset)
            except (OSError, ValueError):
                raise HTTPException(
                    409, "The original changed. Scan the library again."
                ) from None
        return Response(
            data,
            media_type="application/octet-stream",
            headers={"X-Block-SHA256": hashlib.sha256(data).hexdigest()},
        )

    @app.put(DEVICE + "/{ident}/output")
    async def send(ident: str, offset: int, request: Request, device=identity):
        length = request.headers.get("content-length", "")
        if not length.isdecimal() or len(length) > 8 or not 1 <= int(length) <= BLOCK:
            raise HTTPException(413, "Send one block at a time")
        data = bytearray()
        async for part in request.stream():
            if len(data) + len(part) > int(length):
                raise HTTPException(413, "Send one block at a time")
            data.extend(part)
        if len(data) != int(length) or not hmac.compare_digest(
            hashlib.sha256(data).hexdigest(), request.headers.get("x-block-sha256", "")
        ):
            raise HTTPException(422, "Check the block checksum")
        async with broker.manager.lock:
            try:
                size = await asyncio.to_thread(
                    broker.transfer, device, ident, offset, data
                )
            except (OSError, ValueError):
                raise HTTPException(
                    409, "Check working storage and the source file"
                ) from None
        return {"received": size}

    @app.post(DEVICE + "/{ident}/complete")
    async def complete(ident: str, body: Result, device=identity):
        async with broker.manager.lock:
            try:
                return broker.finish(device, ident, body)
            except (OSError, ValueError):
                raise blocked() from None

    @app.post(DEVICE + "/{ident}/fail")
    async def fail(ident: str, device=identity):
        async with broker.manager.lock:
            return broker.fail(device, ident)
