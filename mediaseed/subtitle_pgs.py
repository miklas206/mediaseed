"""Read bounded Blu-ray SUP display sets. Every OCR result requires review."""

import io
import os
import struct
import subprocess
import time

from mediaseed.subtitle_text import MAX_CUES, SubtitleError, checked

INVALID = "The PGS track is incomplete or too large. Choose another subtitle track."
OCR_ERROR = (
    "Could not read the subtitle images. Check Tesseract or choose a text track."
)
MAX_SIZE = 96 * 1024**2
PIXELS = 16 * 1024**2


def pixels(source, width, height):
    # Runs alternate between a single opaque palette index, an escaped
    # transparent/colored run, and an end-of-line escape. Reject short rows.
    if min(width, height) <= 0 or width * height > PIXELS:
        raise SubtitleError(INVALID)
    image = bytearray(width * height)
    offset = row = col = 0
    while offset < len(source):
        color = source[offset]
        offset += 1
        length = 1
        if color == 0:
            control = source[offset]
            offset += 1
            if control == 0:
                if col != width or row >= height:
                    raise SubtitleError(INVALID)
                row += 1
                col = 0
                continue
            length = control & 63
            if control & 64:
                length = length * 256 + source[offset]
                offset += 1
            if control & 128:
                color = source[offset]
                offset += 1
        if length == 0 or row >= height or col + length > width:
            raise SubtitleError(INVALID)
        at = row * width + col
        image[at : at + length] = bytes((color,)) * length
        col += length
    if row != height or col:
        raise SubtitleError(INVALID)
    return bytes(image)


def ocr(image, language):
    from PIL import ImageOps

    # A border and larger glyphs help Tesseract with small captions.
    if image.height < 48 and image.width < 2048:
        image = image.resize((image.width * 2, image.height * 2))
    stream = io.BytesIO()
    ImageOps.expand(image, border=16, fill=255).save(stream, format="PNG")
    try:
        proc = subprocess.run(
            [
                "tesseract",
                "stdin",
                "stdout",
                "-l",
                {"en": "eng", "da": "dan"}[language],
                "--psm",
                "6",
            ],
            input=stream.getvalue(),
            capture_output=True,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},
            timeout=12,
            check=True,
        )
        text = proc.stdout.decode("utf8").strip()
    except (OSError, UnicodeError, subprocess.SubprocessError) as error:
        raise SubtitleError(OCR_ERROR) from error
    # Keep an uncertain or empty line for manual entry, never skip it silently.
    return checked(text) if text else ""


