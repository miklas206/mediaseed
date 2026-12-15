import shutil
import struct

import pytest

from mediaseed import subtitle_pgs as pgs
from mediaseed import subtitle_text as srt
from mediaseed.subtitle_runtime import available, install

SAMPLE = "1\r\n00:00:01,234 --> 00:00:04,567\r\nGood morning, Denmark!\r\n\r\n2\r\n00:01:07,890 --> 00:01:08,222\r\n- What are you doing here?\r\n- Hello.\r\n"


def test_text_round_trip():
    for encoded in [SAMPLE.encode(fmt) for fmt in ("utf-16", "utf-8-sig", "cp1252")]:
        cues = srt.parse(encoded)
        assert [x["start"] for x in cues] == [1234, 67890]
        assert [x["end"] for x in cues] == [4567, 68222]
        translated = [
            {**x, "text": v}
            for x, v in zip(
                cues,
                ["Godmorgen, Danmark!", "- Hvad laver du her?\n- Hej."],
                strict=True,
            )
        ]
        result = srt.render(translated).decode()
        assert "00:00:01,234 --> 00:00:04,567" in result
        assert srt.parse(result.encode())[1]["source"].endswith("Hej.")
        assert "Good morning" in cues[0]["source"]


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "junk",
        SAMPLE.replace("04,567", "01,001"),
        SAMPLE.replace("01:08", "01:98"),
        SAMPLE.replace("Hello.", "Hello -->"),
        SAMPLE.replace("Denmark", "\x00"),
        " \n \n ",
    ],
)
def test_bad_structure_refused(bad):
    with pytest.raises(srt.SubtitleError):
        srt.parse(bad.encode())


def packet(at, tag, body=b""):
    return struct.pack(">2sIIBH", b"PG", at * 90, 0, tag, len(body)) + body


def picture(raw, w, h):
    screen = struct.pack(">HHBHBBBB", 1280, 720, 0, 0, 128, 0, 0, 1) + struct.pack(
        ">HBBHH", 0, 0, 0, 170, 580
    )
    ends = struct.pack(">HHBHBBBB", 1280, 720, 0, 1, 0, 0, 0, 0)
    item = (
        b"\x00\x00\x00\xc0"
        + (len(raw) + 4).to_bytes(3, "big")
        + struct.pack(">HH", w, h)
        + raw
    )
    return (
        packet(1234, 22, screen)
        + packet(1234, 20, b"\x00\x00\x01\xeb\x80\x80\xff")
        + packet(1234, 21, item)
        + packet(1234, 128)
        + packet(4567, 22, ends)
        + packet(4567, 128)
    )


def synthetic():
    from PIL import Image, ImageDraw, ImageFont

    panel = Image.new("L", (510, 57), 0)
    ImageDraw.Draw(panel).text(
        (7, 3), "Where is the library?", font=ImageFont.load_default(size=41), fill=255
    )
    rows = bytearray()
    for y in range(panel.height):
        for x in range(panel.width):
            rows.extend(b"\x01" if panel.getpixel((x, y)) > 121 else b"\x00\x01")
        rows.extend(b"\0\0")
    return picture(rows, *panel.size)


def test_pgs_malformed_and_truncated(monkeypatch):
    pytest.importorskip("PIL")
    monkeypatch.setattr(pgs, "ocr", lambda image, lang: "Good morning")
    progress = []
    data = picture(b"\x00\x83\x01\x00\x00", 3, 1)
    result = pgs.read(data, "en", lambda i, n: progress.append(i / n))
    assert (
        result[0]["start"] == 1234
        and result[0]["end"] == 4567
        and result[0]["image"].startswith(b"\x89PNG")
    )
    assert progress[-1] == 1.0
    for bad in (
        b"xx",
        data[:-1],
        data[:-37],
        picture(b"\x01\x00\x00", 2, 1),
        picture(b"\x01\x00\x00", 65535, 65535),
        picture(b"\x00\x85\x01\x00\x00", 4, 1),
    ):
        with pytest.raises(srt.SubtitleError):
            pgs.read(bad, "en", lambda *_: None)


def test_model_rejects_bad_archive(tmp_path):
    import io

    with pytest.raises(ValueError, match="checksum"):
        install(io.BytesIO(b"wrong"), tmp_path / "destination")
    assert not (tmp_path / "destination").exists()


@pytest.mark.skipif(
    not available() or not shutil.which("tesseract"),
    reason="requires the local runtime and OCR tools",
)
def test_real_ocr_and_danish():
    pytest.importorskip("PIL")
    cues = pgs.read(synthetic(), "en", lambda *_: None)
    assert cues[0]["source"] == "Where is the library?"
    result = srt.translator().translate(
        [cues[0]["source"], "The train leaves in five minutes."]
    )
    assert result == ["Hvor er biblioteket?", "Toget kører om fem minutter."]


@pytest.mark.skipif(
    not all(shutil.which(x) for x in ["ffprobe", "ffmpeg", "tesseract"])
    or not available(),
    reason="requires the local image toolchain",
)
def test_embedded_and_external_subtitles_preserve_the_same_nonzero_times(tmp_path):
    import hashlib
    import subprocess

    from mediaseed import subtitle_media as media

    pytest.importorskip("PIL")
    path = tmp_path / "Film.mkv"
    sup = path.with_suffix(".en.sup")
    sup.write_bytes(synthetic())
    text = path.with_suffix(".en.srt")
    text.write_text("1\n00:00:01,234 --> 00:00:04,567\nWhere is the library?\n")
    # Keep the SUP's positive start when generating the fixture. The default
    # mux behavior would shift the first picture to 0 in the source itself.
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-copyts",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=320x240:r=25:d=7",
            "-i",
            str(text),
            "-i",
            str(sup),
            "-map",
            "0:v",
            "-map",
            "1:s",
            "-map",
            "2:s",
            "-metadata:s:s:0",
            "language=eng",
            "-metadata:s:s:1",
            "language=eng",
            "-c:v",
            "mpeg4",
            "-c:s",
            "copy",
            str(path),
        ],
        check=True,
        timeout=60,
    )
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    items = media.tracks(path)
    assert len(items) == 4
    for item in items:
        draft = media.extract(path, item, "en", lambda *_: None)
        assert (
            draft[0]["start"] == 1234
            and draft[0]["end"] == 4567
            and draft[0]["source"] == "Where is the library?"
        )
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
