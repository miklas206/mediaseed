"""Resolve an opaque library item and its subtitle tracks, never client paths."""

import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import tempfile
from pathlib import Path

from fastapi import HTTPException

from mediaseed import subtitle_pgs
from mediaseed.conversion import STABLE, fingerprint
from mediaseed.conversion_library import ALLOWED_FORMATS, ledger, readable, token
from mediaseed.moves import file_path
from mediaseed.subtitle_text import MAX_TEXT, SubtitleError, parse

CHANGED = (
    "The video or subtitle track changed. Scan the library and choose the track again."
)
BLOCKED = "Wait for the download, move or conversion to finish."
ACCESS = "Cannot save in this library. Check write access or download the SRT."
EXISTS = "This subtitle already exists. Download the SRT or choose another output name."
READ = "Cannot read this subtitle track. Select another track."
FORMATS = {"subrip": "srt", "mov_text": "srt", "hdmv_pgs_subtitle": "pgs"}
PROBE = ["-protocol_whitelist", "file", "-format_whitelist", ALLOWED_FORMATS]


def language(value):
    code = re.split("[-_]", str(value).lower())[0]
    return {"eng": "en", "dan": "da"}.get(
        code, code if re.fullmatch("[a-z]{2,3}", code) else "und"
    )


def resolve(manager, location, item):
    root, scope = manager.library.root(location)
    with manager.database() as db:
        data = manager.library.snapshot(db, location, scope)
        row = next((x for x in data["rows"] if x["id"] == item), None)
        if not row:
            raise SubtitleError(CHANGED)
        if ledger(db).get(tuple(row["identity"])) not in (None, "complete"):
            raise SubtitleError(BLOCKED)
    path = file_path(root, row["name"])
    if (
        fingerprint(path) != row["identity"]
        or token(scope, row["name"], row["identity"]) != item
    ):
        raise SubtitleError(CHANGED)
    return path


async def check_download(manager, location, path):
    entry, root = manager.storage.directory(location)
    client = Path(entry["path"]) / path.relative_to(root)
    try:
        torrents = await manager.read("info", {})
    except HTTPException:
        # Local library files are independent of client availability.
        return
    for torrent in torrents:
        content = torrent.get("content_path")
        if not content or not Path(content).is_absolute():
            continue
        if client.is_relative_to(Path(content)) and (
            torrent.get("progress") != 1 or torrent.get("state") not in STABLE
        ):
            raise SubtitleError(BLOCKED)


def tracks(path):
    identity = fingerprint(path)
    choices = []

    def add(source, kind, index, lang, title, forced):
        if len(choices) >= 96:
            raise SubtitleError("Too many subtitle tracks. Use a smaller set.")
        source_id = fingerprint(source)
        name = source.name if index is None else None
        choices.append(
            {
                "id": token(identity, name, source_id, kind, index, lang, forced),
                "file": name,
                "format": kind,
                "index": index,
                "language": lang,
                "title": title,
                "forced": forced,
                "identity": source_id,
            }
        )

    try:
        info = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                *PROBE,
                "-select_streams",
                "s",
                "-show_entries",
                "stream=index,codec_name:stream_tags=language,title:stream_disposition=forced",
                "-of",
                "json",
                str(path),
            ],
            check=True,
            capture_output=True,
            timeout=45,
        )
        for stream in json.loads(info.stdout).get("streams", []):
            fmt = FORMATS.get(stream.get("codec_name"))
            if not fmt:
                continue
            tags = stream.get("tags", {})
            title = " ".join(str(tags.get("title", "")).split())[:100]
            add(
                path,
                fmt,
                int(stream["index"]),
                language(tags.get("language")),
                title,
                bool(stream.get("disposition", {}).get("forced")),
            )
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        # A readable external SRT can still be translated when a container has no usable metadata.
        pass
    for p in path.parent.iterdir():
        if (
            not p.name.startswith(path.stem + ".")
            or not readable(p.name)
            or p.is_symlink()
            or not p.is_file()
        ):
            continue
        ext = p.suffix.lower()
        if ext not in (".srt", ".sup"):
            continue
        parts = p.stem[len(path.stem) :].strip(".").lower().split(".")
        lang = next(
            (
                l
                for part in reversed(parts)
                if (l := language(part)) not in ("und", "sdh", "cc", "hi")
            ),
            "und",
        )
        add(p, "pgs" if ext == ".sup" else "srt", None, lang, p.name, "forced" in parts)
    if fingerprint(path) != identity:
        raise SubtitleError(CHANGED)
    return sorted(
        choices,
        key=lambda item: (
            item["language"] != "en",
            item["forced"],
            item["format"] != "srt",
            item["title"],
        ),
    )


