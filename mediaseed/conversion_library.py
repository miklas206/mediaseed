"""Explicit inventory of existing videos. No tracker or torrent writes."""

import asyncio
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import time
import uuid
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from mediaseed import conversion_nfo
from mediaseed.conversion import VIDEO, TERMINAL, STABLE, atomic, fingerprint
from mediaseed.conversion_naming import converted_path, library_folder
from mediaseed.moves import file_path
from mediaseed.conversion_quality import SCHEMA, comparison, describe

LIMIT = 10000
ALLOWED_FORMATS = "matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,avi,mpegts,mpeg"
ID = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
LOCATION = r"^[A-Za-z0-9-]{1,64}$"
EPISODE = re.compile(
    r"(?i)(?:^|[\s._(-])(?:s\d{1,3}[ ._-]*e\d{1,4}|\d{1,3}x\d{1,4})(?!\d)"
)
SEASON = re.compile(r"(?i)^(?:(?:season|sæson|s)[ ._-]*\d{1,3}|specials)$")


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    location: str = Field(pattern=LOCATION)


class Scan(Choice):
    folder: str = Field(default="", max_length=900)


class Skip(Choice):
    item: ID
    kind: Literal["file", "series", "folder"]


class Restore(Choice):
    rule: ID


class Add(Choice):
    pc: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    items: list[ID] = Field(min_length=1, max_length=25)
    destination: str = Field(pattern=LOCATION)
    bitrate: Literal[20, 30, 40] = 30
    release_tag: str = Field(
        default="MDTech", pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$"
    )


def token(*parts):
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def series_for(name):
    """Match season folders across episodes. Keep identically named shows in separate trees apart."""
    path = Path(name)
    match = EPISODE.search(path.stem)
    parent = path.parent
    season = bool(SEASON.fullmatch(parent.name))
    if not match and not season:
        return ""
    if season:
        parent = parent.parent
    prefix = path.stem[: match.start()].strip(" ._-(") if match else ""
    title = re.sub(r"[ ._]+", " ", prefix).strip() or parent.name
    if not title:
        return ""
    # Prefer the show directory for bare episode names or grouped seasons.
    if season and parent.name:
        return parent.as_posix()
    return (
        str(parent / title)
        if parent.name.casefold() != title.casefold()
        else parent.as_posix()
    )


def readable(name):
    return (
        len(name) <= 970
        and not name.startswith(".")
        and "\\" not in name
        and not any(ord(ch) < 32 or 0xD800 <= ord(ch) <= 0xDFFF for ch in name)
    )


def check_folder(root, start):
    for ancestor in [start, *start.parents]:
        if (ancestor / ".mediaseed-converted.json").exists():
            raise HTTPException(422, "Choose an approved library folder")
        if ancestor == root:
            break


def inventory(root, folder, scope, local):
    start = file_path(root, folder) if folder else root
    if (
        not start.is_dir()
        or start.resolve(strict=True) != start
        or any(not readable(part) for part in Path(folder).parts)
        or (local and Path(folder).parts[:1] == ("media",))
    ):
        raise HTTPException(422, "Choose an approved library folder")
    check_folder(root, start)
    rows = []
    issues = 0
    truncated = False

    def error(_):
        nonlocal issues
        issues += 1

    count = 0
    for current, dirs, names, fd in os.fwalk(
        start, topdown=True, follow_symlinks=False, onerror=error
    ):
        count += 1
        if count > 30000 or len(rows) >= LIMIT:
            truncated = True
            break
        here = Path(current)
        if ".mediaseed-converted.json" in names:
            dirs.clear()
            continue
        dirs[:] = sorted(
            (
                d
                for d in dirs
                if readable(d)
                and d.casefold()
                not in {
                    "seedingmappe",
                    "seeder",
                    "@eadir",
                    "#recycle",
                    "$recycle.bin",
                    "lost+found",
                }
                and not (local and here == root and d == "media")
                and len((here / d).relative_to(root).parts) < 40
            ),
            key=str.casefold,
        )
        for name in sorted(names, key=str.casefold):
            if not readable(name) or Path(name).suffix.lower() not in VIDEO:
                continue
            if len(rows) >= LIMIT:
                truncated = True
                break
            rel = (here / name).relative_to(root).as_posix()
            try:
                s = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if not stat.S_ISREG(s.st_mode) or not s.st_size or len(rel) > 980:
                    continue
                identity = [s.st_size, s.st_mtime_ns, s.st_dev, s.st_ino]
                rows.append(
                    dict(
                        id=token(scope, rel, identity),
                        name=rel,
                        identity=identity,
                        series=series_for(rel),
                        folder=rel.rpartition("/")[0],
                    )
                )
            except OSError:
                issues += 1
    return dict(
        folder=folder, at=time.time(), rows=rows, issues=issues, truncated=truncated
    )


