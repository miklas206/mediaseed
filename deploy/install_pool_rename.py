"""Persist source-branch renames on a mergerfs host without remounting storage.

Run as root on the pool host after installing/updating MediaSeed. Ordinary
filesystems need no host helper. Keep the existing disk policy and reserve.
For existing-path pools, provision only MediaSeed's known directories on a
writable branch. No migration, deletion or copying of database/media files.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import errno
import stat
import contextlib
import shutil
import subprocess
import time

MARKER = '# Managed by MediaSeed pool rename provisioning\n'
KEY = 'user.mergerfs.ignorepponrename'


def call(args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError('Pool rename provisioning failed: '+result.stderr[-400:])
    return result.stdout.strip()


def control(pool):
    pool = Path(pool)
    if not pool.is_absolute() or pool.resolve(strict=True) != pool or not os.path.ismount(pool):
        raise ValueError('Choose the actual mounted mergerfs pool without symbolic links')
    node = pool/'.mergerfs'
    current = os.getxattr(node, KEY)
    if current not in {b'true',b'false'}:
        raise ValueError('Pool does not expose the supported mergerfs rename policy')
    return node, current


# Paths are relative to the operator's approved media pool. Order matters:
# never create a missing parent implicitly. No user-controlled subdirectories.
UPLOAD = Path(".mediaseed-uploader")
CONVERTED = Path("media/Konverterede Film")
APP_DIRS = (
    UPLOAD, UPLOAD / "data", UPLOAD / "work",
    *(UPLOAD / "data" / key for key in
      ("upload-helper", "metadata", "incoming-subtitles", "in-place-journal")),
    CONVERTED, CONVERTED / ".incomplete",
)
ACL = ("system.posix_acl_access", "system.posix_acl_default")
DIR_FLAGS = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW


@contextlib.contextmanager
def directory(root, relative):
    """Do not follow links, descend into nested mounts or use a mutable absolute path."""
    fd = os.open(root, DIR_FLAGS)
    try:
        device = os.fstat(fd).st_dev
        for part in relative.parts:
            if part in ("", ".", "..") or "/" in part:
                raise ValueError("Invalid directory component")
            child = os.open(part, DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
            if os.fstat(fd).st_dev != device:
                raise ValueError("Unexpected nested mount in MediaSeed storage")
        yield fd
    finally:
        os.close(fd)


def permissions(fd):
    entry = os.fstat(fd)
    attrs = {key: os.getxattr(fd, key) for key in os.listxattr(fd) if key in ACL}
    return entry.st_uid, entry.st_gid, stat.S_IMODE(entry.st_mode), attrs


def provision_empty(root, relative, access):
    """Exclusively create the directory, preserving ownership and access ACLs."""
    uid, gid, mode, attrs = access
    with directory(root, relative.parent) as parent:
        os.mkdir(relative.name, mode=0o700, dir_fd=parent)
        dest = os.open(relative.name, DIR_FLAGS, dir_fd=parent)
        try:
            before = os.fstat(dest)
            if (before.st_dev != os.fstat(parent).st_dev or
                    before.st_uid != os.geteuid() or os.listdir(dest)):
                raise ValueError("New storage directory changed during provisioning")
            for name in ACL:
                if name in os.listxattr(dest) and name not in attrs:
                    os.removexattr(dest, name)
            os.fchown(dest, uid, gid)
            os.fchmod(dest, mode)
            for name, value in attrs.items():
                os.setxattr(dest, name, value)
            if permissions(dest) != access:
                raise ValueError("Unable to preserve MediaSeed directory access")
            os.fsync(dest)
        finally:
            os.close(dest)
        os.fsync(parent)


def directory_access(root, relative):
    try:
        with directory(root, relative) as fd:
            return permissions(fd)
    except FileNotFoundError:
        return None


def prepare_pool_directories(pool, roots, minimum, *, preview=False):
    """Provide one alternate for existing-path policies, keeping every file in place."""
    free = {root: shutil.disk_usage(root).free for root in roots}
    available = sorted((p for p in roots if free[p] > minimum), key=free.get, reverse=True)
    plan = []
    planned = set()
    for rel in APP_DIRS:
        # Mergerfs can list an ACL but return ENODATA on read. Get the ACL on
        # the source branch itself. Never synthesize Unix permissions.
        try:
            with directory(pool, rel) as fd:
                current = os.fstat(fd)
        except FileNotFoundError:
            continue
        present = {root: value for root in roots if
                   (value := directory_access(root, rel)) is not None}
        if not present:
            raise ValueError("MediaSeed directory has no approved writable source")
        first = next(iter(present.values()))
        if first[:3] != (current.st_uid, current.st_gid, stat.S_IMODE(current.st_mode)):
            raise ValueError("Pool and storage branch ownership or access differ")
        if any(value != first for value in present.values()):
            raise ValueError("Different access on existing MediaSeed branches")
        if any(root in present for root in available) and (
            len(present) > 1 or len(available) < 2
        ):
            continue
        # Prefer the roomiest eligible branch. An existing root can be in use
        # and must never be replaced, chmoded or copied recursively.
        target = next((p for p in available if p not in present and (
            rel.parent == Path(".") or (p, rel.parent) in planned or
            directory_access(p, rel.parent) is not None)), None)
        if target is None:
            if any(root in present for root in available):
                continue
            raise OSError(errno.ENOSPC, "No writable branch for the existing MediaSeed parent above the pool reserve")
        plan.append((target, rel, first))
        planned.add((target, rel))
    if not preview:
        for root, rel, access in plan:
            if shutil.disk_usage(root).free <= minimum:
                raise OSError(errno.ENOSPC, "Media pool reserve reached")
            provision_empty(root, rel, access)
    return [str(rel) for _, rel, _ in plan]


def ensure_pool_storage(pool, *, preview=False):
    node, _ = control(pool)
    def setting(key):
        return os.getxattr(node, "user.mergerfs." + key).decode()
    if not setting("func.create").startswith("ep"):
        return []
    roots = []
    for entry in setting("branches").split(":"):
        name, sep, mode = entry.rpartition("=")
        if not sep or mode != "RW":
            continue
        path = Path(name)
        if (not path.is_absolute() or path == Path("/") or path.resolve(strict=True) != path
                or path == pool or pool in path.parents or path in pool.parents
                or not path.is_dir() or os.stat(path).st_dev == os.stat(pool).st_dev):
            raise ValueError("Unsafe mergerfs branch")
        roots.append(path)
    minimum = int(setting("minfreespace"))
    if minimum < 0:
        raise ValueError("Invalid mergerfs free space setting")
    return prepare_pool_directories(pool, roots, minimum, preview=preview)


def apply_live(pool):
    node, previous = control(pool)
    if previous != b'true':os.setxattr(node,KEY,b'true')
    if os.getxattr(node,KEY) != b'true':raise RuntimeError('Pool rename policy was not applied')
    return {'enabled':True,'changed':previous!=b'true','remounted':False}


def service_text(pool, mount_unit, script):
    return MARKER+f'''[Unit]
Description=Keep MediaSeed completion renames on their original disk
DefaultDependencies=no
Conflicts=umount.target
Requires={mount_unit}
After={mount_unit}
PartOf={mount_unit}
Before=pve-container@107.service umount.target

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 {json.dumps(str(script))} --live --pool {json.dumps(str(pool))}
RemainAfterExit=yes

[Install]
WantedBy={mount_unit}
'''


def install(pool):
    if os.geteuid()!=0:raise PermissionError('Run the pool helper as root on the storage host')
    node, previous=control(pool)
    mount_unit=call(['systemd-escape','--path','--suffix=mount',str(pool)])
    suffix=hashlib.sha256(str(pool).encode()).hexdigest()[:12]
    name=f'mediaseed-pool-rename-{suffix}.service'
    script=Path('/usr/local/lib/mediaseed/pool_rename.py')
    unit=Path('/etc/systemd/system')/name
    desired={script:Path(__file__).read_bytes(),unit:service_text(pool,mount_unit,script).encode()}
    for target in desired:
        if target.is_symlink():raise ValueError('Managed pool helper must not be a symbolic link')
    if unit.exists() and not unit.read_text().startswith(MARKER):
        raise ValueError('An unmanaged service already uses the helper name')
    before={p:p.read_bytes() if p.exists() else None for p in desired}
    changed=any(before[p]!=data for p,data in desired.items())
    backup=None
    if changed or previous!=b'true':
        backup=Path('/var/backups/mediaseed')/('pool-rename-'+str(time.time_ns()))
        backup.mkdir(parents=True,mode=0o700)
        (backup/'before.json').write_text(json.dumps({'pool':str(pool),'previous':previous.decode(),'service':name,'filesExisted':{str(p):data is not None for p,data in before.items()}},indent=2))
        for p,data in before.items():
            if data is not None:(backup/p.name).write_bytes(data)
    try:
        for p,data in desired.items():
            if before[p]!=data:p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data);p.chmod(0o644)
        if changed:call(['systemctl','daemon-reload'])
        result=apply_live(pool)
        result["directoriesCreated"] = ensure_pool_storage(pool)
        call(['systemctl','enable','--now',name])
        assert call(['systemctl','is-enabled',name])=='enabled'
        assert os.getxattr(node,KEY)==b'true'
        return {**result,'provisioningChanged':changed,'service':name,'backup':str(backup) if backup else None}
    except BaseException:
        os.setxattr(node,KEY,previous)
        if before[unit] is None:subprocess.run(['systemctl','disable','--now',name],capture_output=True,timeout=30)
        for p,data in before.items():
            if data is None:p.unlink(missing_ok=True)
            else:p.write_bytes(data)
        call(['systemctl','daemon-reload'])
        raise


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--pool',required=True,type=Path);parser.add_argument('--live',action='store_true')
    parser.add_argument('--preview',action='store_true')
    args=parser.parse_args()
    if args.preview:
        result = {"directoriesNeeded": ensure_pool_storage(args.pool, preview=True)}
    elif args.live:
        result = apply_live(args.pool)
        result["directoriesCreated"] = ensure_pool_storage(args.pool)
    else:
        result = install(args.pool)
    print(json.dumps(result))
