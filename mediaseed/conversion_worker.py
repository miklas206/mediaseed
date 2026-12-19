"""No network, credentials or torrent RPC; read originals and write scoped staging."""
import fcntl
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from fractions import Fraction
from mediaseed.conversion_progress import FrameRate
from mediaseed.conversion_advice import analyze_inventory
from pathlib import Path

from mediaseed.conversion import atomic, fingerprint
from mediaseed.conversion_naming import output_name
from mediaseed.conversion_decoder import select_decoder
from mediaseed.conversion_options import protected_options
from mediaseed.conversion_media import command, probe, restore_flags, validate, video
from mediaseed.conversion_audio import AudioIntegrityError, prepare_audio, verify_originals
from mediaseed.conversion_mux_media import Interrupted

STOP = threading.Event()


def terminate(child):
    if child.poll() is None:
        try: os.killpg(child.pid, signal.SIGTERM)
        except ProcessLookupError: pass
        try: child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL);child.wait()


def contained(path, roots):
    path = Path(path)
    return path.is_absolute() and path.resolve() == path and any(path == r or path.is_relative_to(r) for r in roots)


def process(queue, job, roots):
    identifier = job['id']
    base_options=protected_options(job.get('options'))
    measurements=[]
    legacy = job.get("audioEac3") is True
    if not re.fullmatch('[a-f0-9]{32}', identifier): raise ValueError('Invalid identity')
    work, source = Path(job['work']), Path(job['source'])
    if (job['bitrate'] not in (20,30,40) or not contained(source, roots)
            or not contained(work, [r/'.incomplete' for r in roots])
            or work.name != 'mediaseed-conversion-'+identifier):
        raise ValueError('Invalid conversion scope')
    result = work/'result'
    cancellation = queue/(identifier+'.cancel')
    started=time.time();current_file='';metrics={};worker_label='Server · NVIDIA'
    def status(state, progress=0):
        atomic(queue/(identifier+'.status.json'), {'id':identifier, 'state':state, 'progress':progress,
            'updated':time.time(),'started':started,'currentFile':current_file,'worker':worker_label,**metrics})
    def cancelled(): return STOP.is_set() or cancellation.exists()
    if cancellation.exists():
        if work.exists(): shutil.rmtree(work)
        status('cancelled');return
    result.mkdir(exist_ok=True)
    for index, entry in enumerate(job['files']):
        from mediaseed.moves import file_path
        options={**base_options}
        current_file=entry['name'];metrics={}
        # These weights express workflow completion, not a prediction of time.
        stages = {'backup': (90, 2), 'merge': (92, 3), 'metadata': (95, 0),
                  'checkSource': (95, 2), 'checkCopy': (97, 2.9)}
        def report(stage, position=None, size=None, changed=None, rate=None):
            nonlocal metrics
            base, span = stages[stage]
            metrics = {'stage':stage, 'stageBytes':position, 'stageTotal':size,
                       'lastActivity':changed, 'stageRate':rate, 'fps':None, 'etaSeconds':None}
            percent = base + span * (position / size if size else 0)
            status('verifying', (100 * index + percent) / len(job['files']))
        original = file_path(source, entry['name'])
        if fingerprint(original) != entry['identity']: raise ValueError('Original changed')
        target = file_path(result, output_name(entry))
        target.parent.mkdir(parents=True, exist_ok=True)
        before = probe(original)
        def check_copy(path):
            report('metadata')
            after = probe(path)
            validate(before, after, options=options, compatibility=True, legacy=legacy)
            measurements.append(verify_originals(original, path, before, after, work, STOP, cancellation, report, legacy=legacy))
            if fingerprint(original) != entry['identity']: raise ValueError('Original changed')
        if target.exists():
            status('verifying', 100*index/len(job['files']))
            try: check_copy(target)
            except Interrupted: break
            continue
        if cancelled(): break
        partial = work/('partial-'+str(index)+'.mkv')
        partial.unlink(missing_ok=True)
        if shutil.disk_usage(work).free < entry['size']+1024**3:
            raise ValueError('Insufficient working space')
        reader=select_decoder(video(before))
        worker_label='Server · NVIDIA · '+('GPU-afkodning' if reader=='avhw' else 'CPU-afkodning')
        status('encoding', 100*index/len(job['files']))
        rate = FrameRate()
        last_count, changed = None, time.time()
        log_path = work/'encoder.log'
        # A previous film (or a failed attempt) may already have written frame counters.
        log_start = log_path.stat().st_size if log_path.exists() else 0
        with log_path.open('a') as log:
            child = subprocess.Popen(command(original,partial,job['bitrate'],before,reader=reader,options=options), stdout=log, stderr=log, start_new_session=True)
            try:
                expected = max(1, float(before['format']['duration'])*float(Fraction(video(before)['avg_frame_rate'])))
                while child.poll() is None:
                    if cancelled(): break
                    if shutil.disk_usage(work).free < 1024**3: raise ValueError('Insufficient working space')
                    if partial.exists() and partial.stat().st_size >= entry['size']:
                        raise ValueError('The converted result does not save space')
                    with (work/'encoder.log').open('rb') as stream:
                        stream.seek(max(log_start,os.fstat(stream.fileno()).st_size-8192))
                        tail=stream.read()
                        frames=re.findall(rb'\b(\d+)(?:/\d+)? frames:',tail)
                    if frames:
                        count=int(frames[-1])
                        fps = rate.sample(time.monotonic(), count)
                        if last_count != count:
                            last_count, changed = count, time.time()
                        metrics={'stage':'video','lastActivity':changed,'stagePercent':min(99.9,100*count/expected),'fps':round(fps,1) if fps else None,
                                 'etaSeconds':round(max(0,expected-count)/fps) if fps else None}
                        status('encoding',100*(index+.9*min(1,count/expected))/len(job['files']))
                    time.sleep(1)
            finally: terminate(child)
            if cancelled(): break
            if child.returncode != 0: raise ValueError('Encoding failed')
        metrics={}
        status('verifying', 100*(index+.9)/len(job['files']))
        prepare_audio(before,partial,options,cancelled,original,report,legacy=legacy)
        report('metadata')
        if cancelled():break
        restore_flags(before, partial, options=options, report=report, cancelled=cancelled, legacy=legacy)
        if cancelled(): break
        try: check_copy(partial)
        except Interrupted: break
        partial.rename(target)
    if cancelled():
        if cancellation.exists():
            shutil.rmtree(work);status('cancelled')
        return  # A shutdown preserves verified per-file output for recovery.
    metrics={}
    companions = {}
    for entry in job.get('companions', []):
        original = file_path(source, entry['name'])
        if fingerprint(original) != entry['identity']: raise ValueError('Companion changed')
        target = file_path(result, entry.get('output', entry['name']))
        target.parent.mkdir(parents=True, exist_ok=True)
        # Independent files: edits to library subtitles must not alter seeding bytes.
        shutil.copyfile(original, target)
        if fingerprint(original) != entry['identity']: raise ValueError('Companion changed')
        companions[entry.get('output', entry['name'])] = fingerprint(target)
    identities = {output_name(f): fingerprint(file_path(result, output_name(f))) for f in job['files']}
    if sum(v[0] for v in identities.values()) >= job['originalBytes']:
        raise ValueError('The converted result does not save space')
    atomic(result/'.mediaseed-converted.json', {'id':identifier, 'verified':True, 'files':list(identities), 'identities':identities, 'companionIdentities':companions, 'bitrate':job['bitrate'],'options':base_options,'audioEac3' if legacy else 'audioAc3Backup':True,
        'audioVerified':True, 'measured':measurements})
    status('ready',100)


