"""Install a host-only scheduling service. Never change worker or Plex containers."""
from pathlib import Path
import hashlib
import os
import signal
import subprocess
import tempfile

NAME = 'mediaseed-plex-priority'
BASE = Path('/opt/mediahub/maintenance') / NAME
UNITS = Path('/etc/systemd/system')
UNIT = NAME+'.service'
SOURCE = Path(__file__).with_name('plex_priority.py')


def unit():
    return f'''# Managed by MediaSeed Plex priority
[Unit]
Description=Prioritize local Plex playback over MediaSeed conversion
After=docker.service
Wants=docker.service
StartLimitIntervalSec=0
[Service]
Type=simple
ExecStart=/usr/bin/python3 -IB {BASE}/plex_priority.py
ExecStopPost=/usr/bin/python3 -IB {BASE}/plex_priority.py --recover
RuntimeDirectory={NAME}
RuntimeDirectoryMode=0700
RuntimeDirectoryPreserve=restart
UMask=0077
Restart=always
RestartSec=5
TimeoutStopSec=15
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
RestrictAddressFamilies=AF_UNIX
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
[Install]
WantedBy=multi-user.target
'''.encode()


def put(dest, data):
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as out:
        out.write(data)
    Path(out.name).replace(dest)


def install(base=BASE, units=UNITS, run=subprocess.run, source=SOURCE):
    if base.resolve()!=base or units.resolve()!=units:
        raise ValueError('Refusing to follow an installation symlink')
    base.mkdir(exist_ok=True,parents=True,mode=0o700)
    if base.stat().st_uid!=os.geteuid() or base.stat().st_mode & 0o022:
        raise ValueError('Expected a private host-owned installation directory')
    targets = {base/'plex_priority.py':source.read_bytes(), units/UNIT:unit()}
    compile(targets[base/'plex_priority.py'],str(source),'exec')
    old = {}
    for path in targets:
        if path.is_symlink():
            raise ValueError('Refusing to replace symbolic links')
        old[path] = path.read_bytes() if path.exists() else None
        if old[path] is not None and not old[path].startswith(targets[path].splitlines()[0]):
            raise ValueError('Unrecognized service or script, preserving existing files')
    def system(*args):
        run(['systemctl',*args],check=True)
    changed = old != targets
    try:
        if changed:
            for path,data in targets.items():
                previous=old[path]
                if previous is not None:
                    backup=base/(path.name+'.before-'+hashlib.sha256(previous).hexdigest()[:16])
                    if not backup.exists():
                        put(backup,previous)
                put(path,data)
            system('daemon-reload')
        system('enable',UNIT)
        system('restart' if changed else 'start',UNIT)
        system('is-active','--quiet',UNIT)
    except BaseException:
        if changed:
            if old[units/UNIT] is None:
                run(['systemctl','disable','--now',UNIT],check=False)
            for path,previous in old.items():
                if previous is None:
                    path.unlink(missing_ok=True)
                else:
                    put(path,previous)
            system('daemon-reload')
            if old[units/UNIT] is not None:
                system('restart',UNIT)
        raise
    return changed


def provision(app='mediahub-mediaseed-app-1'):
    if app!='mediahub-mediaseed-app-1':
        print('Plex priority requires the managed MediaSeed project on the Plex host.')
        return
    if not Path('/run/systemd/system').is_dir() or not Path('/usr/bin/docker').is_file():
        print('Plex priority needs a local systemd Docker host.')
        return
    if os.getuid()!=0 or not hasattr(signal,'pidfd_send_signal') or not hasattr(os,'pidfd_open'):
        raise RuntimeError('Plex priority requires root installation and Linux Python with pidfd support.')
    result=subprocess.run(['docker','inspect','--type','container','--format','{{index .Config.Labels "org.mediahub.package"}}',
                           'mediahub-plex-gpu-transcoder'],capture_output=True,text=True,timeout=10)
    if result.returncode or result.stdout.strip()!='org.mediahub.plex-gpu-transcoder':
        print('Plex priority needs the managed local Plex GPU adapter. No scheduling service installed.')
        return
    print('Plex priority installed' if install() else 'Plex priority already current')


if __name__=='__main__':
    provision()