def verify(path, track):
    source = file_path(path.parent, track["file"]) if track["file"] else path
    if fingerprint(source) != track["identity"]:
        raise SubtitleError(CHANGED)
    return source


def extract(path, track, lang, progress):
    source = verify(path, track)
    is_picture = track["format"] == "pgs"
    limit = subtitle_pgs.MAX_SIZE if is_picture else MAX_TEXT
    if track["file"]:
        if source.stat().st_size > limit:
            raise SubtitleError(READ)
        with open(
            source, "rb", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW)
        ) as handle:
            data = handle.read(limit + 1)
    else:
        fmt = "sup" if is_picture else "srt"
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / ("track." + fmt)
            try:
                subprocess.run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-nostdin",
                        *PROBE,
                        "-i",
                        str(path),
                        "-map",
                        "0:" + str(track["index"]),
                        "-c:s",
                        "copy" if is_picture else "srt",
                        "-f",
                        fmt,
                        "-fs",
                        str(limit + 1),
                        str(target),
                    ],
                    timeout=240,
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except (OSError, subprocess.SubprocessError) as err:
                raise SubtitleError(READ) from err
            if target.stat().st_size >= limit:
                raise SubtitleError(READ)
            data = target.read_bytes()
    verify(path, track)
    if len(data) > limit:
        raise SubtitleError(READ)
    return subtitle_pgs.read(data, lang, progress) if is_picture else parse(data)


def filename(video, dest, forced, alternate=False):
    return (
        video.stem
        + (".MediaSeed" if alternate else "")
        + "."
        + dest
        + (".forced" if forced else "")
        + ".srt"
    )


def occupied(folder, name):
    return any(p.name.casefold() == name.casefold() for p in folder.iterdir())


def publish(manager, job, name, content):
    # Link only a fully written file, within one verified directory. No replace on collision.
    def current():
        path = resolve(manager, job["location"], job["item"])
        verify(path, job["track"])
        return path

    path = current()
    if name not in [
        filename(path, job["dest"], job["track"]["forced"], alt)
        for alt in (False, True)
    ]:
        raise SubtitleError(CHANGED)
    if len(os.fsencode(name)) > 255:
        raise SubtitleError(ACCESS)
    if occupied(path.parent, name):
        raise SubtitleError(EXISTS)
    folder = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    tmp = ".mediaseed-" + secrets.token_hex(16) + ".part"
    try:
        fd = os.open(
            tmp,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o644,
            dir_fd=folder,
        )
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
                expected = os.fstat(stream.fileno())
            check = current()
            if check != path or not os.path.samestat(
                path.parent.stat(), os.fstat(folder)
            ):
                raise SubtitleError(CHANGED)
            actual = os.stat(tmp, dir_fd=folder, follow_symlinks=False)
            if (
                not stat.S_ISREG(actual.st_mode)
                or not os.path.samestat(expected, actual)
                or actual.st_nlink != 1
            ):
                raise SubtitleError(ACCESS)
            try:
                os.link(
                    tmp,
                    name,
                    src_dir_fd=folder,
                    dst_dir_fd=folder,
                    follow_symlinks=False,
                )
            except FileExistsError:
                raise SubtitleError(EXISTS) from None
        finally:
            os.unlink(tmp, dir_fd=folder)
    finally:
        os.close(folder)
    return hashlib.sha256(content).hexdigest()
