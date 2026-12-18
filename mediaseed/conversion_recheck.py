"""Read-only verification of renamed video payloads against a locally recorded upload."""
import asyncio
import hashlib
import json
import os
import re
import stat
from pathlib import Path

from fastapi import HTTPException

from mediaseed.conversion import atomic
from mediaseed.moves import file_path
from mediaseed.upload_hash_proof import identity
from mediaseed.upload_seeding import torrent_payload


def _verify(files, length, pieces, progress):
    """Stream in torrent order. A piece can span the movie and its NFO."""
    offset = 0
    pending = bytearray()
    for path, expected in files:
        if identity(path) != expected:
            return False
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
            st = os.fstat(stream.fileno())
            if not stat.S_ISREG(st.st_mode) or (st.st_dev, st.st_ino) != (expected['device'], expected['inode']):
                return False
            while chunk := stream.read(length - len(pending)):
                pending.extend(chunk)
                if len(pending) == length:
                    if hashlib.sha1(pending).digest() != pieces[offset:offset+20]:
                        return False
                    offset += 20
                    pending.clear()
                    progress['percent'] = min(99, offset * 100 // len(pieces))
    if pending:
        if hashlib.sha1(pending).digest() != pieces[offset:offset+20]:
            return False
        offset += 20
    return offset == len(pieces) and all(identity(p) == before for p, before in files)


class UploadRecheck:
    def __init__(self, data, database, uploads):
        self.data = Path(data)
        self.database = database
        self.uploads = uploads
        self.lock = asyncio.Lock()
        self.pending = {}
        self.failed = {}

    def evidence(self, job, video, recorded):
        with self.database() as db:
            rows = db.execute("SELECT job,document FROM uploader_seeding").fetchall()
        for key, document in rows:
            seed = json.loads(document)
            videos = [f for f in seed.get('files', []) if f['path'] == str(video)]
            if len(videos) != 1 or not re.fullmatch('[a-f0-9]{24}', key):
                continue
            if [videos[0].get(k) for k in ('size','mtime','device','inode')] != recorded:
                continue
            with self.uploads() as db:
                row = db.execute("SELECT result FROM upload_jobs WHERE id=? AND state='done'", (key,)).fetchone()
            if not row:
                continue
            upload = json.loads(row[0])
            proof = upload.get('conversionProof') or {}
            if (upload.get('mediaMode') != 'in_place' or proof.get('id') != job['id']
                    or proof.get('originalFile') != job['files'][0]['name']):
                continue
            torrent = file_path(self.data, 'uploader-seeding/' + key + '.torrent')
            if not torrent.is_file() or torrent.stat().st_size > 4 * 1024**2:
                continue
            _, digest, names, (_, _, length, pieces) = torrent_payload(torrent.read_bytes())
            if digest != seed.get('hash') or not 1 <= len(names) <= 2:
                continue
            root = video.parent if len(names) == 1 else video.parent.parent
            paths = [file_path(root, name) for name, _ in names]
            if (video not in paths or set(paths) - {video, video.with_suffix('.nfo')}
                    or {str(p) for p in paths} != {f['path'] for f in seed['files']}):
                continue
            files = [(p, identity(p)) for p in paths]
            if any(info['size'] != size for (_, info), (_, size) in zip(files, names)):
                continue
            return digest, files, length, pieces
        raise HTTPException(409, 'The converted video could not be verified against its upload.')

    async def run(self, identifier, stamp, cache, files, length, pieces, progress):
        try:
            async with self.lock:
                if await asyncio.to_thread(_verify, files, length, pieces, progress):
                    cache.parent.mkdir(mode=0o700, exist_ok=True)
                    atomic(cache, {'stamp': stamp})
                    self.failed.pop(identifier, None)
                else:
                    self.failed[identifier] = stamp
        except (ValueError, OSError):
            self.failed[identifier] = stamp
        finally:
            self.pending.pop(identifier, None)

    def check(self, job, video, recorded, receipt):
        identifier = job['id']
        if not re.fullmatch('[a-f0-9]{32}', identifier):
            raise HTTPException(409, 'Invalid conversion identifier')
        digest, files, length, pieces = self.evidence(job, video, recorded)
        stamp = hashlib.sha256(json.dumps([identifier, digest, receipt, [(str(p), v) for p,v in files]],
                                          sort_keys=True).encode()).hexdigest()
        cache = self.data / 'conversion-checks' / (identifier + '.json')
        if cache.is_file() and json.loads(cache.read_text()).get('stamp') == stamp:
            return None
        if self.failed.get(identifier) == stamp:
            raise HTTPException(409, 'The converted video could not be verified against its upload.')
        if identifier not in self.pending:
            progress = {'status': 'checking', 'percent': 0}
            task = asyncio.create_task(self.run(identifier, stamp, cache, files, length, pieces, progress))
            self.pending[identifier] = (task, progress)
        return dict(self.pending[identifier][1])
