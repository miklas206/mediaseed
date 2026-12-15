"""Review a preparation against the actual source and export roots without reserving media."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
from pathlib import Path

from fastapi import HTTPException


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def source_files(helper, child, video):
    _, root = helper.storage.directory(child.location, child.folder)
    try:
        paths = [video(root, name) for name in child.videos]
        paths.extend(helper.subtitle_file(root, sub.file) for sub in child.subtitles)
        snapshot = []
        for path in paths:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                info = os.fstat(descriptor)
                if not stat.S_ISREG(info.st_mode):
                    raise ValueError()
                snapshot.append(
                    (str(path), info.st_ino, info.st_size, info.st_mtime_ns)
                )
            finally:
                os.close(descriptor)
        return digest(snapshot), sum(item[2] for item in snapshot)
    except (ValueError, OSError):
        raise HTTPException(
            409, "En video eller undertekst kan ikke læses. Kontrollér kilden."
        ) from None


def writable(path):
    try:
        if (
            path.resolve(strict=True) != path
            or not path.is_dir()
            or not os.access(path, os.W_OK | os.X_OK)
        ):
            raise OSError()
        if os.statvfs(path).f_flag & os.ST_RDONLY:
            raise OSError()
        return shutil.disk_usage(path).free
    except OSError:
        raise HTTPException(
            409,
            "Der mangler skriveadgang til mappen. Kontrollér rettigheder og montering.",
        ) from None


def inspect_plan(helper, children, names, targets, video, converted=None):
    """Only public labels and paths relative to approved roots cross the HTTP boundary."""
    previews, sources, locations = [], [], []
    total = 0
    first = children[0]
    direct = first.media_mode in ("source", "in_place")
    source, _ = helper.storage.directory(first.location, first.folder)
    source_label = source.get("label") or first.location
    destination = helper.data
    target_label = ""
    if not direct:
        if first.destination_location:
            row, destination = helper.destinations.directory(
                first.destination_location, first.destination_folder
            )
            target_label = row.get("label") or first.destination_location
        else:
            destination = helper.storage.output()
    elif converted is not None:
        destination = converted.parent
    for index, child in enumerate(children):
        revision, size = source_files(helper, child, video)
        sources.append(revision)
        total += size
        original = child.videos[0]
        filename = names.get(id(child), {}).get(original, original)
        if filename == original and any(s.video == original for s in child.subtitles):
            filename = str(Path(original).with_suffix(".mkv"))
        if direct:
            relative = Path(child.folder) / Path(original).parent / Path(filename).name
            folder = relative.parent
        elif targets:
            path = targets[index]
            relative = Path(child.destination_folder) / path.relative_to(destination)
            if child.destination_layout not in {"flat", "series"}:
                relative = relative / (
                    Path(filename).name
                    if child.destination_layout in {"episode", "series_episodes"}
                    else filename
                )
            folder = relative.parent
            # A pre-existing series folder may be on a different mount from its parent.
            existing = path.parent
            while not existing.exists() and existing != destination:
                existing = existing.parent
            locations.append(existing)
        else:
            relative = Path(child.title) / filename
            folder = relative.parent
        previews.append(
            {
                "source": " / ".join(
                    filter(None, (source_label, child.folder, original))
                ),
                "destination": " / ".join(
                    filter(
                        None,
                        (
                            source_label if direct else target_label,
                            str(folder) if folder != Path(".") else "",
                        ),
                    )
                ),
                "workspace": not direct and not first.destination_location,
                "filename": relative.name,
                "count": len(child.videos),
                "mode": child.media_mode,
                "localTorrent": child.torrent_mode == "local",
                "screenshots": child.screenshot_count if child.screenshots else 0,
                "nfoInPayload": child.include_nfo,
            }
        )
    # Keep the existing minimum copy margin even for a batch of many separate episodes.
    required = 0 if direct else total + max(1024**3, total // 20)
    available = min(writable(path) for path in {destination, *locations})
    if available < required:
        raise HTTPException(
            409,
            "Der er ikke plads til hele uploadkopien med sikkerhedsmargin. Vælg et andet mål eller færre filer.",
        )
    attachments_free = writable(helper.data)
    if attachments_free < 1024**2:
        raise HTTPException(
            409, "Der er ikke plads til bilag. Frigør plads i appens datamappe."
        )
    plan = {"items": previews, "sourceBytes": total, "requiredBytes": required}
    key = digest(
        [
            plan,
            sources,
            [child.model_dump(mode="json", exclude={"announce"}) for child in children],
            str(destination),
            destination.stat().st_ino,
            [str(target) for target in targets],
        ]
    )
    return {
        **plan,
        "freeBytes": attachments_free if direct else available,
        "review": key,
    }, sources


def missing_attachments(data, identifier, job):
    folder = data / "upload-helper" / identifier
    expected = {
        "NFO": ["captain-quack.nfo"],
        "TXT": ["description.txt", "description.bbcode.txt"],
    }
    if job.get("hasTorrent"):
        expected["Torrent"] = ["upload.torrent"]
    if job.get("screenshotCount"):
        expected["PNG"] = [
            f"screenshot-001-{n + 1}.png" for n in range(min(5, job["screenshotCount"]))
        ]
    if job.get("originalNfoFiles"):
        expected["NFO (original)"] = [
            f"original-{n + 1:03}.nfo"
            for n in range(min(20, len(job["originalNfoFiles"])))
        ]

    def available(name):
        try:
            path = folder / name
            return (
                path.resolve(strict=True) == path
                and path.is_file()
                and path.stat().st_size > 0
            )
        except (OSError, RuntimeError):
            return False

    missing = [
        label for label, files in expected.items() if not all(map(available, files))
    ]
    if not all(v.get("report") for v in job.get("videos", [])):
        missing.append("MediaInfo")
    return missing


def recover_queue(db):
    for row in db.execute(
        "SELECT j.id,q.request FROM upload_jobs j JOIN upload_queue q ON j.id=q.id WHERE j.state='working'"
    ).fetchall():
        try:
            request = json.loads(row["request"])
            if request.get("operation") == "export":
                restored = request["result"]
                restored["destinationError"] = (
                    "Kopieringen blev afbrudt. Den oprindelige uploadpakke er bevaret. Vælg en ny destinationsmappe for at prøve igen."
                )
                db.execute(
                    "UPDATE upload_jobs SET state='done',result=? WHERE id=?",
                    (json.dumps(restored), row["id"]),
                )
                continue
            if not request.get("videos"):
                continue
            recovery = {
                "title": request.get("title", ""),
                "canResume": True,
                "message": "Klargøringen blev afbrudt. Gennemgå filerne og genoptag med de gemte valg.",
            }
            db.execute(
                "UPDATE upload_jobs SET state='interrupted',result=? WHERE id=?",
                (json.dumps(recovery), row["id"]),
            )
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
    db.execute(
        "UPDATE upload_jobs SET state='interrupted',result=? WHERE state='working'",
        (
            json.dumps(
                {
                    "message": "Den gamle kladde mangler filvalg. Vælg filerne igen. Dine medier er bevaret."
                }
            ),
        ),
    )
    db.execute(
        "DELETE FROM upload_queue WHERE id NOT IN (SELECT id FROM upload_jobs WHERE state IN ('queued','interrupted'))"
    )


def saved_request(helper, identifier, owner, model):
    row = helper.row(identifier, owner)
    if row["state"] != "interrupted":
        raise HTTPException(409, "Opgaven er allerede genoptaget eller afsluttet.")
    with helper.database() as db:
        item = db.execute(
            "SELECT request FROM upload_queue WHERE id=?", (identifier,)
        ).fetchone()
    if item is not None:
        try:
            saved = json.loads(item["request"])
            proof = saved.pop("_sourceRevision", None)
            if "torrent_mode" not in saved and saved.get("announce"):
                saved["torrent_mode"] = "local"
            prepared = model.model_validate(saved)
            # Queue entries have already been split into their own individual jobs.
            return prepared, proof
        except (ValueError, TypeError, AttributeError):
            pass
    raise HTTPException(
        409,
        "Den gamle kladde mangler filvalg. Vælg filerne igen. Dine medier er bevaret.",
    )
