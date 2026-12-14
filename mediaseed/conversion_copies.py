"""Explicit, journalled deletion of an owned converted directory."""
import asyncio
import hashlib
import json
import os
import stat
import time
from pathlib import Path

from fastapi import Depends, HTTPException
from mediaseed.conversion_originals import RemoveOriginal
from mediaseed.conversion import fingerprint
from mediaseed.conversion_naming import output_name
from mediaseed.moves import file_path, IDENTITY


def overlaps(a, b):
    return a == b or a.is_relative_to(b) or b.is_relative_to(a)


def identity(value):
    return [value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns]


class CopyRemoval:
    def __init__(self, manager, bridge):
        self.manager, self.bridge = manager, bridge

    def job(self, identifier):
        with self.manager.database() as db:
            row = db.execute('SELECT document FROM media_conversions WHERE id=?', (identifier,)).fetchone()
        if not row:
            raise HTTPException(404, 'Konverteringen findes ikke.')
        job = json.loads(row[0])
        if job['status'] != 'complete' or job.get('kind') == 'mux':
            raise HTTPException(409, 'Sletning her kræver en færdig videokonvertering.')
        if job.get('originalRemoval', {}).get('status') == 'pending':
            raise HTTPException(409, 'Vent til fjernelsen af originalen er afsluttet.')
        return job

    def approved(self, job):
        destination = Path(job['destination'])
        try:
            client = '/downloads/' + destination.relative_to(self.manager.storage.downloads).as_posix()
        except ValueError:
            raise HTTPException(409, 'Kopiens mappe er ikke godkendt.') from None
        selected = self.manager.storage.describe(str(Path(client).parent))
        if selected is None:
            raise HTTPException(409, 'Kopiens mappe er ikke godkendt.')
        _, parent = self.manager.storage.directory(selected['location'], selected['folder'], writable=True)
        if parent != destination.parent:
            raise HTTPException(409, 'Kopiens mappe er ændret.')
        # A conversion may never own an approved storage root itself.
        if any(client.rstrip('/') == r['path'].rstrip('/') for r in self.manager.storage.locations):
            raise HTTPException(409, 'En hel lagerplacering kan ikke slettes.')
        return destination, Path(client), identity(parent.stat())[:2]

    async def unused(self, job, destination, client):
        rows = await self.manager.read('info', {})
        torrents = []
        for row in rows:
            content = row.get('content_path')
            if not isinstance(content, str) or not content.startswith('/'):
                raise HTTPException(409, 'Torrenternes filplaceringer kunne ikke kontrolleres.')
            if not overlaps(Path(content), client):continue
            hash_ = row.get('hash', '')
            if (not IDENTITY.fullmatch(hash_) or hash_ == job['hash'] or not Path(content).is_relative_to(client)
                    or row.get('progress') != 1 or not isinstance(row.get('added_on'), int)):
                raise HTTPException(409, 'En torrent deler mappen med andre filer eller kunne ikke identificeres sikkert. Ingen torrent fjernes.')
            save = row.get('save_path', '')
            if not isinstance(save, str) or not save.startswith('/'):
                raise HTTPException(409, 'Torrentens gemmested kunne ikke bekræftes.')
            details = await self.manager.read('files', {'hash': hash_})
            if not details or len(details) > 20000:
                raise HTTPException(409, 'Torrentens filliste kunne ikke bekræftes.')
            names = []
            for entry in details:
                path = file_path(Path(save), entry['name'])
                if not path.is_relative_to(client) or entry.get('progress') != 1 or type(entry.get('size')) is not int:
                    raise HTTPException(409, 'Torrenten indeholder filer uden for kopien eller er ikke komplet.')
                names.append({'name': path.relative_to(client).as_posix(), 'size': entry['size']})
            torrents.append({'hash': hash_, 'added': row['added_on'], 'name': row.get('name', hash_),
                             'save': save, 'content': content, 'files': sorted(names, key=lambda f: f['name'])})
        with self.manager.database() as db:
            jobs = [json.loads(r[0]) for r in db.execute('SELECT document FROM media_conversions')]
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='uploader_seeding'").fetchone()
            seeds = [json.loads(r[0]) for r in db.execute('SELECT document FROM uploader_seeding')] if exists else []
        for other in jobs:
            sources = [Path(source['source']) / f['name'] for source in [other, *([other['donor']] if other.get('donor') else [])] for f in source.get('files', []) + source.get('companions', [])]
            if other['id'] != job['id'] and not other.get('convertedRemoval', {}).get('status') == 'removed':
                sources.append(Path(other['destination']))
            if any(overlaps(destination, path) for path in sources):
                raise HTTPException(409, 'Mappen bruges som original eller af en anden konvertering.')
        for seed in seeds:
            if seed.get('status') in {'queued', 'awaiting_client', 'stopping', 'checking', 'verifying', 'waiting_vpn', 'starting'} and any(overlaps(Path(f['path']), destination) for f in seed.get('files', [])):
                raise HTTPException(409, 'Seeding af kopien er ved at blive klargjort. Vent til opgaven er afsluttet.')
        # Publication uses this same bridge lock. Also reject queued readers.
        with self.bridge.native.database() as db:
            active = db.execute("SELECT 1 FROM upload_jobs WHERE state IN ('working','queued') LIMIT 1").fetchone()
        if active:
            raise HTTPException(409, 'Uploadklargøring er i gang. Vent til uploadkøen er færdig før sletning.')
        return sorted(torrents, key=lambda t: t['hash'])

    @staticmethod
    def inventory(destination):
        if destination.resolve(strict=True) != destination:
            raise HTTPException(409, 'Kopiens mappe er flyttet eller indeholder symbolske links.')
        files, directories = {}, {}
        def failed(error):raise error
        for root, dirs, names in os.walk(destination, followlinks=False, onerror=failed):
            folder = Path(root)
            directories[folder.relative_to(destination).as_posix()] = identity(folder.lstat())[:2]
            for name in dirs + names:
                path = folder / name
                value = path.lstat()
                if stat.S_ISLNK(value.st_mode) or not (stat.S_ISREG(value.st_mode) or stat.S_ISDIR(value.st_mode)):
                    raise HTTPException(409, 'Mappen indeholder links eller særlige filer og kan ikke slettes her.')
                if stat.S_ISREG(value.st_mode):
                    files[path.relative_to(destination).as_posix()] = identity(value)
                if len(files) + len(directories) > 20000:
                    raise HTTPException(409, 'Kopiens mappe indeholder for mange filer.')
        return files, directories

    async def preview(self, identifier):
        job = self.job(identifier)
        previous = job.get('convertedRemoval', {})
        if previous.get('status') == 'removed':
            return {'status': 'removed', 'message': previous['message']}
        destination, client, parent = self.approved(job)
        torrents = await self.unused(job, destination, client)
        if previous.get('status') == 'pending':
            snapshot = previous['snapshot']
            if previous.get('phase') != 'client' and torrents:
                raise HTTPException(409, 'En torrent bruger igen kopien. Ingen filer slettes.')
            expected = {t['hash']: t for t in snapshot.get('torrents', [])}
            if any(expected.get(t['hash']) != t for t in torrents):
                raise HTTPException(409, 'Torrenten er ændret efter bestilling. Sletningen er stoppet.')
            if snapshot['destination'] != str(destination) or snapshot['parent'] != parent:
                raise HTTPException(409, 'Lageret er ændret. Sletningen er stoppet.')
            if destination.exists():
                files, directories = self.inventory(destination)
                if any(snapshot['files'].get(n) != v for n, v in files.items()) or any(snapshot['directories'].get(n) != v for n, v in directories.items()):
                    raise HTTPException(409, 'Kopiens filer er ændret efter bestilling. Sletningen er stoppet.')
            else:
                files = {}
        else:
            files, directories = self.inventory(destination)
            receipt = json.loads((destination / '.mediaseed-converted.json').read_text())
            if receipt.get('id') != identifier or receipt.get('verified') is not True:
                raise HTTPException(409, 'Mappen kunne ikke bekræftes som denne konvertering.')
            for entry in job['files']:
                name = output_name(entry)
                if fingerprint(file_path(destination, name)) != receipt.get('identities', {}).get(name):
                    raise HTTPException(409, 'Den konverterede video er ændret eller mangler.')
            for torrent in torrents:
                if any(files.get(f['name'], [None, None, None])[2] != f['size'] for f in torrent['files']):
                    raise HTTPException(409, 'Torrentens filer svarer ikke til den bekræftede kopi.')
            snapshot = {'torrents': torrents, 'destination': str(destination), 'parent': parent, 'files': files, 'directories': directories,
                        'originalRemoved': job.get('originalRemoval', {}).get('status') == 'removed'}
        token = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
        return {'status': 'pending' if previous.get('phase') == 'client' and torrents else 'ready',
                'message': 'Seeding er stoppet. Venter på at torrentklienten fjerner den konverterede torrent; filerne bevares indtil da.',
                'torrents': [{k: t[k] for k in ('hash','name')} for t in snapshot.get('torrents', [])],
                'remainingTorrents': len(torrents), 'resuming': previous.get('status') == 'pending', 'confirmation': token,
                'name': job['name'], 'folder': str(destination), 'fileCount': len(files),
                'deleteBytes': sum(v[2] for v in files.values()), 'files': list(files)[:30],
                'originalRemoved': snapshot['originalRemoved'], 'snapshot': snapshot}

    @staticmethod
    def erase(snapshot):
        """Only unlink confirmed files via non-following directory descriptors."""
        destination = Path(snapshot['destination'])
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        with_fd = os.open(destination.parent, flags)
        try:
            if identity(os.fstat(with_fd))[:2] != snapshot['parent']:
                raise OSError('Parent changed')
            try:
                root = os.open(destination.name, flags, dir_fd=with_fd)
            except FileNotFoundError:
                return
            try:
                if identity(os.fstat(root))[:2] != snapshot['directories']['.']:
                    raise OSError('Root changed')
                def open_directory(relative):
                    fd = os.dup(root)
                    try:
                        current = Path('.')
                        for part in Path(relative).parts:
                            current /= part
                            next_fd = os.open(part, flags, dir_fd=fd)
                            os.close(fd);fd = next_fd
                            if identity(os.fstat(fd))[:2] != snapshot['directories'][current.as_posix()]:
                                raise OSError('Directory changed')
                        return fd
                    except BaseException:
                        os.close(fd);raise
                # Preserve the receipt until all other confirmed files are removed.
                for name, expected in sorted(snapshot['files'].items(), key=lambda item: item[0] == '.mediaseed-converted.json'):
                    try:
                        fd = open_directory(str(Path(name).parent))
                    except FileNotFoundError:
                        continue
                    try:
                        try:value = os.stat(Path(name).name, dir_fd=fd, follow_symlinks=False)
                        except FileNotFoundError:continue
                        if not stat.S_ISREG(value.st_mode) or identity(value) != expected:
                            raise OSError('File changed')
                        os.unlink(Path(name).name, dir_fd=fd)
                    finally:os.close(fd)
                for name in sorted(snapshot['directories'], key=lambda n: len(Path(n).parts), reverse=True):
                    if name == '.':continue
                    try:fd = open_directory(str(Path(name).parent))
                    except FileNotFoundError:continue
                    try:
                        try:os.rmdir(Path(name).name, dir_fd=fd)
                        except FileNotFoundError:pass
                    finally:os.close(fd)
            finally:os.close(root)
            os.rmdir(destination.name, dir_fd=with_fd)
        finally:os.close(with_fd)

    async def stop_torrents(self, torrents):
        for torrent in torrents:
            async def stopped():
                rows = await self.manager.read('info', {'hashes': torrent['hash']})
                row = next((r for r in rows if r.get('hash') == torrent['hash']), None)
                if not row or row.get('added_on') != torrent['added'] or row.get('save_path') != torrent['save'] or row.get('content_path') != torrent['content']:
                    raise HTTPException(409, 'Torrenten er ændret. Ingen sletning er bestilt; åbn gennemgangen igen.')
                return row.get('state') in {'stoppedUP', 'pausedUP'}
            if await stopped():continue
            try:
                response = await self.manager.qbit('/api/v2/torrents/stop', 'POST', {'hashes': torrent['hash']})
                if response.status_code not in {200, 204}:raise ValueError()
            except Exception:
                raise HTTPException(503, 'Kopiens seeding kunne ikke stoppes. Ingen sletning er bestilt.') from None
            for attempt in range(20):
                if await stopped():break
                if attempt < 19:await asyncio.sleep(.25)
            else:raise HTTPException(409, 'Afventer stop af seeding. Ingen sletning er bestilt; åbn gennemgangen igen.')

    async def finish(self, job, plan):
        job['convertedRemoval']['phase'] = 'files'
        self.manager.save(job)
        try:
            await asyncio.to_thread(self.erase, plan['snapshot'])
        except OSError:
            raise HTTPException(409, 'Sletningen blev afbrudt. Åbn »Slet konverteret kopi« igen for at kontrollere og fortsætte de resterende filer.') from None
        job['convertedRemoval'].update(status='removed', phase='complete', removedAt=time.time(), message='Den konverterede kopi og dens eventuelle torrent er slettet.')
        self.manager.save(job)
        return {'status': 'removed', 'message': job['convertedRemoval']['message']}

    async def status(self, identifier):
        plan = await self.preview(identifier)
        job = self.job(identifier)
        # A persisted, explicit request is resumed only after the client confirms
        # removal. Never resend an uncertain delete command from a status check.
        if job.get('convertedRemoval', {}).get('phase') == 'client' and plan['status'] == 'ready':
            return await self.finish(job, plan)
        return plan

    async def remove(self, identifier, body):
        if body.confirmed is not True:
            raise HTTPException(422, 'Bekræft at den konverterede kopi skal slettes permanent.')
        async with self.bridge.lock, self.manager.lock:
            job = self.job(identifier)
            if job.get('convertedRemoval', {}).get('phase') == 'client':return await self.status(identifier)
            plan = await self.preview(identifier)
            if plan['status'] == 'removed':return plan
            if body.confirmation != plan['confirmation']:
                raise HTTPException(409, 'Filerne eller torrenten er ændret. Åbn gennemgangen igen.')
            if job.get('convertedRemoval', {}).get('status') == 'pending':
                return await self.finish(job, plan)
            torrents = plan['snapshot'].get('torrents', [])
            await self.stop_torrents(torrents)
            # Stop is asynchronous: validate the entire confirmed plan again.
            plan = await self.preview(identifier)
            if plan.get('confirmation') != body.confirmation:
                raise HTTPException(409, 'Filerne eller torrenten er ændret efter stop. Ingen sletning er bestilt.')
            job = self.job(identifier)
            job['convertedRemoval'] = {'status': 'pending', 'phase': 'client' if torrents else 'files',
                                       'requestedAt': time.time(), 'snapshot': plan['snapshot'],
                                       'message': 'Fjernelse af den konverterede kopi er bestilt.'}
            self.manager.save(job)
            if torrents:
                try:
                    # The app removes only its confirmed file inventory later.
                    response = await self.manager.qbit('/api/v2/torrents/delete', 'POST',
                              {'hashes': '|'.join(t['hash'] for t in torrents), 'deleteFiles': 'false'})
                    if response.status_code not in {200, 204}:raise ValueError()
                except Exception:
                    raise HTTPException(503, 'Fjernelsen kunne ikke bekræftes. Kontrollér status; slettekommandoen sendes ikke igen automatisk.') from None
                return await self.status(identifier)
            return await self.finish(job, plan)


def install_copy_removal(app, authorized, manager):
    def service():return CopyRemoval(manager, app.state.uploader_bridge)
    @app.get('/api/conversions/{identifier}/copy')
    async def preview(identifier: str, session=Depends(authorized)):
        if session.get('role') == 'viewer':raise HTTPException(403, 'Sletning kræver skriveadgang.')
        try:
            value = service()
            async with value.bridge.lock, manager.lock:
                return {k: v for k, v in (await value.status(identifier)).items() if k != 'snapshot'}
        except (OSError, ValueError, KeyError):
            raise HTTPException(409, 'Kopiens filer eller lager kunne ikke kontrolleres. Ingen ny sletning er startet.') from None
    @app.post('/api/conversions/{identifier}/copy/remove')
    async def remove(identifier: str, body: RemoveOriginal, session=Depends(authorized)):
        if session.get('role') == 'viewer':raise HTTPException(403, 'Sletning kræver skriveadgang.')
        try:return {k: v for k, v in (await service().remove(identifier, body)).items() if k != 'snapshot'}
        except (OSError, ValueError, KeyError):
            raise HTTPException(409, 'Sletningen kunne ikke afsluttes. Åbn gennemgangen igen for at kontrollere status.') from None
