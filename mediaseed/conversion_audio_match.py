"""Measure timing from short excerpts. No automatic changes to a mux job."""

import cmath
import math
import statistics

RATE = 2000
WINDOWS = (0.18, 0.50, 0.82)
MAX_DELAY_MS = 5000
MAX_SPREAD_MS = 45


def fft(values, inverse=False):
    """In-place radix-2 transform. The caller pads both inputs to a power of two."""
    n = len(values)
    target = 0
    for i in range(1, n):
        bit = n // 2
        while target & bit:
            target ^= bit
            bit >>= 1
        target |= bit
        if i < target:
            values[i], values[target] = values[target], values[i]
    width = 2
    while width <= n:
        half = width // 2
        step = cmath.rect(1, (2 if inverse else -2) * math.pi / width)
        for start in range(0, n, width):
            factor = 1
            for i in range(start, start + half):
                a, b = values[i], factor * values[i + half]
                values[i], values[i + half] = a + b, a - b
                factor *= step
        width *= 2


def match(reference, search):
    """Compare signed 16-bit mono samples at all lags using normalized correlation."""
    n = len(reference)
    if n < RATE or len(search) < n:
        return None
    mean = sum(reference) / n
    centered = [v - mean for v in reference]
    energy = sum(x*x for x in centered)
    if energy < 16 * n:
        return None
    length = 1 << (len(search) + n - 2).bit_length()
    kernel = list(reversed(centered)) + [0] * (length - n)
    signal = list(search) + [0] * (length - len(search))
    fft(kernel)
    fft(signal)
    for i, value in enumerate(kernel):
        signal[i] *= value
    fft(signal, inverse=True)
    total = sum(search[:n])
    squares = sum(v*v for v in search[:n])
    scores = []
    for offset in range(len(search) - n + 1):
        if offset:
            old, new = search[offset - 1], search[offset + n - 1]
            total += new - old
            squares += new*new - old*old
        variance = squares - total*total / n
        numerator = abs(signal[offset + n - 1].real) / length
        scores.append(min(1.0, numerator / math.sqrt(energy * variance)) if variance >= 16*n else 0)
    peak = max(scores)
    position = scores.index(peak)
    # Reject periodic tones and multiple equally plausible cuts of a scene.
    second = max((value for i, value in enumerate(scores) if abs(i-position) > RATE//20), default=0)
    if peak < 0.32 or peak - second < 0.065:
        return None
    return position, round(peak, 3)


def measure(duration, reference, donor):
    observations = []
    if duration >= 12:
        samples = round(min(8, duration / 7) * RATE)
        margin = MAX_DELAY_MS * RATE // 1000
        for fraction in WINDOWS:
            anchor = round(duration * fraction * RATE)
            start = anchor - samples // 2
            left = max(0, start - margin)
            right = min(int(duration * RATE), start + samples + margin)
            a = reference(start, samples)
            b = donor(left, right - left)
            point = {'at': round(anchor/RATE, 3), 'delayMs': None, 'score': None}
            if len(a) == samples and len(b) >= samples:
                result = match(a, b)
                if result:
                    offset, score = result
                    # A later event in the donor needs a negative mkvmerge delay.
                    delay = round((start - left - offset) * 1000 / RATE)
                    if abs(delay) <= MAX_DELAY_MS:
                        point.update(delayMs=delay, score=score)
            observations.append(point)
    delays = [v['delayMs'] for v in observations if v['delayMs'] is not None]
    suggestion = None
    if len(delays) < 2:
        reason = 'too-short' if not observations else 'uncertain'
    elif max(delays) - min(delays) > MAX_SPREAD_MS:
        reason = 'different-cuts'
    else:
        reason = 'consistent'
        suggestion = round(statistics.median(delays))
    return {'points': observations, 'delayMs': suggestion, 'reason': reason, 'syncVerified': False}
