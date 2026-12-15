"""Subtitle cues, immutable timing and a local CPU translator."""

import functools
import html
import re
import textwrap

from mediaseed.subtitle_runtime import available, model_path

MAX_CUES = 10000
MAX_TEXT = 4 * 1024**2
STAMP = r"[0-9]{2,3}:[0-5][0-9]:[0-5][0-9][,.][0-9]{3}"
TIMING = re.compile(
    rf"({STAMP})[ \t]+-->[ \t]+({STAMP})(?:[ \t]+(?:[XY][12]:[0-9]+[ \t]*)+)?"
)
BAD = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u2028\u2029]|-->|\\[Nn]|[\n][\t ]*\n")
BROKEN = "The subtitle has invalid text or time codes. Select another track."
UNSUPPORTED = (
    "The local Danish language model is missing. Update MediaSeed to install it."
)
FAILED = "The translation was incomplete. Choose a different source or try again."


class SubtitleError(ValueError):
    """Only these public, fixed messages are shown to the user."""


def millis(value):
    h, m, s, ms = map(int, re.split("[:,.]", value))
    return ms + 1000 * (s + 60 * (m + 60 * h))


def stamp(ms):
    minutes, rest = divmod(ms, 60000)
    return f"{minutes // 60:02}:{minutes % 60:02}:{rest // 1000:02},{rest % 1000:03}"


def checked(text):
    text = text.replace("\r\n", "\n").strip()
    if not text or len(text) > 2000 or BAD.search(text):
        raise SubtitleError(BROKEN)
    try:
        text.encode("utf-8")
    except UnicodeError:
        raise SubtitleError(BROKEN) from None
    return text


def parse(data):
    if not data or len(data) > MAX_TEXT:
        raise SubtitleError(BROKEN)
    try:
        text = data.decode(
            "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        )
    except UnicodeError:
        try:
            text = data.decode("cp1252")
        except UnicodeError:
            raise SubtitleError(BROKEN) from None
    output = []
    for block in re.split(
        r"\n(?:[ \t]*\n)+", text.replace("\r\n", "\n").replace("\r", "\n").strip()
    ):
        lines = block.split("\n")
        if lines[0].strip().isdigit():
            lines.pop(0)
        times = TIMING.fullmatch(lines[0].strip()) if len(lines) > 1 else None
        if not times or len(output) >= MAX_CUES:
            raise SubtitleError(BROKEN)
        start, end = map(millis, times.groups())
        if start >= end:
            raise SubtitleError(BROKEN)
        output.append(
            {"start": start, "end": end, "source": checked("\n".join(lines[1:]))}
        )
    return output


def render(cues):
    result = []
    if not 0 < len(cues) <= MAX_CUES:
        raise SubtitleError(BROKEN)
    for i, cue in enumerate(cues, 1):
        times = f"{stamp(cue['start'])} --> {stamp(cue['end'])}"
        result.append(f"{i}\n{times}\n{checked(cue.get('text', ''))}")
    data = ("\n\n".join(result) + "\n").encode()
    verify = parse(data)
    if len(verify) != len(cues) or any(
        (a["start"], a["end"], a["source"]) != (b["start"], b["end"], b["text"])
        for a, b in zip(verify, cues, strict=True)
    ):
        raise SubtitleError(BROKEN)
    return data


class Danish:
    def __init__(self):
        if not available():
            raise SubtitleError(UNSUPPORTED)
        try:
            from ctranslate2 import Translator
            from sacremoses import (
                MosesDetokenizer,
                MosesPunctNormalizer,
                MosesTokenizer,
            )
            from subword_nmt.apply_bpe import BPE
        except (ImportError, OSError):
            raise SubtitleError(UNSUPPORTED) from None
        root = model_path()
        self.normal = MosesPunctNormalizer(lang="en")
        self.tokenizer = MosesTokenizer(lang="en")
        self.destination = MosesDetokenizer(lang="da")
        with (root / "bpe.model").open(encoding="utf-8") as merges:
            self.bpe = BPE(merges)
        self.model = Translator(
            str(root / "model"),
            device="cpu",
            inter_threads=1,
            intra_threads=2,
            compute_type="int8",
        )

    def tokens(self, text):
        return self.bpe.segment_tokens(
            self.tokenizer.tokenize(self.normal.normalize(text))
        )

    def translate(self, values):
        # Keep each subtitle block independent. A dialogue can contain two speakers.
        lines = []
        for i, value in enumerate(values):
            raw = re.sub(
                r"</?(?:b|u|i|font)(?:\s+[^>]*)?>|[{]\\[^}]*[}]", "", value, flags=re.IGNORECASE
            )
            raw = html.unescape(raw).strip()
            parts = raw.splitlines() if re.search(r"\n\s*[-–—]\s*", raw) else [raw]
            for part in parts:
                content = " ".join(part.split())
                speaker = re.match(r"^[-–—]\s*", content)
                if speaker:
                    content = content[speaker.end() :]
                words = (
                    self.tokens(content) if any(c.isalpha() for c in content) else []
                )
                if len(words) > 384:
                    raise SubtitleError(FAILED)
                lines.append((i, "- " if speaker else "", content, words))
        tokenized = [words for *_, words in lines if words]
        model_output = (
            self.model.translate_batch(
                tokenized,
                beam_size=4,
                max_batch_size=16,
                max_input_length=384,
                max_decoding_length=510,
                disable_unk=True,
            )
            if tokenized
            else []
        )
        if len(model_output) != len(tokenized):
            raise SubtitleError(FAILED)
        predictions = iter(model_output)
        results = [[] for _ in values]
        for num, prefix, source, words in lines:
            if words:
                tokens = next(predictions).hypotheses[0]
                if not tokens or len(tokens) >= 509:
                    raise SubtitleError(FAILED)
                text = self.destination.detokenize(
                    " ".join(tokens).replace("@@ ", "").split(" ")
                ).strip()
                if not text:
                    raise SubtitleError(FAILED)
            else:
                text = source
            results[num].append(
                textwrap.fill(
                    prefix + text,
                    width=43,
                    break_long_words=False,
                    break_on_hyphens=False,
                )
            )
        return [checked("\n".join(group)) for group in results]


@functools.lru_cache(maxsize=1)
def translator():
    # The job processor serializes calls into the single two-thread model.
    return Danish()
