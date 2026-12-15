"""Persistent, owner-scoped library receipts. Scanning never calls a copy or add endpoint."""

import asyncio
import hashlib
import json
import os
import re
import secrets
import sqlite3
import stat
import tempfile
import time
from pathlib import Path
from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

PROVIDERS = Literal["plex", "jellyfin"]
PURPOSE = Literal["download", "upload"]
VIDEO = re.compile(r".+\.(?:mp4|m4v|mkv|avi|webm|mov|mpg|mpeg|m2ts|ts|wmv|flv)$", re.I)


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: PROVIDERS
    choice: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirmed: Literal[True]


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["progress", "retry", "check", "jellyfin-all"]


def owner(session):
    if session.get("role") != "administrator" or session.get("scope"):
        raise HTTPException(403, "Library access requires an administrator")
    return str(session.get("id") or "local")


def regular(root, relative, size=None):
    if (
        not isinstance(relative, str)
        or len(relative) > 1024
        or not VIDEO.fullmatch(relative)
        or "\\" in relative
        or any(ord(char) < 32 or ord(char) == 127 for char in relative)
        or any(not part or part.startswith(".") for part in relative.split("/"))
    ):
        raise ValueError()
    path = root / relative
    if path.resolve(strict=True) != path:
        raise ValueError()
    details = path.stat(follow_symlinks=False)
    if (
        not stat.S_ISREG(details.st_mode)
        or not details.st_size
        or (size is not None and size != details.st_size)
    ):
        raise ValueError()
    return [details.st_dev, details.st_ino, details.st_size, details.st_mtime_ns]


def public(data):
    return {
        k: data[k]
        for k in (
            "id",
            "purpose",
            "provider",
            "name",
            "path",
            "file",
            "state",
            "issue",
            "created",
            "count",
            "job",
            "requested",
            "found",
        )
        if k in data
    }


