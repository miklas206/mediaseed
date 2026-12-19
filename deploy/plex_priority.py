"""Local MediaSeed conversion scheduling for a managed Plex host. No media access."""
import argparse
import contextlib
import inspect
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

PLEX = 'mediahub-plex-gpu-transcoder'
WORKER = 'mediahub-mediaseed-conversion-worker-1'
RUNTIME = Path('/run/mediaseed-plex-priority')
TOOLS = {'nvencc', 'ffmpeg', 'mkvmerge', 'mkvpropedit'}

# Pass only the decision out of the Plex adapter. Never export session XML,
# identifiers, file paths or the token. Include video transcodes still starting.
def classify(playback, transcodes):
    for root in (playback, transcodes):
        if root.tag != 'MediaContainer' or root.get('size') != str(len(root)):
            return 'unknown'
    level = 'idle'
    for item in playback:
        player = item.find('Player')
        state = player.get('state') if player is not None else None
        if state in ('buffering', 'starting', 'seeking') or not state:
            return 'buffering'
        if state != 'stopped':
            level = 'playback'
        if item.tag == 'Video' and state not in ('stopped','paused'):
            session = item.find('TranscodeSession')
            decisions = [e.get('videoDecision') for e in item.iter() if e.get('videoDecision')]
            if session is not None and session.get('complete') == '1':
                continue
            if any(d.lower()=='transcode' for d in decisions) or (session is not None and not decisions):
                return 'transcode'
    for session in transcodes:
        if session.get('complete') == '1':
            continue
        if session.get('videoDecision') not in ('copy', 'directplay', 'none'):
            return 'transcode'
        level = 'playback'
    return level


def sample_inside_plex():
    import configuration as config
    import urllib.request
    def read(endpoint):
        request = urllib.request.Request(config.PMS + endpoint, headers={'X-Plex-Token':config.token()})
        with config.urlopen(request, timeout=1.5) as reply:
            if reply.status != 200:
                raise ValueError()
            return ET.fromstring(reply.read(2**20))
    try:
        return classify(read('/status/sessions'), read('/transcode/sessions'))
    except Exception:
        return 'unknown'


def docker(*args):
    return subprocess.check_output(['/usr/bin/docker', *args], timeout=5, text=True,
                                   stderr=subprocess.DEVNULL).strip()


def inspect_container(name, package):
    template = '{{json .Name}} {{json .State.Running}} {{.State.Pid}} {{index .Config.Labels "org.mediahub.package"}} {{.Id}}'
    parts = docker('inspect','--type','container','--format',template,name).split()
    if len(parts) != 5 or parts[:2] != [json.dumps('/'+name), 'true'] or parts[3] != package:
        raise ValueError('Unexpected or inactive container')
    if not re.fullmatch('[a-f0-9]{64}',parts[4]) or int(parts[2]) <= 1:
        raise ValueError('Invalid container identity')
    return int(parts[2]), parts[4]


def plex_sample():
    _, container = inspect_container(PLEX, 'org.mediahub.plex-gpu-transcoder')
    code = ('import xml.etree.ElementTree as ET\n' + inspect.getsource(classify) +
            inspect.getsource(sample_inside_plex) + '\nprint(sample_inside_plex())')
    value = docker('exec', container, 'python3', '-B', '-c', code)
    return value if value in {'idle','playback','buffering','transcode'} else 'unknown'


def children(parent):
    return [Path('/proc')/pid for pid in (parent/'task'/parent.name/'children').read_text().split()]


def tool_of(child, parent):
    if os.readlink(child/'ns/pid') != os.readlink(parent/'ns/pid'):
        return None
    if child not in children(parent):
        return None
    tool = Path(os.readlink(child/'exe')).name
    if tool not in TOOLS:
        return None
    args = (child/'cmdline').read_bytes().split(b'\0')
    if tool == 'ffmpeg' and b'streamhash' not in args and b'eac3' not in args:
        return None
    if tool == 'nvencc' and b'hevc' not in args:
        return None
    return tool


def find_worker():
    init, identity = inspect_container(WORKER, 'org.mediahub.mediaseed-converter')
    base = Path('/proc') / str(init)
    if os.readlink(base/'ns/pid') == os.readlink('/proc/self/ns/pid'):
        raise ValueError('Worker PID namespace not isolated')
    if identity not in (base/'cgroup').read_text():
        raise ValueError('Worker cgroup mismatch')
    for parent in children(base):
        if (parent/'cmdline').read_bytes().split(b'\0')[1:3] != [b'-m',b'mediaseed.conversion_worker']:
            continue
        if os.readlink(parent/'ns/pid') != os.readlink(base/'ns/pid'):
            continue
        return parent
    raise ValueError('Waiting for conversion worker')


def active_job(parent):
    for item in (parent/'fd').iterdir():
        try:
            if re.fullmatch('/conversion/[0-9a-f]{32}\\.lock', os.readlink(item)):
                return True
        except FileNotFoundError:
            continue
    return False


def start_id(child):
    return (child/'stat').read_text().rsplit(')',1)[1].split()[19]


def stopped(child):
    return (child/'stat').read_text().rsplit(')',1)[1].split()[0] in ('T','t')


def save(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data)+'\n')
    tmp.replace(path)


