"""User-scoped local subtitle drafts. Only an explicit save can publish a file."""

import asyncio
import base64
import functools
import json
import sqlite3
import threading
import time
import uuid
from typing import Literal

from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from mediaseed import subtitle_media as media
from mediaseed.conversion_library import ID, Choice, owner, token
from mediaseed.subtitle_runtime import available
from mediaseed.subtitle_text import SubtitleError, checked, render, stamp, translator

PREFIX = "/api/conversions/subtitles"
MISSING = "Subtitle draft not found. Open the video again."
STALE = "This draft changed. Reopen it before editing."
BUSY = "The subtitles are still being prepared."
FAILED = (
    "Subtitle processing failed. Check the original or choose another subtitle track."
)
REVIEW = "Check and approve the recognized text before continuing."
PAGE = 10
ACTIVE = ("reading", "translating")


class Video(Choice):
    item: ID


class Selection(Video):
    track: ID
    language: Literal["en", "da"]
    output: Literal["da", "original"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Edit(Input):
    number: int = Field(ge=1, le=10000)
    value: str = Field(max_length=2000)


class Review(Input):
    revision: int = Field(ge=0)
    edits: list[Edit] = Field(default_factory=list, max_length=PAGE)
    approve: bool = False


class Save(Input):
    revision: int = Field(ge=0)
    alternate: bool = False
    confirmed: bool = False


class Stopped(Exception):
    """The owner removed the draft, or the service is shutting down."""


def job_from(row):
    if row is None:
        raise HTTPException(404, MISSING)
    job = dict(row)
    job["track"] = json.loads(job["track"])
    return job


def public_track(track):
    return {k: v for k, v in track.items() if k not in ("file", "identity")}


class Subtitles:
    def __init__(self, manager, gate):
        self.manager = manager
        self.db = manager.database
        self.gate = gate
        self.lock = asyncio.Lock()
        self.stop = threading.Event()
        self.task = None
        with self.db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS subtitle_drafts(
                id TEXT PRIMARY KEY,account TEXT NOT NULL,location TEXT NOT NULL,item TEXT NOT NULL,
                track TEXT NOT NULL,lang TEXT NOT NULL,dest TEXT NOT NULL,filename TEXT NOT NULL,
                phase TEXT NOT NULL,revision INTEGER DEFAULT 0,updated REAL NOT NULL,
                progress INTEGER DEFAULT 0,total INTEGER DEFAULT 0,reason TEXT,saved TEXT,
                UNIQUE(account,location,item));
            CREATE TABLE IF NOT EXISTS subtitle_cues(
                draft TEXT NOT NULL,num INTEGER NOT NULL,start INTEGER NOT NULL,end INTEGER NOT NULL,
                source TEXT NOT NULL,image BLOB,text TEXT,PRIMARY KEY(draft,num));
            """)
            self.expire(db)

    @staticmethod
    def expire(db):
        db.execute(
            """DELETE FROM subtitle_drafts WHERE updated<? AND phase NOT IN ('reading','translating')""",
            (time.time() - 7 * 86400,),
        )
        db.execute(
            "DELETE FROM subtitle_cues WHERE draft NOT IN (SELECT id FROM subtitle_drafts)"
        )

    @staticmethod
    def get(db, who, ident):
        return job_from(
            db.execute(
                "SELECT * FROM subtitle_drafts WHERE id=? AND account=? AND (updated>? OR phase IN ('reading','translating'))",
                (ident, who, time.time() - 7 * 86400),
            ).fetchone()
        )

    def start_worker(self):
        if self.task and not self.task.done():
            return
        self.stop.clear()
        self.task = asyncio.create_task(self.run())

    async def close(self):
        self.stop.set()
        if self.task:
            await self.task

    async def run(self):
        # Only one CPU job at a time. Review drafts consume no worker slot.
        while not self.stop.is_set():
            with self.db() as db:
                row = db.execute(
                    "SELECT * FROM subtitle_drafts WHERE phase IN ('reading','translating') ORDER BY updated LIMIT 1"
                ).fetchone()
            if row is None:
                return
            job = job_from(row)
            if self.gate.held:
                await asyncio.sleep(0.5)
                continue
            try:
                with self.gate.admission():
                    await asyncio.to_thread(self.work, job)
            except Stopped:
                if self.stop.is_set():
                    return
            except Exception as exc:  # noqa: BLE001 - malformed media cannot stop other jobs
                message = str(exc) if isinstance(exc, SubtitleError) else FAILED
                with self.db() as db:
                    db.execute(
                        "UPDATE subtitle_drafts SET phase='failed', reason=?,revision=revision+1,updated=? WHERE id=? AND phase IN ('reading','translating')",
                        (message, time.time(), job["id"]),
                    )

    def verify(self, job):
        path = media.resolve(self.manager, job["location"], job["item"])
        media.verify(path, job["track"])
        return path

    def work(self, job):
        ident = job["id"]
        path = self.verify(job)
        if job["phase"] == "reading":
            prev = -1

            def progress(i, n):
                nonlocal prev
                if self.stop.is_set():
                    raise Stopped
                value = min(99, int(100 * i / n))
                if value == prev:
                    return
                prev = value
                with self.db() as db:
                    if not db.execute(
                        "UPDATE subtitle_drafts SET progress=? WHERE id=? AND phase='reading'",
                        (value, ident),
                    ).rowcount:
                        raise Stopped

            cues = media.extract(path, job["track"], job["lang"], progress)
            self.verify(job)
            pictures = job["track"]["format"] == "pgs"
            phase = (
                "ocr"
                if pictures
                else "translating"
                if job["lang"] != job["dest"]
                else "review"
            )
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                if not db.execute(
                    "UPDATE subtitle_drafts SET phase=?,total=?,progress=?,revision=revision+1,updated=? WHERE id=? AND phase='reading'",
                    (
                        phase,
                        len(cues),
                        0 if phase == "translating" else 100,
                        time.time(),
                        ident,
                    ),
                ).rowcount:
                    raise Stopped
                db.executemany(
                    "INSERT INTO subtitle_cues VALUES (?,?,?,?,?,?,?)",
                    [
                        (
                            ident,
                            i,
                            c["start"],
                            c["end"],
                            c["source"],
                            c.get("image"),
                            c["source"] if phase == "review" else None,
                        )
                        for i, c in enumerate(cues, 1)
                    ],
                )
            return
        while not self.stop.is_set():
            with self.db() as db:
                rows = db.execute(
                    "SELECT num,source FROM subtitle_cues WHERE draft=? AND text IS NULL ORDER BY num LIMIT 16",
                    (ident,),
                ).fetchall()
            if not rows:
                break
            output = translator().translate([x[1] for x in rows])
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                if not db.execute(
                    "UPDATE subtitle_drafts SET progress=?,updated=? WHERE id=? AND phase='translating'",
                    (int(100 * rows[-1][0] / job["total"]), time.time(), ident),
                ).rowcount:
                    raise Stopped
                db.executemany(
                    "UPDATE subtitle_cues SET text=? WHERE draft=? AND num=?",
                    [
                        (checked(text), ident, row[0])
                        for text, row in zip(output, rows, strict=True)
                    ],
                )
        if self.stop.is_set():
            raise Stopped
        self.verify(job)
        with self.db() as db:
            db.execute(
                "UPDATE subtitle_drafts SET phase='review',progress=100,revision=revision+1,updated=? WHERE id=? AND phase='translating'",
                (time.time(), ident),
            )

    async def options(self, body, who):
        path = await asyncio.to_thread(
            media.resolve, self.manager, body.location, body.item
        )
        tracks = await asyncio.to_thread(media.tracks, path)
        with self.db() as db:
            current = db.execute(
                "SELECT id FROM subtitle_drafts WHERE account=? AND location=? AND item=? AND (updated>? OR phase IN ('reading','translating'))",
                (who, body.location, body.item, time.time() - 7 * 86400),
            ).fetchone()
        return {
            "tracks": [public_track(item) for item in tracks],
            "model": available(),
            "draft": current[0] if current else None,
        }

    async def create(self, body, who):
        path = await asyncio.to_thread(
            media.resolve, self.manager, body.location, body.item
        )
        await media.check_download(self.manager, body.location, path)
        choices = await asyncio.to_thread(media.tracks, path)
        track = next((x for x in choices if x["id"] == body.track), None)
        if not track:
            raise SubtitleError(media.CHANGED)
        if track["language"] not in ("und", body.language):
            raise SubtitleError("Choose an English or Danish subtitle track.")
        dest = body.language if body.output == "original" else body.output
        ident = uuid.uuid4().hex
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            self.expire(db)
            if db.execute(
                "SELECT 1 FROM subtitle_drafts WHERE account=? AND item=? AND location=?",
                (who, body.item, body.location),
            ).fetchone():
                raise HTTPException(409, STALE)
            if (
                db.execute(
                    "SELECT COUNT(*) FROM subtitle_drafts WHERE account=?", (who,)
                ).fetchone()[0]
                >= 20
            ):
                raise HTTPException(409, "Discard an old subtitle draft first.")
            db.execute(
                """INSERT INTO subtitle_drafts(id,account,location,item,track,lang,dest,filename,phase,updated)
                        VALUES(?,?,?,?,?,?,?,?,'reading',?)""",
                (
                    ident,
                    who,
                    body.location,
                    body.item,
                    json.dumps(track),
                    body.language,
                    dest,
                    path.name,
                    time.time(),
                ),
            )
        self.start_worker()
        return {"id": ident}

    def status(self, who, ident, page):
        with self.db() as db:
            db.execute("BEGIN")
            job = self.get(db, who, ident)
            phase = job["phase"]
            count = job["total"]
            pages = max(1, (count + PAGE - 1) // PAGE)
            page = max(1, min(pages, page))
            data = {
                k: job[k]
                for k in (
                    "id",
                    "phase",
                    "progress",
                    "revision",
                    "total",
                    "reason",
                    "saved",
                    "lang",
                    "dest",
                    "filename",
                )
            }
            data.update(
                track=public_track(job["track"]), page=page, pages=pages, rows=[]
            )
            if phase in ("review", "ocr", "saved"):
                for r in db.execute(
                    "SELECT num,start,end,source,image,text FROM subtitle_cues WHERE draft=? ORDER BY num LIMIT ? OFFSET ?",
                    (ident, PAGE, (page - 1) * PAGE),
                ):
                    n, start, end, source, image, text = r
                    data["rows"].append(
                        {
                            "number": n,
                            "time": stamp(start) + " → " + stamp(end),
                            "source": source,
                            "image": base64.b64encode(image).decode("ascii")
                            if image and phase == "ocr"
                            else None,
                            "text": text,
                        }
                    )
        if phase == "review":
            path = self.verify(job)
            data["outputs"] = []
            for alt in (False, True):
                name = media.filename(path, job["dest"], job["track"]["forced"], alt)
                data["outputs"].append(
                    {
                        "name": name,
                        "alternate": alt,
                        "exists": media.occupied(path.parent, name),
                    }
                )
        return data

    def review(self, who, ident, body):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            job = self.get(db, who, ident)
            if (
                job["phase"] not in ("ocr", "review")
                or job["revision"] != body.revision
            ):
                raise HTTPException(409, STALE)
            pictures = job["phase"] == "ocr"
            column = "source" if pictures else "text"
            if len({x.number for x in body.edits}) != len(body.edits):
                raise HTTPException(422, STALE)
            for edit in body.edits:
                if not db.execute(
                    f"UPDATE subtitle_cues SET {column}=? WHERE draft=? AND num=?",
                    (checked(edit.value), ident, edit.number),
                ).rowcount:
                    raise HTTPException(409, STALE)
            phase = job["phase"]
            if body.approve:
                if not pictures:
                    raise HTTPException(409, STALE)
                if db.execute(
                    "SELECT 1 FROM subtitle_cues WHERE draft=? AND source='' LIMIT 1",
                    (ident,),
                ).fetchone():
                    raise SubtitleError(
                        "Enter text for all unreadable images before approval."
                    )
                phase = "translating" if job["lang"] != job["dest"] else "review"
                if phase == "review":
                    db.execute(
                        "UPDATE subtitle_cues SET text=source WHERE draft=?", (ident,)
                    )
            db.execute(
                "UPDATE subtitle_drafts SET phase=?,progress=?,revision=revision+1,updated=? WHERE id=?",
                (phase, 0 if phase == "translating" else 100, time.time(), ident),
            )
        if phase == "translating":
            self.start_worker()
        return {"revision": body.revision + 1}

    def export(self, who, ident, revision):
        with self.db() as db:
            db.execute("BEGIN")
            job = self.get(db, who, ident)
            if job["revision"] != revision:
                raise HTTPException(409, STALE)
            if job["phase"] == "ocr":
                raise HTTPException(409, REVIEW)
            if job["phase"] not in ("review", "saved"):
                raise HTTPException(409, BUSY)
            cues = [
                dict(row)
                for row in db.execute(
                    "SELECT start,end,text FROM subtitle_cues WHERE draft=? ORDER BY num",
                    (ident,),
                )
            ]
        if len(cues) != job["total"]:
            raise SubtitleError(FAILED)
        self.verify(job)
        return job, render(cues)

    async def commit(self, who, ident, body):
        if not body.confirmed:
            raise HTTPException(409, "Confirm the new SRT file before saving.")
        async with self.manager.lock, self.manager.cleanup.lock:
            job, data = await asyncio.to_thread(self.export, who, ident, body.revision)
            if job["saved"]:
                return {"saved": job["saved"]}
            path = self.verify(job)
            await media.check_download(self.manager, job["location"], path)
            name = media.filename(
                path, job["dest"], job["track"]["forced"], body.alternate
            )
            try:
                await asyncio.to_thread(media.publish, self.manager, job, name, data)
            except OSError as err:
                raise SubtitleError(media.ACCESS) from err
            with self.db() as db:
                db.execute(
                    "UPDATE subtitle_drafts SET phase='saved',saved=?,updated=? WHERE id=?",
                    (name, time.time(), ident),
                )
            return {"saved": name}

    def discard(self, who, ident):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            self.get(db, who, ident)
            db.execute("DELETE FROM subtitle_cues WHERE draft=?", (ident,))
            db.execute("DELETE FROM subtitle_drafts WHERE id=?", (ident,))
        return {"discarded": True}


def guarded(route):
    @functools.wraps(route)
    async def wrapper(*args, **kwargs):
        try:
            return await route(*args, **kwargs)
        except SubtitleError as err:
            raise HTTPException(409, str(err)) from None
        except (OSError, ValueError, sqlite3.Error):
            raise HTTPException(409, media.CHANGED) from None

    return wrapper


def install(app, authorized, manager, gate):
    engine = app.state.subtitles = Subtitles(manager, gate)
    session = Depends(authorized)

    def account(user=session):
        if user.get("role") == "viewer":
            raise HTTPException(403, "Read-only app access")
        return token("subtitle", owner(user))

    identity = Depends(account)

    @app.get(PREFIX)
    async def recent(who=identity):
        with engine.db() as db:
            rows = db.execute(
                """SELECT id,location,item,filename,phase FROM subtitle_drafts
                WHERE account=? AND (updated>? OR phase IN ('reading','translating')) ORDER BY updated DESC LIMIT 20""",
                (who, time.time() - 7 * 86400),
            )
            return {"drafts": [dict(r) for r in rows]}

    @app.post(PREFIX + "/tracks")
    @guarded
    async def tracks(body: Video, who=identity):
        return await engine.options(body, who)

    @app.post(PREFIX)
    @guarded
    async def begin(body: Selection, who=identity):
        async with engine.lock:
            return await engine.create(body, who)

    @app.get(PREFIX + "/{ident}")
    @guarded
    async def status(ident: str, page: int = 1, who=identity):
        return await asyncio.to_thread(engine.status, who, ident, page)

    @app.post(PREFIX + "/{ident}/review")
    @guarded
    async def review(ident: str, body: Review, who=identity):
        async with engine.lock:
            return engine.review(who, ident, body)

    @app.get(PREFIX + "/{ident}/download")
    @guarded
    async def download(ident: str, revision: int, who=identity):
        job, data = await asyncio.to_thread(engine.export, who, ident, revision)
        return Response(
            data,
            media_type="application/x-subrip",
            headers={
                "Content-Disposition": 'attachment; filename="subtitles.'
                + job["dest"]
                + '.srt"'
            },
        )

    @app.post(PREFIX + "/{ident}/save")
    @guarded
    async def save(ident: str, body: Save, who=identity):
        async with engine.lock:
            return await engine.commit(who, ident, body)

    @app.delete(PREFIX + "/{ident}")
    @guarded
    async def discard(ident: str, who=identity):
        async with engine.lock:
            return engine.discard(who, ident)