def gpu_test(scratch=None):
    # Test on the writable queue filesystem; /tmp is a small hardened tmpfs.
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        original, target = Path(folder)/'source.mkv', Path(folder)/'result.mkv'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=s=256x144:r=24:d=0.5','-f','lavfi','-i','anullsrc=r=48000:cl=5.1:d=0.5','-c:v','ffv1','-c:a','flac',str(original)],check=True,capture_output=True,timeout=30)
        subprocess.run(command(original,target,20,probe(original)),check=True,capture_output=True,timeout=60)
        prepare_audio(probe(original),target,original=original)
        restore_flags(probe(original),target)
        validate(probe(original),probe(target),compatibility=True)
        # A compressed HEVC input is needed to exercise NVDEC, not just NVENC.
        decoded=Path(folder)/'nvdec.mkv'
        before=probe(target)
        subprocess.run(command(target,decoded,20,before),check=True,capture_output=True,timeout=60)
        prepare_audio(before,decoded,original=target)
        restore_flags(before,decoded)
        after=probe(decoded)
        validate(before,after,compatibility=True)
        verify_originals(target, decoded, before, after, Path(folder), STOP, Path(folder)/'cancel')


def main():
    queue = Path(os.environ['MEDIASEED_CONVERSION_QUEUE'])
    roots = [Path(p) for p in json.loads(os.environ['MEDIASEED_CONVERSION_ROOTS'])]
    queue.mkdir(exist_ok=True)
    for sig in (signal.SIGTERM,signal.SIGINT): signal.signal(sig, lambda *_: STOP.set())
    with (queue/'worker.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try: gpu_test(queue);ready=True
        except Exception:
            logging.exception('NVIDIA HEVC readiness test failed')
            ready=False
        def heartbeat():
            while not STOP.is_set():
                atomic(queue/'worker.json', {'at':time.time(),'ready':ready,'capabilities':['conversion-options-v1','conversion-audio-v2','ac3-backup-v1','audio-copy-sha256']})
                STOP.wait(5)
        threading.Thread(target=heartbeat,daemon=True).start()
        def analysis():
            while not STOP.is_set():
                try:analyze_inventory(queue,roots,STOP.is_set)
                except Exception:logging.exception('Metadata analysis failed')
                STOP.wait(3)
        threading.Thread(target=analysis,daemon=True).start()
        def ordered(path):
            try:return (float(json.loads(path.read_text()).get('created',0)),path.name)
            except (OSError,ValueError,TypeError):return (0,path.name)
        while not STOP.is_set():
            if ready:
                for path in sorted(queue.glob('*.request.json'),key=ordered):
                    identifier = path.name.removesuffix('.request.json')
                    if not re.fullmatch('[a-f0-9]{32}',identifier): continue
                    try:
                        previous = json.loads((queue/(identifier+'.status.json')).read_text()) if (queue/(identifier+'.status.json')).exists() else {}
                        if previous.get('state') in {'ready','error','cancelled'} and not (queue/(identifier+'.cancel')).exists(): continue
                        if previous.get('state') == 'cancelled': continue
                        job=json.loads(path.read_text())
                        if job.get('id') != identifier: raise ValueError('Wrong job identity')
                        with (queue/(identifier+'.lock')).open('a') as job_lock:
                            fcntl.flock(job_lock,fcntl.LOCK_EX)
                            process(queue,job,roots)
                    except Exception as error:
                        if ((queue/(identifier+'.cancel')).exists() and
                                isinstance(error, ValueError) and str(error)=='Invalid conversion scope'):
                            # Legacy jobs could stage under an unmounted nested
                            # folder. Acknowledge cancellation without touching
                            # an unverified path or endlessly retrying the error.
                            atomic(queue/(identifier+'.status.json'), {'id':identifier,'state':'cancelled','progress':0})
                            continue
                        logging.exception('Conversion %s failed; originals preserved',identifier)
                        detail=str(error)
                        code='audio_integrity' if isinstance(error,AudioIntegrityError) else 'no_saving' if 'does not save space' in detail else 'space' if 'space' in detail else 'validation' if 'Kontrol' in detail else 'selection' if 'Ingen lydspor' in detail else 'failed'
                        atomic(queue/(identifier+'.status.json'), {'id':identifier,'state':'error','progress':0,'errorCode':code})
                    if STOP.is_set(): break
            STOP.wait(2)


if __name__ == '__main__': main()