class Publications:
    def __init__(self, database, call, helper, storage=None, qbit=None):
        self.database, self.call, self.helper = database, call, helper
        self.storage, self.qbit = storage, qbit
        self.busy = set()
        with database() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS library_publications (
                id TEXT PRIMARY KEY,owner TEXT NOT NULL,identity TEXT NOT NULL,
                created REAL NOT NULL,receipt TEXT NOT NULL,UNIQUE(owner,identity))""")
            db.execute(
                "CREATE INDEX IF NOT EXISTS publication_owner ON library_publications(owner,created)"
            )

    def directory(self, choice, probe=False):
        location, folder = choice["location"], choice["folder"]
        if choice["purpose"] == "upload":
            _, path = self.helper.destinations.directory(location, folder)
            if self.storage:
                _, mirror = self.storage.directory(location, folder, writable=True)
                if not path.samefile(mirror):
                    raise ValueError()
        else:
            if not self.storage:
                raise ValueError()
            _, path = self.storage.directory(location, folder, writable=True)
        if probe:
            with tempfile.TemporaryFile(dir=path) as f:
                f.write(b"ok")
                f.flush()
                os.fsync(f.fileno())
        return path

    async def catalog(self, session, provider, purpose):
        owner(session)
        try:
            reply = await self.call(
                session, {"action": "list", "provider": provider, "purpose": purpose}
            )
        except HTTPException as error:
            if error.status_code in {401, 403}:
                raise
            return {"state": "offline", "libraries": []}
        rows = []
        for item in reply.get("libraries", [])[:200]:
            choice = {**item, "purpose": purpose}
            try:
                await asyncio.to_thread(self.directory, choice)
            except (OSError, ValueError, RuntimeError, KeyError, HTTPException):
                continue
            rows.append(choice)
        state = (
            "ready"
            if rows
            else ("storage" if reply.get("libraries") else reply.get("state", "offline"))
        )
        return {"state": state, "libraries": rows}

    async def select(self, session, selection, purpose):
        choices = await self.catalog(session, selection.provider, purpose)
        choice = next((x for x in choices["libraries"] if x["id"] == selection.choice), None)
        if not choice:
            raise HTTPException(409, "Refresh the library list and confirm the folder again")
        try:
            await asyncio.to_thread(self.directory, choice, True)
        except (OSError, ValueError, RuntimeError, HTTPException):
            raise HTTPException(409, "The selected library folder is not writable") from None
        return choice

    async def before_download(self, session, selection, location, folder, cleanup):
        if not selection:
            return None
        choice = await self.select(session, selection, "download")
        if (location, folder) != (choice["location"], choice["folder"]):
            raise HTTPException(409, "Refresh the library list and confirm the folder again")
        if cleanup.mode != "never" and cleanup.delete_files:
            raise HTTPException(409, "Turn off automatic file deletion for a library download")
        return choice

    def track(self, session, choice, *, hashes=None, job=None):
        user = owner(session)
        if not job and not hashes:
            raise HTTPException(422, "Missing torrent identity")
        identity = hashlib.sha256(
            json.dumps([choice["id"], job or sorted(hashes)]).encode()
        ).hexdigest()
        data = {
            **choice,
            "id": secrets.token_hex(16),
            "choice": choice["id"],
            "state": "waiting",
            "issue": "",
            "file": "",
            "created": time.time(),
            "job": job,
            "hashes": hashes,
        }
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT receipt FROM library_publications WHERE owner=? AND identity=?",
                (user, identity),
            ).fetchone()
            if row:
                return json.loads(row[0]), False
            db.execute(
                "INSERT INTO library_publications VALUES(?,?,?,?,?)",
                (data["id"], user, identity, data["created"], json.dumps(data)),
            )
        return data, True

    def saved(self, data, user):
        with self.database() as db:
            db.execute(
                "UPDATE library_publications SET receipt=? WHERE id=? AND owner=?",
                (json.dumps(data), data["id"], user),
            )
        return public(data)

    def history(self, session, job=None):
        with self.database() as db:
            rows = db.execute(
                """SELECT receipt FROM library_publications WHERE owner=?
                AND (? IS NULL OR json_extract(receipt,'$.job')=?)
                ORDER BY json_extract(receipt,'$.state')='found',created DESC LIMIT 100""",
                (owner(session), job, job),
            ).fetchall()
        return [public(json.loads(row[0])) for row in rows]

    def upload_result(self, job):
        # Both the standalone gateway and the embedded uploader scope shared
        # preparation jobs to their existing administrator owner, "studio".
        with self.helper.database() as db:
            row = db.execute(
                "SELECT state,result FROM upload_jobs WHERE id=? AND owner='studio'", (job,)
            ).fetchone()
        if not row:
            raise HTTPException(404, "Upload job not found")
        if row["state"] in {"working", "queued"}:
            return None
        if row["state"] != "done":
            raise ValueError()
        return json.loads(row["result"])

    async def export(self, session, job, selection):
        owner(session)
        choice = await self.select(session, selection, "upload")
        try:
            result = self.upload_result(job)
            if (
                not result
                or result.get("mediaMode") in {"source", "in_place"}
                or not result.get("videos")
            ):
                raise ValueError()
        except ValueError:
            raise HTTPException(409, "Choose a completed media copy") from None
        data, fresh = self.track(session, choice, job=job)
        if not fresh:
            return public(data)
        target = result.get("destination") or {}
        if target.get("location") != choice["location"] or not self.under(
            target.get("folder", ""), choice["folder"]
        ):
            try:
                self.helper.export_to_library(job, choice["location"], choice["folder"])
            except Exception:
                with self.database() as db:
                    db.execute(
                        "DELETE FROM library_publications WHERE id=? AND owner=?",
                        (data["id"], owner(session)),
                    )
                raise
        return public(data)

    @staticmethod
    def under(path, folder):
        return not folder or path == folder or path.startswith(folder + "/")

    def uploaded(self, data, root):
        result = self.upload_result(data["job"])
        if not result:
            return
        dest = result.get("destination") or {}
        if (
            dest.get("location") != data["location"]
            or result.get("destinationError")
            or not self.under(dest.get("folder", ""), data["folder"])
        ):
            raise ValueError()
        content = Path(result["contentFolder"])
        candidates = (
            [content / video["file"] for video in result["videos"]]
            if content.is_dir()
            else [content]
        )
        files = []
        for path in candidates:
            relative = str(path.relative_to(root))
            size = regular(root, relative)[2]
            files.append((size, relative))
        if not files:
            raise ValueError()
        return max(files)[1], max(files)[0], len(files)

    async def downloaded(self, data):
        async def read(endpoint, params):
            response = await self.qbit("/api/v2/torrents/" + endpoint, payload=params)
            if response.status_code != 200:
                raise ValueError()
            rows = response.json()
            if not isinstance(rows, list):
                raise ValueError()
            return rows

        rows = await read("info", {"hashes": "|".join(data["hashes"])})
        if not rows:
            return
        if len(rows) != 1 or rows[0]["hash"].lower() not in data["hashes"]:
            raise ValueError()
        row = rows[0]
        if row.get("progress") != 1 or row.get("state") in {
            "moving",
            "checkingDL",
            "checkingUP",
            "checkingResumeData",
            "metaDL",
        }:
            return
        expected = self.storage.destination(data["location"], data["folder"])
        if row["save_path"].rstrip("/") != expected:
            raise ValueError()
        files = await read("files", {"hash": row["hash"]})
        videos = [
            (x["size"], x["name"])
            for x in files
            if x.get("priority", 1) > 0 and x.get("progress") == 1 and VIDEO.fullmatch(x["name"])
        ]
        if not videos:
            raise ValueError()
        return max(videos)[1], max(videos)[0], len(videos)

    async def advance(self, session, identifier, action):
        user = owner(session)
        if identifier in self.busy:
            raise HTTPException(409, "Library check already running")
        self.busy.add(identifier)
        try:
            with self.database() as db:
                row = db.execute(
                    "SELECT receipt FROM library_publications WHERE id=? AND owner=?",
                    (identifier, user),
                ).fetchone()
            if not row:
                raise HTTPException(404, "Library receipt not found")
            data = json.loads(row[0])
            if data["state"] == "found":
                return public(data)
            if action == "jellyfin-all" and not (
                data["provider"] == "jellyfin" and data["state"] == "requested"
            ):
                raise HTTPException(409, "Request a targeted scan first")
            try:
                root = await asyncio.to_thread(self.directory, data)
                if data["state"] == "waiting":
                    ready = (
                        await self.downloaded(data)
                        if data["purpose"] == "download"
                        else await asyncio.to_thread(self.uploaded, data, root)
                    )
                    if not ready:
                        data["issue"] = ""
                        return self.saved(data, user)
                    relative, size, count = ready
                    signature = await asyncio.to_thread(regular, root, relative, size)
                    data.update(
                        state="saved", file=relative, signature=signature, count=count, issue=""
                    )
                    self.saved(data, user)
                elif await asyncio.to_thread(regular, root, data["file"]) != data["signature"]:
                    raise ValueError()
            except (
                HTTPException,
                OSError,
                RuntimeError,
                ValueError,
                TypeError,
                KeyError,
                AttributeError,
            ):
                data["issue"] = "file"
                return self.saved(data, user)
            # A retry starts at verification of the committed file. Never re-enqueue the copy.
            step = (
                "check"
                if data["state"] == "requested" and action not in {"retry", "jellyfin-all"}
                else "scan"
            )
            if action == "jellyfin-all":
                step = action
            try:
                reply = await self.call(
                    session,
                    {
                        "provider": data["provider"],
                        "purpose": data["purpose"],
                        "action": step,
                        "choice": data["choice"],
                        "file": data["file"],
                        "offset": data.get("offset", 0) if step == "check" else 0,
                    },
                )
            except HTTPException as exc:
                if exc.status_code in {401, 403}:
                    raise
                reply = {"state": "offline"}
            state = reply.get("state")
            if step == "check" and state == "found":
                data.update(state="found", found=time.time(), issue="")
            elif step == "check" and state == "pending":
                data.update(offset=reply.get("offset", 0), issue="")
            elif step != "check" and state == "requested":
                data.update(state="requested", offset=0, requested=time.time(), issue="")
            else:
                data["issue"] = (
                    state
                    if state in {"changed", "offline", "key", "stopped", "storage", "missing"}
                    else "offline"
                )
            return self.saved(data, user)
        finally:
            self.busy.discard(identifier)

    async def work_once(self):
        # The installation owns one service process. Never persist or extend user tokens.
        with self.database() as db:
            row = db.execute(
                """SELECT id,owner,receipt FROM library_publications
                WHERE json_extract(receipt,'$.state') IN ('waiting','requested','saved')
                  AND json_extract(receipt,'$.issue')=''
                  AND (json_extract(receipt,'$.state')!='requested'
                    OR json_extract(receipt,'$.requested')>?)
                  AND COALESCE(json_extract(receipt,'$.checked'),0)<?
                ORDER BY COALESCE(json_extract(receipt,'$.checked'),0),created LIMIT 1""",
                (time.time() - 900, time.time() - 12),
            ).fetchone()
            if not row or row[0] in self.busy:
                return
            db.execute(
                "UPDATE library_publications SET receipt=json_set(receipt,'$.checked',?) WHERE id=?",
                (time.time(), row[0]),
            )
            session = {"id": row[1], "role": "administrator"}
            if self.storage:
                bound = db.execute(
                    """SELECT h.digest FROM hub_sessions h JOIN sessions s ON s.digest=h.digest
                    WHERE h.user_id=? AND s.expires>? ORDER BY s.expires DESC LIMIT 1""",
                    (row[1], time.time()),
                ).fetchone()
                if not bound:
                    return
                session["digest"] = bound[0]
        await self.advance(session, row[0], "progress")

    async def run(self):
        while True:
            await asyncio.sleep(4)
            try:
                await self.work_once()
            except (
                HTTPException,
                OSError,
                ValueError,
                TypeError,
                RuntimeError,
                KeyError,
                AttributeError,
                sqlite3.Error,
            ):
                # The receipt remains available for an explicit, authenticated retry.
                continue

    def install(self, app, authorized):
        @app.get("/api/library/catalog")
        async def catalog(provider: PROVIDERS, purpose: PURPOSE, session=Depends(authorized)):
            return await self.catalog(session, provider, purpose)

        @app.get("/api/library/receipts")
        def history(job: str | None = None, session=Depends(authorized)):
            return {"receipts": self.history(session, job)}

        @app.post("/api/library/upload/{job}")
        async def export(job: str, body: Selection, session=Depends(authorized)):
            return await self.export(session, job, body)

        @app.post("/api/library/receipts/{identifier}")
        async def step(identifier: str, body: Step, session=Depends(authorized)):
            return await self.advance(session, identifier, body.action)