class Screen:
    def __init__(self):
        self.palettes = {}
        self.images = {}
        self.frames = []
        self.partial = {}
        self.staged = False

    def compose(self, payload):
        width, height, _, _, mode, _, self.palette, n = struct.unpack_from(
            ">HHBHBBBB", payload
        )
        if not (0 < width <= 8192 and 0 < height <= 4320 and n <= 64) or self.staged:
            raise SubtitleError(INVALID)
        if mode & 128:
            if self.partial:
                raise SubtitleError(INVALID)
            self.palettes.clear()
            self.images.clear()
        self.staged = True
        self.bounds = (width, height)
        self.frames = []
        cursor = 11
        for _ in range(n):
            key, _, flags, x, y = struct.unpack_from(">HBBHH", payload, cursor)
            cursor += 8
            crop = None
            if flags & 128:
                crop = struct.unpack_from(">HHHH", payload, cursor)
                cursor += 8
            self.frames.append((key, x, y, crop))
        if cursor != len(payload):
            raise SubtitleError(INVALID)

    def palette_update(self, data):
        if len(data) < 2 or (len(data) - 2) % 5:
            raise SubtitleError(INVALID)
        mapping = self.palettes.setdefault(data[0], [255] * 256)
        for pos in range(2, len(data), 5):
            idx, light, _, _, opacity = data[pos : pos + 5]
            mapping[idx] = 255 - (light * opacity // 255)

    def obj(self, data):
        key, version, flags = struct.unpack_from(">HBB", data)
        if flags & 128:
            total = int.from_bytes(data[4:7], "big") - 4
            w, h = struct.unpack_from(">HH", data, 7)
            if (
                key in self.partial
                or not 1 <= total <= PIXELS
                or len(self.partial) > 64
            ):
                raise SubtitleError(INVALID)
            self.partial[key] = (version, w, h, total, bytearray())
            segment = data[11:]
        else:
            segment = data[4:]
        original, w, h, total, body = self.partial[key]
        body.extend(segment)
        if original != version or len(body) > total:
            raise SubtitleError(INVALID)
        if flags & 64:
            if len(body) != total:
                raise SubtitleError(INVALID)
            del self.partial[key]
            if (
                len(self.images) > 256
                or sum(len(image[2]) for k, image in self.images.items() if k != key)
                + w * h
                > 2 * PIXELS
            ):
                raise SubtitleError(INVALID)
            self.images[key] = (w, h, pixels(body, w, h))

    def show(self):
        from PIL import Image, ImageOps

        if not self.staged or self.partial:
            raise SubtitleError(INVALID)
        self.staged = False
        if not self.frames:
            return None
        palette = self.palettes[self.palette]
        tiles = []
        for key, x, y, crop in self.frames:
            w, h, body = self.images[key]
            if crop:
                left, top, dx, dy = crop
                if not dx or not dy or left + dx > w or top + dy > h:
                    raise SubtitleError(INVALID)
                w, h = dx, dy
            if x + w > self.bounds[0] or y + h > self.bounds[1]:
                raise SubtitleError(INVALID)
            tiles.append((key, x, y, x + w, y + h, crop))
        x0 = min(t[1] for t in tiles)
        y0 = min(t[2] for t in tiles)
        width = max(t[3] for t in tiles) - x0
        height = max(t[4] for t in tiles) - y0
        if width * height > PIXELS:
            raise SubtitleError(INVALID)
        canvas = Image.new("L", (width, height), 255)
        for key, x, y, _, _, crop in tiles:
            w, h, body = self.images[key]
            image = Image.frombytes("L", (w, h), body).point(palette)
            if crop:
                left, top, dx, dy = crop
                image = image.crop((left, top, left + dx, top + dy))
            canvas.paste(image, (x - x0, y - y0))
        bbox = ImageOps.invert(canvas).getbbox()
        return canvas.crop(bbox) if bbox else None


def read(data, language, progress):
    if not 0 < len(data) <= MAX_SIZE:
        raise SubtitleError(INVALID)
    source = io.BytesIO(data)
    screen = Screen()
    last = wrap = byte_count = 0
    cues = []
    pending = None
    deadline = time.monotonic() + 3600
    try:
        while packet := source.read(13):
            signature, pts, _, kind, length = struct.unpack(">2sIIBH", packet)
            payload = source.read(length)
            if (
                signature != b"PG"
                or len(payload) != length
                or time.monotonic() > deadline
            ):
                raise SubtitleError(INVALID)
            if kind == 0x16:
                if last - pts > 2**31:
                    wrap += 2**32
                last = pts
                start = (pts + wrap + 45) // 90
                screen.compose(payload)
            elif kind == 0x14:
                screen.palette_update(payload)
            elif kind == 0x15:
                screen.obj(payload)
            elif kind == 0x80:
                picture = screen.show()
                if pending:
                    if start <= pending["start"] or len(cues) >= MAX_CUES:
                        raise SubtitleError(INVALID)
                    cues.append({**pending, "end": start})
                    pending = None
                progress(source.tell(), len(data))
                if picture:
                    text = ocr(picture, language)
                    picture.thumbnail((760, 160))
                    preview = io.BytesIO()
                    picture.convert("1", dither=0).save(preview, format="PNG")
                    byte_count += preview.tell()
                    if byte_count > 16 * 1024**2:
                        raise SubtitleError(INVALID)
                    pending = {
                        "start": start,
                        "source": text,
                        "image": preview.getvalue(),
                    }
        if pending or screen.staged or screen.partial or not cues:
            raise SubtitleError(INVALID)
    except (IndexError, KeyError, struct.error, OverflowError) as error:
        raise SubtitleError(INVALID) from error
    except ImportError as error:
        raise SubtitleError(OCR_ERROR) from error
    return cues
