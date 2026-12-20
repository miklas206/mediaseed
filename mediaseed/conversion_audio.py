"""Order audio and add a compatibility track without re-encoding the video or any original track."""
import os
import re
import subprocess
import shutil
import time
from pathlib import Path
from mediaseed.conversion_progress import FileProgress
from mediaseed.conversion_options import language, selected_streams

# Old requests may have already finished some files. Keep their original contract.
ALL = 'audioAc3All'
SURROUND = 'audioAc3Backup'
DDP = 'audioEac3'


def audio_policy(job):
    return next((key for key in (ALL, SURROUND, DDP) if job.get(key) is True), SURROUND)


def backup_format(source):
    channels = source.get('channels') or 0
    if channels >= 6:
        return 6, '5.1(side)', 640_000
    if channels == 1:
        return 1, 'mono', 192_000
    if channels in (3, 4, 5):
        layout = source.get('channel_layout', '')
        if layout in ('2.1', '3.0', '3.0(back)', '3.1', '4.0', 'quad', 'quad(side)', '4.1', '5.0', '5.0(side)'):
            return channels, layout, 448_000
    return 2, 'stereo', 256_000


def layout_label(layout):
    name = layout.split('(')[0]
    return {'mono':'1.0', 'stereo':'2.0', 'quad':'4.0'}.get(name, name)


def main_tracks(data, options=None):
    """Choose one programme language before ranking formats within that language."""
    candidates = []
    for track in selected_streams(data, 'audio', options):
        flags = track.get('disposition', {})
        if any(flags.get(k) for k in ('comment', 'visual_impaired', 'descriptions', 'karaoke')):
            continue
        if re.search(r'commentary|audio description|descriptive audio|kommentar|synstolk|\bAD\b|narration',
                     track.get('tags', {}).get('title', ''), re.I):
            continue
        candidates.append(track)
    if not candidates:
        return []
    main = next((s for s in candidates if s.get('disposition', {}).get('default')), candidates[0])
    def lang(s):
        return language(s.get('tags', {}).get('language'))
    return [main] + [s for s in candidates if s is not main and lang(s) == lang(main)]


def surround(track):
    return track.get('channels', 0) >= 6 and track.get('channel_layout', '').split('(')[0] in ('', '5.1', '6.1', '7.1')


def atmos(track):
    return track.get('codec_name') in ('truehd', 'eac3') and bool(
        re.search(r'\b(atmos|joc)\b', track.get('profile') or '', re.I))


def source_track(data, options=None, policy=ALL):
    def rank(s):
        codec = s.get('codec_name', '')
        lossless = codec in ('truehd', 'flac', 'alac') or codec.startswith('pcm_') or (
            codec == 'dts' and 'DTS-HD MA' in s.get('profile', ''))
        if policy == ALL:
            return (surround(s), min(6, s.get('channels', 0)), lossless, codec == 'truehd',
                    atmos(s), s.get('channels', 0))
        return (surround(s), codec == 'truehd', lossless, atmos(s), s.get('channels', 0))
    return max(main_tracks(data, options), key=rank, default=None)


def backup_track(data, options=None, policy=ALL):
    source = source_track(data, options, policy)
    if source is None or (policy != ALL and not surround(source)):
        return None
    codec = 'eac3' if policy == DDP else 'ac3'
    channels, layout, rate = backup_format(source) if policy == ALL else (6, '5.1(side)', 640_000)
    if policy == DDP:
        rate = 768_000
    for track in main_tracks(data, options):
        if track.get('codec_name') != codec:
            continue
        suitable = track.get('channels', 0) >= channels if policy == ALL else surround(track)
        if suitable:
            return None
    name = 'E-AC-3' if policy == DDP else 'AC-3'
    title = f'{name} {layout_label(layout)} · {rate // 1000} kbit/s'
    return dict(codec_name=codec, channels=channels, channel_layout=layout, bit_rate=rate,
                tags=dict(language=source.get('tags', {}).get('language', 'und'), title=title))


def audio_plan(data, options=None, policy=ALL):
    """Output sequence of (original audio ordinal or None for backup, expected metadata)."""
    originals = selected_streams(data, 'audio', options)
    entries = list(enumerate(originals))
    extra = backup_track(data, options, policy)
    if extra:
        entries.append((None, extra))
    main = main_tracks(data, options)
    if policy == DDP or not main:
        return entries
    # Keep the programme language and avoid promoting commentary or a dub.
    # An Atmos stream carried only by DD+ is still the primary Atmos track.
    primary = source_track(data, options, policy)
    required_channels = backup_format(primary)[0]
    def suitable(track):
        return surround(track) if policy == SURROUND else track.get('channels', 0) >= required_channels

    immersive = [s for s in main if atmos(s)]
    if immersive:
        primary = max(immersive, key=lambda s: (s['codec_name'] == 'truehd', s.get('channels', 0)))
    elif primary.get('codec_name') == 'eac3':
        primary = next((s for s in main if s.get('codec_name') != 'eac3' and suitable(s)),
                       None if extra else primary)

    def priority(entry):
        index, track = entry
        if track is primary:
            return 0
        if index is None or (track.get('codec_name') == 'ac3' and suitable(track)
                             and any(track is s for s in main)):
            return 1
        return 3 if track.get('codec_name') == 'eac3' else 2

    entries.sort(key=priority)
    return [(index, dict(track, disposition={**track.get('disposition', {}), 'default': int(i == 0)}))
            for i, (index, track) in enumerate(entries)]