def metadata(path, identity):
    # Only ordinary local movie containers. Never follow playlists, URLs or attached covers.
    if fingerprint(path) != identity:
        raise ValueError()
    with open(path, "rb", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW)) as source:
        info = os.fstat(source.fileno())
        if [info.st_size, info.st_mtime_ns, info.st_dev, info.st_ino] != identity:
            raise ValueError()
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-threads",
                "1",
                "-protocol_whitelist",
                "file",
                "-format_whitelist",
                ALLOWED_FORMATS,
                "-analyzeduration",
                "3000000",
                "-probesize",
                "5000000",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                "/proc/self/fd/" + str(source.fileno()),
            ],
            capture_output=True,
            pass_fds=(source.fileno(),),
            timeout=14,
            check=True,
        )
    header = describe(json.loads(result.stdout))
    if fingerprint(path) != identity:
        raise ValueError()
    return comparison(header, identity[0])


def ledger(db, library_only=False):
    result = {}
    # The visible history is limited and can be cleared. The conversion ledger is durable.
    for (raw,) in db.execute(
        "SELECT document FROM media_conversions WHERE status!='cancelled' ORDER BY created"
    ):
        job = json.loads(raw)
        if library_only and job.get("kind") != "library":
            continue
        if (
            job.get("kind") == "mux"
            or job.get("convertedRemoval", {}).get("status") == "removed"
        ):
            continue
        for item in job["files"]:
            if item.get("identity"):
                result[tuple(item["identity"])] = job["status"]
    return result


def rule_keys(row):
    yield ("file", row["name"])
    if row["series"]:
        yield ("series", row["series"].casefold())
    for directory in Path(row["name"]).parents:
        if directory.parts:
            yield ("folder", directory.as_posix())


def check_original(manager, job):
    location = job["libraryLocation"]
    _, root = manager.storage.directory(location)
    if scope_for(root, location) != job["libraryScope"]:
        raise ValueError("Library mount changed")
    source = file_path(root, job["libraryPath"])
    if (
        source != Path(job["source"]) / job["files"][0]["name"]
        or fingerprint(source) != job["files"][0]["identity"]
    ):
        raise ValueError("Original changed")
    _, destination = manager.storage.directory(job["libraryOutput"], writable=True)
    if scope_for(destination, job["libraryOutput"]) != job["outputScope"]:
        raise ValueError("Output mount changed")
    if Path(job["work"]) != destination / ".incomplete" / (
        "mediaseed-conversion-" + job["id"]
    ):
        raise ValueError()
    parent = (
        destination
        if job["libraryOutput"] == "converted-movies"
        else destination / "Konverteret"
    )
    if (
        Path(job["destination"]).parent != parent
        or parent.resolve(strict=True) != parent
    ):
        raise ValueError()


def scope_for(root, location):
    info = root.stat()
    return token(location, str(root), info.st_dev, info.st_ino)


def owner(session):
    return str(session.get("id") or session.get("username") or "local")


