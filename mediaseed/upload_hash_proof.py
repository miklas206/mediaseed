"""Reuse a completed local hash only while the exact payload files are unchanged."""
import ctypes
import errno
import hashlib
import os
import sys
from pathlib import Path


def refresh_attributes(path):
    """Invalidate Linux's attribute cache before taking a hash-proof snapshot.

    MergerFS can retain a pre-rename ctime after our exclusive link/unlink
    rename. AT_STATX_FORCE_SYNC refreshes the kernel attributes without changing
    the file or waiting for a filesystem-specific cache timeout.
    """
    if sys.platform != 'linux':
        return
    statx = getattr(ctypes.CDLL(None, use_errno=True), 'statx', None)
    if statx is None:
        return
    statx.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                     ctypes.c_uint, ctypes.c_void_p)
    statx.restype = ctypes.c_int
    buffer = ctypes.create_string_buffer(256)  # Linux struct statx ABI
    if statx(-100, os.fsencode(path), 0x2000, 0x7ff, buffer) != 0:
        error = ctypes.get_errno()
        if error not in {errno.ENOSYS, errno.EOPNOTSUPP, errno.EINVAL}:
            raise OSError(error, os.strerror(error))
        # Older platforms retain the conservative stat comparison below.


def identity(path):
    path = Path(path)
    refresh_attributes(path)
    stat = path.stat()
    if not path.is_file() or path.resolve(strict=True) != path:
        raise ValueError('Torrentfilen er flyttet eller er en genvej')
    return {key: value for key, value in zip(
        ('size', 'mtime', 'ctime', 'inode', 'device'),
        (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino, stat.st_dev))}


def verified_torrent(make, files, name, announce, **kwargs):
    before = [identity(path) for path, _ in files]
    content = make(files, name, announce, **kwargs)
    if before != [identity(path) for path, _ in files]:
        raise ValueError('En fil blev ændret under hashing. Klargør pakken igen.')
    single = kwargs.get('single_file', False)
    proof = {'version': 1, 'torrentSha256': hashlib.sha256(content).hexdigest(),
             'files': [{'name': relative if single else name + '/' + relative, **value}
                       for (_, relative), value in zip(files, before)]}
    return content, proof


def matches(proof, content, names, fingerprints):
    if not isinstance(proof, dict) or proof.get('version') != 1:
        return False
    if proof.get('torrentSha256') != hashlib.sha256(content).hexdigest():
        return False
    expected = [{'name': name, **{key: value[key] for key in ('size', 'mtime', 'ctime', 'inode', 'device')}}
                for (name, _), value in zip(names, fingerprints)]
    return len(names) == len(fingerprints) and proof.get('files') == expected