def mux_order(target, original, plan):
    from mediaseed.conversion_mux_media import identify
    picture = identify(target)['tracks']
    donor = identify(original)['tracks'] if original else picture
    audio = [t['id'] for t in donor if t['type'] == 'audio']
    if len(audio) != sum(index is not None for index, _ in plan):
        raise ValueError('Unexpected original audio track count')
    source_id = int(bool(original))
    order = [f"0:{t['id']}" for t in picture if t['type'] == 'video']
    order += [f'{source_id}:{audio[i]}' if i is not None else f'{source_id+1}:0' for i, _ in plan]
    order += [f"0:{t['id']}" for t in picture if t['type'] not in ('video', 'audio')]
    return ','.join(order)


def prepare_audio(data,target,options=None,cancelled=lambda:False,original=None,report=None,policy=ALL):
    """For MKV, take audio directly from the source. NVEncC can drop trailing packets."""
    selected=selected_streams(data,'audio',options)
    direct = original is not None and Path(original).suffix.lower() in ('.mkv','.webm') and bool(selected)
    plan = audio_plan(data, options, policy)
    backup = next((s for i, s in plan if i is None), None)
    if not direct and [i for i, _ in plan] == list(range(len(selected))):
        return
    source = source_track(data, options, policy)
    target=Path(target)
    audio=target.with_suffix('.backup.mka');merged=target.with_suffix('.audio.mkv')
    def run(args,stage,source_path,allowed=(0,)):
        if report: report(stage)
        meter = FileProgress(source_path, report, stage)
        from mediaseed.conversion_worker import terminate
        with target.with_suffix('.audio.log').open('a') as log:
            child=subprocess.Popen(args,stdout=log,stderr=log,start_new_session=True,env={**os.environ,'LC_ALL':'C.UTF-8'})
            try:
                while child.poll() is None:
                    if cancelled():return False
                    meter.sample(child)
                    if shutil.disk_usage(target.parent).free<1024**3:raise ValueError('Insufficient working space')
                    time.sleep(.2)
                if child.returncode not in allowed:raise ValueError('Lydsporene kunne ikke samles. Originalen er bevaret.')
                return True
            finally:terminate(child)
    try:
        inputs = [str(target)]
        if direct:
            inputs = ['--no-audio',str(target),'--no-video','--no-subtitles','--no-attachments',
                      '--no-chapters','--no-global-tags','--no-buttons',str(original)]
        if backup:
            args=['ffmpeg','-nostdin','-v','error','-xerror','-protocol_whitelist','file','-y','-i',str(original if direct else target),'-map',f'0:a:{selected.index(source)}',
                  '-map_metadata','-1','-map_chapters','-1','-c:a',backup['codec_name'],'-b:a',str(backup['bit_rate']),'-ar','48000',
                  '-ac',str(backup['channels']),'-channel_layout',backup['channel_layout']]
            args+=['-metadata:s:a:0','language='+source.get('tags',{}).get('language','und'),
                   '-metadata:s:a:0','title='+backup['tags']['title'],'-disposition:a:0','0',str(audio)]
            if not run(args,'backup',original if direct else target):return
            inputs += ['--default-track-flag','0:no','--forced-display-flag','0:no',str(audio)]
        if not run(['mkvmerge','-o',str(merged),'--track-order',mux_order(target,original if direct else None,plan),*inputs],'merge',target,allowed=(0,1)):return
        merged.replace(target)
    finally:
        audio.unlink(missing_ok=True);merged.unlink(missing_ok=True)


class AudioIntegrityError(ValueError):
    pass


def verify_originals(source, target, before, after, work, stop, cancellation, report=None, policy=ALL):
    """Hash the compressed payload of each original stream in order, never decoded PCM."""
    from mediaseed.conversion_mux_media import stream_hash
    from mediaseed.conversion_quality import measured

    def tracks(data):
        return [s for s in data['streams'] if s['codec_type'] == 'audio']

    original = tracks(before)
    order = [i for i, _ in audio_plan(before, policy=policy)]
    output = tracks(after)
    if len(output) != len(order):
        raise AudioIntegrityError('Unexpected audio track count')
    retained = [output[order.index(i)] for i in range(len(original))]
    if original:
        try:
            # Compare timing relative to video so container-wide timestamp shifts are harmless.
            from mediaseed.conversion_media import video
            def offset(stream, data):
                return float(stream.get('start_time', 0)) - float(video(data).get('start_time', 0))
            if None in order:
                backup = output[order.index(None)]
                main = source_track(before, policy=policy)
                if main is None or abs(offset(backup, after) - offset(main, before)) > .08:
                    raise ValueError('Backup audio offset changed')
                def duration(track):
                    value = track.get('tags', {}).get('DURATION', '').split(':')
                    if len(value) == 3:
                        return sum(float(n) * scale for n, scale in zip(value, (3600,60,1)))
                a, b = duration(retained[original.index(main)]), duration(backup)
                if a and b and abs(a-b) > .10:
                    raise ValueError('Backup audio duration changed')
            for left, right in zip(original, retained, strict=True):
                if abs(offset(left, before) - offset(right, after)) > .08:
                    raise ValueError('Original audio offset changed')
                if any(left.get(k) != right.get(k) for k in ('codec_name','channels','sample_rate','channel_layout')):
                    raise ValueError('Audio format changed')
            def hashes(path, streams):
                stage = 'checkSource' if path == source else 'checkCopy'
                if report: report(stage)
                meter = FileProgress(path, report, stage) if report else None
                return stream_hash(path, [s['index'] for s in streams], work, stop, cancellation, meter)
            if hashes(source, original) != hashes(target, retained):
                raise ValueError('Audio content changed')
        except (OSError, ValueError, KeyError) as error:
            raise AudioIntegrityError('Original audio could not be verified') from error
    if not any(s.get('codec_type') == 'video' and s.get('codec_name') == 'hevc' for s in after['streams']):
        raise ValueError('Kontrol af den færdige H.265-video fejlede.')
    return measured(after, target.stat().st_size, before, source.stat().st_size)