def recover(folder=RUNTIME):
    # ExecStopPost only resumes a process this service stopped, even after SIGKILL.
    marker = folder/'stopped.json'
    if not marker.exists():
        return
    record = json.loads(marker.read_text())
    child = Path('/proc')/str(record['pid'])
    try:
        with contextlib.ExitStack() as stack:
            fd = os.pidfd_open(int(child.name))
            stack.callback(os.close,fd)
            if (start_id(child)==record['start'] and os.readlink(child/'ns/pid')==record['ns']
                    and os.readlink(child/'exe')==record['exe'] and stopped(child)):
                signal.pidfd_send_signal(fd,signal.SIGCONT)
    except (FileNotFoundError, ProcessLookupError):
        pass
    marker.unlink(missing_ok=True)


@contextlib.contextmanager
def throttle(child, fd, folder=RUNTIME):
    if stopped(child):
        yield False
        return
    marker = folder/'stopped.json'
    save(marker,dict(pid=int(child.name),start=start_id(child),ns=os.readlink(child/'ns/pid'),
                     exe=os.readlink(child/'exe')))
    try:
        signal.pidfd_send_signal(fd,signal.SIGSTOP)
        yield True
    finally:
        with contextlib.suppress(ProcessLookupError):
            signal.pidfd_send_signal(fd,signal.SIGCONT)
        marker.unlink(missing_ok=True)


def fraction(tool, state):
    if state in ('idle','standby'):
        return 0
    if tool=='nvencc' and state in ('buffering','transcode'):
        return 1
    if tool=='mkvpropedit':
        return .25 if state in ('playback','buffering','transcode') else 0
    if state=='unknown':
        return .9 if tool=='nvencc' else .5
    return .75 if state in ('buffering','transcode') else .5


class Policy:
    def __init__(self):
        self.last = 'idle'
        self.until = 0

    def choose(self, state, now):
        if state in ('buffering','transcode'):
            self.until = now + 8
            self.last = state
        if now < self.until:
            return self.last
        return state


def deadline_limited(tool):
    # Don't delay the old, non-progress-aware MKV editor. Worker 0.1.81
    # updates the inactivity deadline on each forward read.
    if tool != 'mkvpropedit':
        return False
    try:
        version = docker('exec', WORKER, 'python', '-B', '-c',
                         'import mediaseed;print(mediaseed.__version__)')
        return tuple(map(int,version.split('.'))) < (0,1,81)
    except (ValueError,OSError,subprocess.SubprocessError):
        return True


def current(parent):
    if not active_job(parent):
        return None,None
    for child in children(parent):
        tool = tool_of(child,parent)
        if tool:
            return child,tool
    return None,None


ERROR = (OSError,ValueError,subprocess.SubprocessError,IndexError)


def keep_paused(parent, child, tool, policy):
    while active_job(parent) and tool_of(child,parent)==tool:
        try:
            state = plex_sample()
        except ERROR:
            state = 'unknown'
        level = policy.choose(state,time.monotonic())
        if fraction(tool,level) != 1:
            break
        save(RUNTIME/'status.json',dict(at=time.time(),plex=level,tool=tool,hold=1))
        time.sleep(2)


def run():
    policy = Policy()
    last = None
    recover()
    while True:
        try:
            parent = find_worker()
            child,tool = current(parent)
            if child is None:
                level = 'standby'
            else:
                try:
                    level = plex_sample()
                except ERROR:
                    level = 'unknown'
                level = policy.choose(level,time.monotonic())
            ratio = fraction(tool,level) if tool else 0
            if ratio and deadline_limited(tool):
                ratio = 0
            status = (level, tool, ratio)
            if status != last:
                print('Plex',level,'conversion',tool,'hold',ratio,flush=True)
                last = status
            save(RUNTIME/'status.json',dict(at=time.time(),plex=level,tool=tool,hold=ratio))
            if not ratio:
                time.sleep(4 if not tool else 2)
                continue
            with contextlib.ExitStack() as stack:
                fd = os.pidfd_open(int(child.name))
                stack.callback(os.close,fd)
                if tool_of(child,parent)!=tool or not active_job(parent):
                    continue
                with throttle(child,fd) as owned:
                    if owned:
                        time.sleep(2*ratio)
                        if ratio==1:
                            # Keep NVENC stopped between samples. No queued media
                            # is restarted, and Python can still handle shutdown.
                            keep_paused(parent, child, tool, policy)
            time.sleep(2*(1-ratio) if owned else 2)
        except ERROR as exc:
            recover()
            if last!='waiting':
                print('Waiting for managed worker:',type(exc).__name__,flush=True)
                last='waiting'
            time.sleep(5)


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--check',action='store_true')
    parser.add_argument('--recover',action='store_true')
    args=parser.parse_args()
    if args.recover:
        recover()
    elif args.check:
        parent=find_worker()
        child,tool=current(parent)
        if child:
            fd=os.pidfd_open(int(child.name))
            try:signal.pidfd_send_signal(fd,0)
            finally:os.close(fd)
        print(json.dumps(dict(tool=tool,plex=plex_sample())))
    else:
        signal.signal(signal.SIGTERM,lambda *_:sys.exit(0))
        run()
