"""Identity, content and privacy checks shared by manual and automatic recovery."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
import re
import time
from urllib.parse import urlsplit

from fastapi import HTTPException

from .cleanup import source_hashes
from .intelligence import metadata
from .search_files import file_manifest
from .tracker_sites import identity, matching_accounts

DOWNLOADING = {"stalledDL", "downloading", "forcedDL"}
SEEDING = {"uploading", "stalledUP", "forcedUP", "queuedUP"}
STOPPED = {"pausedDL", "stoppedDL", "stoppedUP", "pausedUP"}
MAX_PIECES = 131072
HASH = re.compile(r"[a-f0-9]{40}")
HELPER = ".mediaseed-helper-"


def blocked(message):
    raise HTTPException(409, message)


def eligible(row):
    return (
        isinstance(row, dict) and isinstance(row.get("hash"), str) and HASH.fullmatch(row["hash"])
        and row["hash"] == row.get("infohash_v1") and row.get("has_metadata") is True
        and type(row.get("added_on")) is int and row["added_on"] > 0
        and type(row.get("private")) is bool and type(row.get("total_size")) is int
        and row["total_size"] == row.get("size") and 0 < row["total_size"] <= 2**53
        and isinstance(row.get("save_path"), str) and row["save_path"].startswith("/")
        and HELPER not in row["save_path"] and isinstance(row.get("state"), str)
        and isinstance(row.get("name"), str)
        and type(row.get("progress")) in (float, int) and 0 <= row["progress"] <= 1
    )


def active(row):
    return bool(eligible(row) and row["state"] in DOWNLOADING and row["progress"] < 1)


def fingerprint(row):
    return row["hash"], row["added_on"], row["total_size"], row["save_path"], row["private"], row["name"]


def account_key(account):
    return hashlib.sha256(identity(account) + account.get("provider", "nordicbytes").encode()).hexdigest()


def query_name(name):
    # Avoid forwarding private endpoints or long opaque identifiers embedded
    # in a renamed download to an external search plugin.
    if re.search(r"(?i)(?:[a-z]+://|magnet:|passkey|[a-z0-9]{32,}|[?&][a-z]+[=])", str(name)):
        return ""
    name = re.sub(r"(?i)\.(?:mkv|avi|mp4|iso|zip|rar|ts|m4v|mp3|flac)$", "", str(name))
    name = " ".join(re.sub(r"[\W_]+", " ", name).split())
    title = re.split(r"(?i)\s(?:2160p?|1080[pi]?|720[pi]?|480p|UHD|BluRay|WEB\s?(?:DL|Rip)|HDTV|x26[45])\b", name)[0]
    return (title if len(title) >= 3 else name)[:160].strip()


@dataclass(frozen=True)
class Layout:
    size: int
    chunk: int
    digests: tuple

    def length(self, i):
        return min(self.chunk, self.size - i * self.chunk)

    def verify(self, states):
        if (not isinstance(states, list) or len(states) != len(self.digests)
                or any(type(v) is not int or v not in (0, 1, 2) for v in states)):
            blocked("The client could not verify the piece map.")
        return states

    def proof(self):
        # A compact binding for a short-lived review. Each SHA-1 value is the
        # v1 protocol's piece identity. The ordered table must match exactly.
        return hashlib.sha256(f"{self.size}:{self.chunk}:".encode() + b"".join(
            bytes.fromhex(h) for h in self.digests)).hexdigest()

    def overlap(self, target, donor):
        self.verify(target)
        self.verify(donor)
        return sum(self.length(i) for i, v in enumerate(target) if v in (0, 1) and donor[i] == 2)


def layout(size, chunk, pieces):
    if (type(size) is not int or not 1 <= size <= 2**53 or type(chunk) is not int
            or not 16384 <= chunk <= 16777216 or chunk & (chunk - 1)
            or not isinstance(pieces, list) or len(pieces) > MAX_PIECES
            or len(pieces) != (size + chunk - 1) // chunk
            or any(not isinstance(h, str) or not HASH.fullmatch(h) or not h.strip("0") for h in pieces)):
        blocked("This torrent needs a supported v1 piece map and all files selected.")
    return Layout(size, chunk, tuple(pieces))


def allowed_announces(tree, account):
    lists = tree.get(b"announce-list", [])
    if not isinstance(lists, list) or len(lists) > 20:
        raise ValueError()
    items = [tree[b"announce"]] if b"announce" in tree else []
    for tier in lists:
        if not isinstance(tier, list) or not 1 <= len(tier) <= 20:
            raise ValueError()
        items += tier
    if not items:
        raise ValueError()
    for item in items:
        if not isinstance(item, bytes) or len(item) > 2048:
            raise ValueError()
        value = item.decode()
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or parsed.username or parsed.password or parsed.fragment
                or parsed.port not in (None, 443) or "\\" in value or any(ord(c) < 33 for c in value)
                or not matching_accounts([account], value)):
            raise ValueError()


def helper_file(raw, key, expected, account=None):
    """Reject alternate wire identities, ambiguous paths and extra network links."""
    if not isinstance(raw, bytes) or not 1 <= len(raw) <= 4 * 1024**2:
        blocked("This source could not prove an identical file.")

    def inspect(tree, info, wire):
        if (hashlib.sha1(wire, usedforsecurity=False).hexdigest() != key
                or any(k in tree for k in (b"url-list", b"httpseeds", b"nodes", b"piece layers"))
                or any(k in info for k in (b"file tree", b"meta version", b"symlink path", b"url-list", b"httpseeds"))
                or (b"files" in info) == (b"length" in info)
                or info.get(b"private", 0) != int(bool(account))):
            raise ValueError()
        if account:
            allowed_announces(tree, account)
        elif set(tree) != {b"info"}:
            raise ValueError()
        files = info.get(b"files", [info])
        if not isinstance(files, list) or not 1 <= len(files) <= 512:
            raise ValueError()

        def name(value):
            if (not isinstance(value, bytes) or not 0 < len(value) <= 255 or b"/" in value or b"\\" in value
                    or value in {b".", b"..", b".incomplete"} or any(c < 32 for c in value)):
                raise ValueError()
            value.decode("utf8")

        name(info.get(b"name"))
        if info.get(b"name.utf-8", info[b"name"]) != info[b"name"]:
            raise ValueError()
        size = 0
        for item in files:
            if (not isinstance(item, dict) or type(item.get(b"length")) is not int
                    or item[b"length"] < 0 or item.get(b"attr", b"") not in (b"", b"x")
                    or b"symlink path" in item):
                raise ValueError()
            size += item[b"length"]
            if b"files" in info:
                path = item.get(b"path")
                if not isinstance(path, list) or not path or item.get(b"path.utf-8", path) != path:
                    raise ValueError()
                for part in path:
                    name(part)
        manifest = file_manifest(info)
        paths = {f["path"].casefold() for f in manifest["files"]}
        pieces = info.get(b"pieces")
        if (manifest["truncated"] or len(paths) != len(files) or not isinstance(pieces, bytes)
                or len(pieces) != len(expected.digests) * 20 or size != expected.size
                or info.get(b"piece length") != expected.chunk
                or pieces != b"".join(bytes.fromhex(h) for h in expected.digests)):
            raise ValueError()
        return manifest["files"]

    try:
        return source_hashes(content=raw, inspect_layout=inspect)
    except HTTPException:
        blocked("This source could not prove an identical file.")


def tracker_benefit(attributes, account, summary, now=None):
    now = time.time() if now is None else now
    row = metadata(attributes)
    if row["featured"] and account.get("provider", "nordicbytes") == "nordicbytes":
        row.update(freeleech=100, double_upload=True)
    free, until = row["freeleech"], None
    if (summary.get("id") == account["id"] and summary.get("status") == "ok"
            and type(summary.get("checkedAt")) in (int, float)
            and -5 <= now - summary["checkedAt"] <= 90 and free != 100):
        for event in summary.get("globalEvents") or ():
            try:
                end = datetime.fromisoformat(event["endsAt"])
                if event["type"] == "global_freeleech" and end.tzinfo and end.timestamp() > now:
                    free, until = 100, end.timestamp()
                    break
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
    return {"free": free, "until": until, "double": row["double_upload"] is True,
            "seeders": row["seeders"], "name": row["name"]}


def private_ok(benefit, only_free, automatic=False):
    return (type(benefit["seeders"]) is int and benefit["seeders"] > 0
            and (not only_free or benefit["free"] == 100)
            and (not only_free or benefit["until"] is None
                 or benefit["until"] > time.time() + (900 if automatic else 60)))
