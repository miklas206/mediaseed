"""Read-only excerpts of an existing proposal, with one bounded worker."""

import asyncio
import os
import stat
import subprocess
import sys
import tempfile
import time
from array import array
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from .conversion import fingerprint
from .conversion_audio_match import MAX_DELAY_MS, RATE, WINDOWS, measure
from .moves import file_path


class Selection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    proposal: str = Field(pattern=r'^[a-f0-9]{64}$')


class Preview(Selection):
    delay_ms: int = Field(strict=True, ge=-MAX_DELAY_MS, le=MAX_DELAY_MS)
    point: int = Field(default=1, strict=True, ge=0, le=2)
    format: Literal['mp4', 'webm'] = 'mp4'


def source_job(proposal):
    def item(source):
        return {key:source[key] for key in ('hash','source','added')} | {'files':[source]}

    return item(proposal['video']) | {'donor':item(proposal['donor'])}


@contextmanager
def original(entry):
    path = file_path(Path(entry['source']), entry['name'])
    if str(path) != entry['path'] or fingerprint(path) != entry['identity']:
        raise ValueError('Source changed')
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or [info.st_size, info.st_mtime_ns, info.st_dev, info.st_ino] != entry['identity']:
            raise ValueError('Source changed')
        yield fd
        if fingerprint(path) != entry['identity']:
            raise ValueError('Source changed')
    finally:
        os.close(fd)


def decoder():
    return ['ffmpeg', '-hide_banner', '-nostdin', '-loglevel', 'error', '-copyts', '-filter_threads', '1']


def input_args(fd, at, seconds):
    return ['-ss', f'{max(0, at-1):.6f}', '-t', f'{seconds+2:.6f}', '-threads', '2',
            '-protocol_whitelist', 'file,pipe', '-f', 'matroska', '-i', f'/proc/self/fd/{fd}']


def pcm(fd, stream, start, count, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    # Anchor to the container timeline, including encoder priming and track offsets.
    audio = (f'aresample={RATE},aresample=async=1:first_pts={start},atrim=end_sample={count},asetpts=N/SR/TB')
    args = decoder() + input_args(fd, start/RATE, count/RATE)
    args += ['-map', f'0:{stream}', '-af', audio, '-vn', '-sn', '-dn', '-ac', '1',
             '-ar', str(RATE), '-t', f'{count/RATE:.6f}', '-f', 's16le', 'pipe:1']
    raw = subprocess.run(args, timeout=min(remaining, 12), pass_fds=(fd,), stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, check=True).stdout
    values = array('h', raw)
    if sys.byteorder == 'big':
        values.byteswap()
    return values


def compare(proposal, picture, donor, duration):
    track = proposal['audio']
    current = max((source for source in proposal['video']['metadata']['audio']
                   if source['language'] == track['language']), key=lambda v: v['channels'])
    deadline = time.monotonic() + 40
    return measure(duration,
                   lambda start, size: pcm(picture, current['index'], start, size, deadline),
                   lambda start, size: pcm(donor, track['index'], start, size, deadline))


def clip(proposal, picture, donor, duration, request, directory):
    length = min(duration, 10.0)
    start = min(duration-length, max(0, duration*WINDOWS[request.point] - length/2))
    audio_start = start - request.delay_ms / 1000
    args = decoder() + input_args(picture, start, length) + input_args(donor, max(0, audio_start), length)
    video = (f'trim=start={start:.6f},setpts=PTS-STARTPTS,'
             'scale=640:360:force_original_aspect_ratio=decrease:force_divisible_by=2,'
             'fps=24,format=yuv420p')
    audio = (f'aresample=48000,aresample=async=1:first_pts={round(max(0, audio_start)*48000)},'
             f'asetpts=N/SR/TB,adelay={round(max(0,-audio_start)*1000)}:all=1,apad')
    args += ['-map', '0:V:0', '-map', f"1:{proposal['audio']['index']}", '-map_metadata', '-1',
             '-map_chapters', '-1', '-sn', '-dn', '-vf', video, '-af', audio, '-ac', '2',
             '-threads', '2', '-t', f'{length:.6f}', '-fs', '7M', '-b:a', '112k']
    if request.format == 'webm':
        args += ['-c:v', 'libvpx-vp9', '-deadline', 'realtime', '-cpu-used', '6', '-b:v', '950k', '-c:a', 'libopus']
    else:
        args += ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '25', '-maxrate', '1600k',
                 '-bufsize', '2M', '-movflags', '+faststart', '-c:a', 'aac']
    with tempfile.TemporaryDirectory(prefix='sample-', dir=directory) as folder:
        path = Path(folder) / ('clip.' + request.format)
        subprocess.run(args + [str(path)], timeout=30, pass_fds=(picture, donor),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        if not 0 < path.stat().st_size <= 8 * 1024**2:
            raise OSError('Incomplete sample')
        return Response(path.read_bytes(), media_type='video/' + request.format, headers={'Cache-Control':'no-store'})


def inspect_audio(proposal, request, directory):
    duration = min(proposal[k]['metadata']['duration'] for k in ('video', 'donor'))
    with original(proposal['video']) as picture, original(proposal['donor']) as donor:
        if isinstance(request, Preview):
            return clip(proposal, picture, donor, duration, request, directory)
        return compare(proposal, picture, donor, duration)


def install_preview(app, authorized, writer, mux):
    dependency = Depends(authorized)
    slot = asyncio.Lock()

    async def run(request, session):
        writer(session)
        ready = mux.readiness()
        if not ready['ready']:
            raise HTTPException(409, ready['reason'])
        if slot.locked():
            raise HTTPException(429, 'An audio check or preview is already running. Try again shortly.')
        async with slot:
            try:
                proposals = mux.candidates()[0]
                proposal = next((p for p in proposals if p['id'] == request.proposal), None)
                if not proposal:
                    raise ValueError('Stale proposal')
                job = source_job(proposal)
                await mux.validate_sources(job)
                task = asyncio.create_task(asyncio.to_thread(inspect_audio, proposal, request, mux.queue))
                try:
                    result = await asyncio.shield(task)
                except asyncio.CancelledError:
                    # Do not release the admission slot while the decoder is still running.
                    await asyncio.gather(task, return_exceptions=True)
                    raise
                await mux.validate_sources(job)
                return result
            except (subprocess.TimeoutExpired, TimeoutError):
                raise HTTPException(504, 'The audio check timed out. Try again.') from None
            except (subprocess.CalledProcessError, FileNotFoundError) as error:
                if isinstance(error, FileNotFoundError) and error.filename != 'ffmpeg':
                    raise HTTPException(409, 'The source files changed. Analyze again.') from None
                raise HTTPException(422, 'Could not decode the selected tracks. Check the files and media tools.') from None
            except (OSError, ValueError, KeyError):
                raise HTTPException(409, 'The source files changed. Analyze again.') from None

    @app.post('/api/conversions/mux/match')
    async def match(body: Selection, session=dependency):
        return await run(body, session)

    @app.post('/api/conversions/mux/preview')
    async def preview(body: Preview, session=dependency):
        return await run(body, session)
