"""Assemble PC video with server-side tracks and validate before publication."""

import hashlib
import json
import shutil
import subprocess
import threading
from pathlib import Path

from mediaseed.conversion import atomic, fingerprint
from mediaseed.conversion_audio import prepare_audio, verify_originals
from mediaseed.conversion_media import dovi, probe, restore_flags, validate, video
from mediaseed.conversion_naming import output_name
from mediaseed.conversion_options import options_dict
from mediaseed.moves import file_path


def compatible(path):
    before = probe(path)
    stream = video(before)
    # The portable FFmpeg encoding profile cannot preserve dynamic HDR/DV metadata.
    if (
        dovi(before)
        or before.get("_rpu_frames")
        or stream.get("color_transfer") in ("smpte2084", "arib-std-b67")
        or stream.get("pix_fmt") not in ("yuv420p", "yuv420p10le")
    ):
        raise ValueError("unsupported")
    return before


def prepare(job, incoming, size, checksum):
    root = Path(job["source"])
    entry = job["files"][0]
    source = file_path(root, entry["name"])
    if (
        job.get("kind") != "library"
        or len(job["files"]) != 1
        or fingerprint(source) != entry["identity"]
    ):
        raise ValueError()
    before = compatible(source)
    if (
        incoming.is_symlink()
        or incoming.stat().st_nlink != 1
        or incoming.stat().st_size != size
        or size >= entry["size"]
    ):
        raise ValueError()
    with incoming.open("rb") as stream:
        if stream.read(4) != b"\x1aE\xdf\xa3":
            raise ValueError()
        stream.seek(0)
        if hashlib.file_digest(stream, "sha256").hexdigest() != checksum:
            raise ValueError()

    # The PC can supply one Matroska video. Rebuild everything else from the original.
    probe_args = ["-protocol_whitelist", "file", "-f", "matroska"]
    info = json.loads(
        subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                *probe_args,
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(incoming),
            ],
            capture_output=True,
            check=True,
            timeout=90,
        ).stdout
    )
    track = video(info)
    if len(info["streams"]) != 1 or track.get("codec_name") != "hevc":
        raise ValueError()
    if any(
        track.get(k) != video(before).get(k) for k in ("width", "height", "pix_fmt")
    ):
        raise ValueError()
    if abs(float(info["format"]["duration"]) - float(before["format"]["duration"])) > 2:
        raise ValueError()
    if shutil.disk_usage(incoming.parent).free < entry["size"] + 1024**3:
        raise ValueError()
    timeout = max(180, min(86400, int(float(before["format"]["duration"]) * 4)))
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-threads",
            "2",
            *probe_args,
            "-i",
            str(incoming),
            "-map",
            "0:v:0",
            "-an",
            "-f",
            "null",
            "-",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=timeout,
    )
    result = incoming.parent / "result"
    result.mkdir(mode=0o700, exist_ok=True)
    if result.resolve(strict=True) != result:
        raise ValueError()
    target = file_path(result, output_name(entry))
    # A previous interruption can only leave this operation's disposable staging file.
    if target.exists():
        if target.stat().st_nlink != 1:
            raise ValueError()
        target.unlink()
    args = [
        "mkvmerge",
        "-q",
        "-o",
        str(target),
        "--no-audio",
        "--no-subtitles",
        "--no-attachments",
        "--no-chapters",
        "--no-global-tags",
        "--no-track-tags",
        str(incoming),
        "--no-video",
        str(source),
    ]
    res = subprocess.run(args, capture_output=True, timeout=timeout, check=False)
    if res.returncode not in (0, 1):
        raise ValueError()
    legacy = job.get("audioEac3") is True
    prepare_audio(before, target, legacy=legacy)
    restore_flags(before, target, legacy=legacy)
    after = probe(target)
    validate(before, after, compatibility=True, legacy=legacy)
    stats = verify_originals(source, target, before, after, incoming.parent, threading.Event(), incoming.parent / '.cancel', legacy=legacy)
    if (
        target.stat().st_size >= entry["size"]
        or fingerprint(source) != entry["identity"]
    ):
        raise ValueError()
    companions = {}
    for side in job["companions"]:
        original = file_path(root, side["name"])
        out = file_path(result, side["output"])
        if fingerprint(original) != side["identity"] or (
            out.exists() and out.stat().st_nlink != 1
        ):
            raise ValueError()
        if out.exists():
            out.unlink()
        with original.open("rb") as src, out.open("xb") as dest:
            shutil.copyfileobj(src, dest)
        if fingerprint(original) != side["identity"]:
            raise ValueError()
        companions[side["output"]] = fingerprint(out)
    atomic(
        result / ".mediaseed-converted.json",
        {
            "id": job["id"],
            "verified": True,
            "files": [output_name(entry)],
            "identities": {output_name(entry): fingerprint(target)},
            "companionIdentities": companions,
            "bitrate": job["bitrate"],
            "options": options_dict(),
            "audioEac3" if legacy else "audioAc3Backup": True,
            "audioVerified": True,
            "measured": [stats],
        },
    )
