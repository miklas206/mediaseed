"""Separate video targets from audio and container rates. No path or free-form tags leave the server."""
import math
import re
from fractions import Fraction


RATES = (20, 30, 40)
SCHEMA = 4


def stream_rate(stream):
    tags = stream.get('tags', {})
    for raw in (stream.get('bit_rate'), tags.get('BPS'), tags.get('BPS-eng')):
        if raw and str(raw).isdecimal() and len(str(raw)) <= 12 and int(raw) > 0:
            return int(raw)
    return None


def audio_rate(stream):
    # Fallbacks are estimates only. Never infer Atmos from a file/track name.
    return stream_rate(stream) or {
        'truehd': 8_000_000, 'dts': 6_000_000, 'flac': 4_000_000,
        'pcm_s16le': 3_000_000, 'ac3': 640_000, 'eac3': 1_536_000,
    }.get(stream.get('codec_name'), 512_000)


def audio_label(stream):
    codec = stream.get('codec_name', '')
    name = {'truehd': 'Dolby TrueHD', 'ac3': 'AC-3', 'eac3': 'Dolby Digital Plus',
            'dts': 'DTS', 'aac': 'AAC', 'opus': 'Opus', 'flac': 'FLAC'}.get(codec, codec.upper()[:20])
    profile = str(stream.get('profile', ''))
    if codec in ('truehd', 'eac3') and re.search(r'\b(atmos|joc)\b', profile, re.I):
        name += ' Atmos'
    elif codec == 'dts' and profile in ('DTS-HD MA', 'DTS-HD MA + DTS:X', 'DTS-HD HRA'):
        name = profile
    layout = stream.get('channel_layout', '').split('(')[0]
    if not re.fullmatch(r'[1-9]\.[01]', layout):
        layout = {1:'1.0', 2:'2.0'}.get(stream.get('channels'), '')
    return ' '.join(filter(None, (name, layout)))


def describe(data):
    from mediaseed.conversion_audio import audio_plan
    stream = next((s for s in data['streams'] if s['codec_type'] == 'video'
                   and not s.get('disposition', {}).get('attached_pic')), None)
    if not stream:
        raise ValueError('Missing video')
    duration = float(data['format']['duration'])
    if not math.isfinite(duration) or not 0 < duration < 7 * 86400:
        raise ValueError('Invalid video duration')
    audio = [s for s in data['streams'] if s['codec_type'] == 'audio']
    order = audio_plan(data)
    main = next((track for i, track in order if i is not None), None)
    backup = next((track for i, track in order if i is None), None)
    extra = backup['bit_rate'] if backup else 0
    try:
        fps = float(Fraction(str(stream.get('avg_frame_rate'))))
    except (ValueError, ZeroDivisionError, OverflowError):
        fps = 0
    side = next((s for s in stream.get('side_data_list', [])
                 if s.get('side_data_type') == 'DOVI configuration record'), {})
    hdr = {'smpte2084': 'PQ', 'arib-std-b67': 'HLG'}.get(stream.get('color_transfer'))
    return {
        'duration': duration, 'width': stream.get('width'), 'height': stream.get('height'),
        'codec': stream.get('codec_name', 'unknown'), 'videoBps': stream_rate(stream),
        'fps': round(fps, 3) if 0 < fps <= 1000 else None,
        'depth': {'yuv420p10le': 10, 'yuv420p': 8}.get(stream.get('pix_fmt')),
        'hdr': hdr, 'dv': side.get('dv_profile'), 'dvCompatibility': side.get('dv_bl_signal_compatibility_id'),
        'audioCount': len(audio), 'audioBps': sum(audio_rate(s) for s in audio),
        'audioEstimated': any(not stream_rate(s) for s in audio), 'extraBps': extra,
        'audioFormats': list(dict.fromkeys(audio_label(s) for s in audio))[:16],
        'backupLabel': backup['tags']['title'] if backup else None,
        'mainAudio': audio_label(main) if main else None,
    }


def plan(data, size, target):
    """Existing size model plus the compatibility track. VBR is not a prediction of perception."""
    duration = data['duration']
    audio = data['audioBps'] + data.get('extraBps', 640_000 if data['audioBps'] else 0)
    expected = duration * (target * 1_000_000 + audio) / 8 * 1.02
    low = duration * (target * 800_000 + audio * .85) / 8
    high = duration * (target * 1_200_000 + audio * 1.15) / 8 * 1.03
    saving = max(0, int(size - expected))
    return {'originalBytes': size, 'estimatedBytes': int(expected), 'savingBytes': saving,
            'savingLowBytes': max(0, int(size-high)), 'savingHighBytes': max(0, int(size-low)),
            'currentMbps': round(size*8/duration/1e6, 1), 'targetMbps': target, 'duration': duration,
            'codec': data['codec'], 'height': data.get('height'), 'audioEstimated': data['audioEstimated'],
            'recommended': saving >= 1024**3 and saving/size >= .15}


def comparison(data, size):
    # Keep a stale/legacy cache usable while the worker refreshes it.
    rates = {str(b): plan(data, size, b)['estimatedBytes'] for b in RATES}
    return {**data, 'sizes': rates, 'totalBps': round(size*8/data['duration']), 'originalBytes': size}


def measured(data, size, source, source_size):
    """Use the track statistics rebuilt by mkvpropedit, never the requested rate."""
    result = describe(data)
    before = describe(source)
    return {'videoBps': result['videoBps'], 'totalBps': round(size*8/result['duration']),
            'sourceVideoBps': before['videoBps'], 'sourceTotalBps': round(source_size*8/before['duration']),
            'backupLabel': before['backupLabel'] if result['audioCount'] > before['audioCount'] else None,
            'backupAdded': result['audioCount'] > before['audioCount'],
            'audioCount': before['audioCount'], 'audioFormats': before['audioFormats'],
            'width': result['width'], 'height': result['height'], 'dv': result['dv'], 'hdr': result['hdr']}