class Library:
    def __init__(self, manager):
        self.manager = manager
        self.db = manager.database
        self.scanning = None
        self.task = None
        self.failure = {}
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS conversion_library(
                    location TEXT PRIMARY KEY, scope TEXT NOT NULL, document TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS conversion_library_headers(
                    id TEXT PRIMARY KEY, location TEXT NOT NULL, header TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS conversion_library_skips(
                    owner TEXT NOT NULL,scope TEXT NOT NULL,id TEXT NOT NULL,
                    kind TEXT NOT NULL, value TEXT NOT NULL, label TEXT NOT NULL,
                    PRIMARY KEY(owner,scope,id));
            """)

    def root(self, location):
        _, path = self.manager.storage.directory(location)
        return path, scope_for(path, location)

    def snapshot(self, db, location, scope):
        found = db.execute(
            "SELECT document FROM conversion_library WHERE location=? AND scope=?",
            (location, scope),
        ).fetchone()
        return (
            json.loads(found[0])
            if found
            else dict(at=None, rows=[], folder="", issues=0, truncated=False)
        )

    def rules(self, db, who, scope):
        return {
            (kind, value): dict(id=key, kind=kind, label=label)
            for key, kind, value, label in db.execute(
                "SELECT id,kind,value,label FROM conversion_library_skips WHERE owner=? AND scope=? ORDER BY label",
                (who, scope),
            )
        }

    def rows(self, db, location, who, scope):
        snapshot = self.snapshot(db, location, scope)
        rules = self.rules(db, who, scope)
        history = ledger(db)
        headers = {
            key: json.loads(data)
            for key, data in db.execute(
                "SELECT id,header FROM conversion_library_headers WHERE location=?",
                (location,),
            )
        }
        counts = dict(
            remaining=0, queued=0, complete=0, skipped=0, failed=0, pending=0, unknown=0
        )
        rows = snapshot.pop("rows")
        for row in rows:
            key = row["id"]
            status = history.get(tuple(row["identity"]))
            rule = next((rules[r] for r in rule_keys(row) if r in rules), None)
            state = (
                "complete"
                if status == "complete"
                else "failed"
                if status == "error"
                else "queued"
                if status
                else "skipped"
                if rule
                else "remaining"
            )
            row.update(
                status=status,
                state=state,
                rule=rule,
                bytes=row["identity"][0],
                header=headers.get(key),
            )
            counts[state] += 1
            if key not in headers:
                counts["pending"] += 1
            elif not row["header"]:
                counts["unknown"] += 1
        snapshot.update(counts=counts, total=len(rows), rules=list(rules.values()))
        return snapshot, rows

    def listing(self, location, who, view="remaining", page=1, query="", order="name"):
        _, scope = self.root(location)
        with self.db() as db:
            snapshot, rows = self.rows(db, location, who, scope)
        if view == "queued":
            selected = {"queued", "failed"}
        else:
            selected = {view}
        from mediaseed.conversion_titles import identify
        needle = query.casefold().strip()
        def matches(row):
            if row["state"] not in selected:
                return False
            if not needle or needle in row["name"].casefold():
                return True
            film = identify(row["name"])
            return needle in (film["displayTitle"] + " " + str(film["releaseYear"] or "")).casefold()

        rows = [r for r in rows if matches(r)]
        if order == "year":
            rows.sort(key=lambda r: (identify(r["name"])["releaseYear"] or 9999, r["name"].casefold()))
        elif order == "size":
            rows.sort(key=lambda r: -r["bytes"])
        elif order == "rate":
            rows.sort(key=lambda r: -(r["header"] or {}).get("totalBps", 0))
        else:
            rows.sort(key=lambda r: r["name"].casefold())
        pages = max(1, (len(rows) + 29) // 30)
        page = min(pages, page)
        worker = self.manager.readiness()
        if worker["ready"] and "conversion-audio-v2" not in worker.get(
            "capabilities", []
        ):
            worker = {
                "ready": False,
                "reason": "Update the conversion worker before using conversion options. Existing jobs are preserved.",
            }
        return dict(
            snapshot,
            scanning=self.scanning == location,
            busy=bool(self.scanning),
            failure=self.failure.get(location, ""),
            ready=worker["ready"],
            reason=worker["reason"],
            matches=len(rows),
            page=page,
            pages=pages,
            rows=[
                {k: v for k, v in row.items() if k != "identity"} | {"film": self.manager.film(row["name"])}
                for row in rows[(page - 1) * 30 : page * 30]
            ],
        )

    def index(self, location, root, folder, scope):
        snapshot = inventory(root, folder, scope, location == "local")
        if self.root(location) != (root, scope):
            raise ValueError()
        with self.db() as db:
            db.execute(
                "INSERT OR REPLACE INTO conversion_library VALUES(?,?,?)",
                (location, scope, json.dumps(snapshot)),
            )
            # Retain successful headers only for the current snapshot.
            ids = {r["id"] for r in snapshot["rows"]}
            stale = [
                (key,)
                for key, raw in db.execute(
                    "SELECT id,header FROM conversion_library_headers WHERE location=?",
                    (location,),
                )
                if key not in ids or json.loads(raw).get("schema") != SCHEMA
            ]
            db.executemany("DELETE FROM conversion_library_headers WHERE id=?", stale)
        return snapshot

    def measure(self, location, root, scope, entries):
        if self.root(location) != (root, scope):
            raise ValueError()
        results = []
        for row in entries:
            try:
                header = {**metadata(file_path(root, row["name"]), row["identity"]), "schema": SCHEMA}
            except (
                HTTPException,
                OSError,
                KeyError,
                IndexError,
                StopIteration,
                TypeError,
                ArithmeticError,
                ValueError,
                subprocess.SubprocessError,
            ):
                header = {}
            results.append((row["id"], location, json.dumps(header)))
        with self.db() as db:
            db.executemany(
                "INSERT OR REPLACE INTO conversion_library_headers VALUES(?,?,?)",
                results,
            )

    async def scan(self, body, root, scope):
        try:
            snapshot = await asyncio.to_thread(
                self.index, body.location, root, body.folder, scope
            )
            with self.db() as db:
                cached = {
                    key
                    for (key,) in db.execute(
                        "SELECT id FROM conversion_library_headers WHERE location=?",
                        (body.location,),
                    )
                }
            todo = [r for r in snapshot["rows"] if r["id"] not in cached]
            for i in range(0, len(todo), 4):
                await asyncio.to_thread(
                    self.measure, body.location, root, scope, todo[i : i + 4]
                )
        except (HTTPException, ValueError, OSError):
            self.failure[body.location] = (
                "Check that the folder is still connected and readable."
            )
        except Exception:
            self.failure[body.location] = (
                "Library scan stopped. Check storage and scan again."
            )
        finally:
            self.scanning = None

    async def start(self, body):
        if self.scanning:
            raise HTTPException(409, "Another library scan is running")
        root, scope = self.root(body.location)
        self.manager.storage.directory(body.location, body.folder)
        if any(not readable(part) for part in Path(body.folder).parts):
            raise HTTPException(422, "Choose an approved library folder")
        check_folder(root, root / body.folder)
        self.scanning = body.location
        self.failure.pop(body.location, None)
        self.task = asyncio.create_task(self.scan(body, root, scope))
        return {"accepted": True}

    async def close(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    def skip(self, body, who):
        _, scope = self.root(body.location)
        with self.db() as db:
            snapshot, rows = self.rows(db, body.location, who, scope)
            item = next((r for r in rows if r["id"] == body.item), None)
            if not item or item["state"] != "remaining":
                raise HTTPException(409, "Refresh your library selection")
            key = next((k for k in rule_keys(item) if k[0] == body.kind), None)
            if not key:
                raise HTTPException(422, "Choose an existing file, series or folder")
            affected = [r for r in rows if key in rule_keys(r)]
            if any(r["state"] in ("queued", "failed") for r in affected):
                raise HTTPException(
                    409, "Finish or cancel the conversion before skipping these files"
                )
            label = item["series"] if body.kind == "series" else key[1]
            db.execute(
                "INSERT OR IGNORE INTO conversion_library_skips VALUES(?,?,?,?,?,?)",
                (who, scope, token(scope, key), *key, label),
            )
        return dict(changed=sum(r["state"] == "remaining" for r in affected))

    def restore(self, body, who):
        _, scope = self.root(body.location)
        with self.db() as db:
            count = db.execute(
                "DELETE FROM conversion_library_skips WHERE owner=? AND scope=? AND id=?",
                (who, scope, body.rule),
            ).rowcount
        if not count:
            raise HTTPException(404, "Skip rule not found")
        return dict(restored=True)

    def plan(self, body, who):
        manager = self.manager
        policy = manager.preferences(who)['options']
        root, scope = self.root(body.location)
        _, out = manager.storage.directory(body.destination, writable=True)
        library = out if body.destination == "converted-movies" else out / "Konverteret"
        if library.is_symlink() or (library.exists() and not library.is_dir()):
            raise HTTPException(409, "Choose another output folder")
        with self.db() as db:
            _, rows = self.rows(db, body.location, who, scope)
        selected = {
            row["id"]: row
            for row in rows
            if row["state"] == "remaining" and row["id"] in body.items
        }
        if len(selected) != len(body.items):
            raise HTTPException(409, "Refresh your library selection")
        active = [j for j in manager.records() if j["status"] not in TERMINAL]
        if len(selected) + len(active) > 50:
            raise HTTPException(409, "Finish or cancel pending conversions first")
        taken = {str(j["destination"]).casefold() for j in active}
        seen = set()
        jobs = []
        # Follow the order shown at review, never the order of the filesystem walk.
        for key in body.items:
            row = selected[key]
            path = file_path(root, row["name"])
            if fingerprint(path) != row["identity"] or tuple(row["identity"]) in seen:
                raise ValueError()
            seen.add(tuple(row["identity"]))
            if body.pc:
                from mediaseed.conversion_pc_media import compatible

                try:
                    compatible(path)
                except (
                    OSError,
                    ValueError,
                    TypeError,
                    KeyError,
                    IndexError,
                    StopIteration,
                    subprocess.SubprocessError,
                ):
                    raise HTTPException(
                        409,
                        "This file needs the server encoder. Choose Server for HDR, Dolby Vision or unsupported formats.",
                    ) from None
            name = path.name
            entry = dict(
                name=name,
                index=0,
                identity=row["identity"],
                size=row["bytes"],
                output=converted_path(name, body.bitrate, body.release_tag),
            )
            identifier = uuid.uuid4().hex
            target = library / library_folder([entry], name, identifier)
            if (
                target.exists()
                or target.is_symlink()
                or str(target).casefold() in taken
                or (path.parent != root and target.is_relative_to(path.parent))
            ):
                raise HTTPException(
                    409,
                    "A converted release with this name already exists. Choose another tag or destination.",
                )
            taken.add(str(target).casefold())
            companions = []
            source_nfos = []
            for sidecar in path.parent.iterdir():
                suffix = sidecar.name[len(path.stem) :]
                if (
                    not sidecar.name.startswith(path.stem + ".")
                    or sidecar.suffix.lower()
                    not in {".srt", ".ass", ".ssa", ".vtt", ".idx", ".sub", ".nfo", ".jpg", ".jpeg", ".png"}
                    or not readable(sidecar.name)
                    or sidecar.is_symlink()
                    or not sidecar.is_file()
                ):
                    continue
                if sidecar.suffix.lower() == ".nfo":
                    if sidecar.stem != path.stem:
                        continue
                    if policy['archive_nfo']:
                        conversion_nfo.capture(source_nfos, sidecar, name)
                    if not policy['copy_nfo']:
                        continue
                if sidecar.suffix.lower() in {'.jpg','.jpeg','.png'} and not policy['copy_images']:
                    continue
                output = Path(entry["output"]).stem + suffix
                if len(output.encode()) > 255 or len(companions) >= 100:
                    raise ValueError()
                companions.append(
                    dict(
                        name=sidecar.name, output=output, identity=fingerprint(sidecar)
                    )
                )
            jobs.append(
                dict(
                    id=identifier,
                    created=time.time(),
                    status="queued",
                    kind="library",
                    audioAc3Backup=True,
                    hash="",
                    added=None,
                    name=name,
                    bitrate=body.bitrate,
                    source=str(path.parent),
                    files=[entry],
                    work=str(
                        out / ".incomplete" / ("mediaseed-conversion-" + identifier)
                    ),
                    destination=str(target),
                    releaseTag=body.release_tag,
                    companions=companions,
                    _source_nfos=source_nfos,
                    error=None,
                    originalBytes=row["bytes"],
                    libraryScope=scope,
                    libraryLocation=body.location,
                    libraryPath=row["name"],
                    libraryOutput=body.destination,
                    outputScope=scope_for(out, body.destination),
                )
            )
        required = sum(
            j["originalBytes"] * (2 if body.pc else 1)
            + sum(x["identity"][0] for x in j["companions"])
            for j in jobs
        )
        if shutil.disk_usage(out).free < required + 1024**3:
            raise HTTPException(409, "Not enough space for separate converted copies")
        manager.storage.incomplete(manager.storage.destination(body.destination, ""))
        library.mkdir(exist_ok=True)
        if library.resolve(strict=True) != library:
            raise ValueError()
        return jobs

    def commit(self, jobs):
        manager = self.manager
        if manager.queue:
            manager.queue.mkdir(mode=0o700, parents=True, exist_ok=True)
        created = []
        try:
            for job in jobs:
                check_original(manager, job)
                work = Path(job["work"])
                if work.resolve() != work:
                    raise ValueError()
                work.mkdir(mode=0o700)
                created.append(work)
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                active = ledger(db)
                if any(tuple(j["files"][0]["identity"]) in active for j in jobs):
                    raise HTTPException(409, "Refresh your library selection")
                for job in jobs:
                    entries = job.pop('_source_nfos', [])
                    if entries:
                        job['sourceNfos'] = [name for _,name,_ in entries]
                        conversion_nfo.store(db,job['id'],entries)
                    if job.get("pc"):
                        manager.pc.offer(db, job)
                db.executemany(
                    "INSERT INTO media_conversions VALUES(?,?,?,?)",
                    [(j["id"], j["created"], j["status"], json.dumps(j)) for j in jobs],
                )
        except BaseException:
            for work in created:
                try:
                    work.rmdir()
                except OSError:
                    pass
            raise
        for job in jobs:
            if job.get("pc"):
                continue
            # The normal queue tick will repair missing dispatch files after a restart.
            try:
                atomic(manager.queue / (job["id"] + ".request.json"), job)
            except OSError:
                break
        return dict(queued=len(jobs), jobs=[j["id"] for j in jobs])

    async def enqueue(self, body, who):
        m = self.manager
        state = m.readiness()
        if not body.pc and not state["ready"]:
            raise HTTPException(409, state["reason"])
        if not body.pc and "conversion-audio-v2" not in state.get("capabilities", []):
            raise HTTPException(
                409,
                "Update the conversion worker before using conversion options. Existing jobs are preserved.",
            )
        async with m.lock, m.cleanup.lock:
            try:
                jobs = await asyncio.to_thread(self.plan, body, who)
                if body.pc:
                    for job in jobs:
                        job["pc"] = body.pc
                # Record active torrents that cover the file to protect their move/remove operations.
                try:
                    sources = await m.read("info", {})
                except HTTPException:
                    sources = []
                for job in jobs:
                    client = next(
                        row["path"]
                        for row in m.storage.locations
                        if row["id"] == body.location
                    )
                    path = Path(client) / job["libraryPath"]
                    hashes = set()
                    for row in sources:
                        content = row.get("content_path")
                        if (
                            not content
                            or not Path(content).is_absolute()
                            or not path.is_relative_to(Path(content))
                        ):
                            continue
                        if row.get("progress") != 1 or row.get("state") not in STABLE:
                            raise HTTPException(
                                409,
                                "Wait for the torrent to finish before converting this file",
                            )
                        if row.get("hash"):
                            hashes.add(row["hash"])
                    job["sourceHashes"] = sorted(hashes)
                    job["hash"] = next(iter(job["sourceHashes"]), "")
                return await asyncio.to_thread(self.commit, jobs)
            except (OSError, ValueError):
                raise HTTPException(
                    409, "A source file or folder changed. Scan the library again."
                ) from None


def install_routes(app, authorized, library):
    user = Depends(authorized)
    prefix = "/api/conversions/library"

    @app.get(prefix)
    async def listing(
        location: str = Query(pattern=LOCATION),
        view: Literal["remaining", "skipped", "queued", "complete"] = "remaining",
        page: int = Query(default=1, ge=1, le=5000),
        query: str = Query(default="", max_length=120),
        order: Literal["name", "size", "rate", "year"] = "name",
        session=user,
    ):
        return await asyncio.to_thread(
            library.listing, location, owner(session), view, page, query, order
        )

    @app.post(prefix + "/scan")
    async def scan(body: Scan, session=user):
        return await library.start(body)

    @app.post(prefix + "/skip")
    async def skip(body: Skip, session=user):
        async with library.manager.lock:
            return await asyncio.to_thread(library.skip, body, owner(session))

    @app.post(prefix + "/restore")
    async def restore(body: Restore, session=user):
        async with library.manager.lock:
            return await asyncio.to_thread(library.restore, body, owner(session))

    @app.post(prefix + "/queue")
    async def queue(body: Add, session=user):
        if body.pc:
            from mediaseed.conversion_pc import admin

            admin(session)
        return await library.enqueue(body, owner(session))
