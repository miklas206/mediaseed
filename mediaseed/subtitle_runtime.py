"""Install the pinned local English–Danish model when building the app image.

No installation code runs on media requests. No film, cue or account leaves
the installation. OPUS-MT model credit is also included in the installed copy.
"""

import hashlib
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

URL = "https://argos-net.com/v1/translate-en_da-1_9.argosmodel"
DIGEST = "58c22c1b2f78cdfcb1777cccd88c7959c9eef57647a00440148574d6626d6393"
FILES = (
    "model/model.bin",
    "model/config.json",
    "model/shared_vocabulary.json",
    "bpe.model",
    "README.md",
)
DEFAULT = Path("/opt/mediaseed/translate-en_da-1_9")
SOURCE = "translate-en_da-1_9/"


def model_path():
    return Path(os.environ.get("MEDIASEED_SUBTITLE_MODEL", DEFAULT))


def install(source, destination):
    destination.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        path = Path(tmp) / "source.zip"
        digest = hashlib.sha256()
        with path.open("xb") as out:
            while block := source.read(256 * 1024):
                if out.tell() + len(block) > 80 * 1024**2:
                    raise ValueError("Unexpected translation package")
                out.write(block)
                digest.update(block)
        if digest.hexdigest() != DIGEST:
            raise ValueError("Translation model checksum failed")
        staging = Path(tmp) / "language"
        (staging / "model").mkdir(parents=True)
        with zipfile.ZipFile(path) as archive:
            for name in FILES:
                with (
                    archive.open(SOURCE + name) as src,
                    (staging / name).open("xb") as dest,
                ):
                    shutil.copyfileobj(src, dest)
        (staging / "sha256").write_text(DIGEST, encoding="ascii")
        os.rename(staging, destination)


def available():
    base = model_path()
    try:
        return (base / "sha256").read_text(encoding="ascii") == DIGEST and all(
            (base / name).is_file() for name in FILES
        )
    except OSError:
        return False


if __name__ == "__main__":
    if len(sys.argv) == 2:
        with Path(sys.argv[1]).open("rb") as source:
            install(source, model_path())
    else:
        request = urllib.request.Request(
            URL,
            headers={
                "User-Agent": "MediaSeed/1.0 (Subtitle model installer; +https://github.com/miklas206/mediaseed)"
            },
        )
        with urllib.request.urlopen(request, timeout=120) as source:
            if not source.geturl().startswith("https://"):
                raise ValueError("The model source must use HTTPS")
            install(source, model_path())
