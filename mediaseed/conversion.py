"""Opt-in conversion of completed torrent videos; originals and policies stay intact."""
import asyncio
import subprocess
import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from mediaseed import conversion_nfo
from mediaseed.moves import IDENTITY, file_path
from mediaseed.conversion_titles import describe_files, film_order, identify
from mediaseed.conversion_naming import converted_stem, converted_path, output_name, library_label, library_folder
from mediaseed.conversion_options import ConversionOptions,options_dict,keep_companion,protected_options

VIDEO = {'.mkv', '.mp4', '.m4v', '.avi', '.mov', '.ts', '.m2ts', '.webm'}
TERMINAL = {'complete', 'cancelled'}
STAGE_FIELDS = ('fps', 'speed', 'etaSeconds', 'stage', 'stageBytes', 'stageTotal', 'stageRate', 'stagePercent', 'lastActivity')
STABLE = {'uploading', 'stalledUP', 'forcedUP', 'stoppedUP', 'pausedUP', 'queuedUP'}


def atomic(path, document):
    temporary = path.with_name('.'+path.name+'-'+uuid.uuid4().hex)
    try:
        with temporary.open('x') as stream:
            json.dump(document, stream)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def audio_metadata(path):
    try:
        result=subprocess.run(['ffprobe','-v','error','-select_streams','a','-show_streams','-of','json',str(path)],
            capture_output=True,text=True,check=True,timeout=60)
        return json.loads(result.stdout)
    except (subprocess.SubprocessError,ValueError) as error:
        raise ValueError('Lydspor kunne ikke læses') from error


def fingerprint(path):
    info = path.stat()
    if not path.is_file() or path.resolve(strict=True) != path:
        raise ValueError('Video must be a regular file without symbolic links')
    return [info.st_size, info.st_mtime_ns, info.st_dev, info.st_ino]


class ConversionChoice(BaseModel):
    model_config = ConfigDict(extra='forbid')
    torrent_hash: str = Field(max_length=64)
    indexes: list[int] = Field(min_length=1, max_length=10000)
    bitrate: Literal[20, 30, 40] = 20
    location: str = Field(max_length=64)
    folder: str = Field(default='', max_length=1000)
    release_tag: str = Field(default='MDTech', pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$')
    options: ConversionOptions | None=None


    audio_tracks: dict[Annotated[int,Field(ge=0)],list[Annotated[int,Field(strict=True,ge=0)]]]=Field(default_factory=dict,max_length=10000)


class ConversionPreferences(BaseModel):
    model_config=ConfigDict(extra='forbid')
    bitrate: Literal[20,30,40]=30
    release_tag: str=Field(default='MDTech',pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$')
    options: ConversionOptions=Field(default_factory=lambda:ConversionOptions(dolby_vision=False))


class Conversions:
    def __init__(self, database, qbit, storage, cleanup, queue, mux_state=None):
        self.database, self.qbit, self.storage, self.cleanup = database, qbit, storage, cleanup
        self.queue = Path(queue) if queue else None
        self.lock = asyncio.Lock()
        self.analysis_lock = asyncio.Lock()
        self.artwork = None
        with database() as db:
            conversion_nfo.initialize(db)
            db.execute('CREATE TABLE IF NOT EXISTS media_conversions (id TEXT PRIMARY KEY, created REAL NOT NULL, status TEXT NOT NULL, document TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS media_conversion_preferences (owner TEXT PRIMARY KEY, document TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS media_conversion_history_hidden (id TEXT PRIMARY KEY, cleared REAL NOT NULL)')
        from mediaseed.conversion_layout import flatten_pending_library
        flatten_pending_library(self)
        from mediaseed.conversion_library import Library
        self.library=Library(self)
        from mediaseed.conversion_pc import Broker
        self.pc=Broker(self)
        from mediaseed.conversion_mux_jobs import MuxJobs
        self.mux = MuxJobs(self, mux_state or (self.queue/'mux' if self.queue else None))

    def preferences(self,owner):
        with self.database() as db:
            row=db.execute('SELECT document FROM media_conversion_preferences WHERE owner=?',(owner,)).fetchone()
        value=ConversionPreferences.model_validate_json(row[0]).model_dump() if row else ConversionPreferences().model_dump()
        value['options'].update(audio='all', audio_tracks=None)
        return value

    def save_preferences(self,owner,value):
        value = value.model_copy(update={'options':value.options.model_copy(update={'audio':'all', 'audio_tracks':None})})
        with self.database() as db:
            db.execute('INSERT INTO media_conversion_preferences VALUES(?,?) ON CONFLICT(owner) DO UPDATE SET document=excluded.document',(owner,value.model_dump_json()))
        return value.model_dump()

    def records(self):
        with self.database() as db:
            rows = db.execute("SELECT document FROM media_conversions WHERE status NOT IN ('complete','cancelled') OR id IN (SELECT id FROM media_conversions ORDER BY created DESC LIMIT 50) ORDER BY created DESC")
            return [json.loads(row[0]) for row in rows]

    def visible_records(self):
        with self.database() as db:hidden={row[0] for row in db.execute('SELECT id FROM media_conversion_history_hidden')}
        return [job for job in self.records() if job['id'] not in hidden or job['status'] not in {'complete','cancelled','error'}]

    def clear_history(self):
        with self.database() as db:
            before=db.total_changes
            db.execute("INSERT OR IGNORE INTO media_conversion_history_hidden SELECT id,? FROM media_conversions WHERE status IN ('complete','cancelled','error') AND COALESCE(json_extract(document,'$.convertedRemoval.status'),'') != 'pending'",(time.time(),))
            return db.total_changes-before

    def save(self, job, source_nfos=()):
        with self.database() as db:
            if source_nfos:
                job['sourceNfos']=[name for _,name,_ in source_nfos]
                conversion_nfo.store(db,job['id'],source_nfos)
            db.execute('INSERT INTO media_conversions VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET status=excluded.status,document=excluded.document',
                       (job['id'], job['created'], job['status'], json.dumps(job)))
            if job.get('pc') and job['status']=='complete':
                db.execute("UPDATE conversion_owners SET state='complete' WHERE id=? AND state='verified'",(job['id'],))

    def readiness(self):
        reason = 'GPU conversion is not installed. Install the MediaSeed conversion worker and grant an NVIDIA GPU.'
        if self.queue:
            try:
                value = json.loads((self.queue/'worker.json').read_text())
                if not 0 <= time.time()-value['at'] < 45:
                    reason = 'The conversion worker is offline. Originals are preserved.'
                elif value.get('ready') is True and 'audio-copy-sha256' not in value.get('capabilities', []):
                    reason = 'Update the conversion worker to verify every original audio track.'
                elif value.get('ready') is True and 'ac3-backup-v2' not in value.get('capabilities', []):
                    reason = 'Update the conversion worker for AC-3 backups. Existing jobs are preserved.'
                elif value.get('ready') is True:
                    return {'ready': True, 'reason': '', 'encoder': 'NVIDIA HEVC','capabilities':value.get('capabilities',[])}
                else:
                    reason = 'The NVIDIA HEVC test failed. Check GPU access, driver and converter tools.'
            except (OSError, ValueError, TypeError, KeyError):
                pass
        return {'ready': False, 'reason': reason, 'encoder': 'NVIDIA HEVC'}

    def guard(self, path, payload):
        if path.rsplit('/', 1)[-1] not in {'delete', 'setLocation', 'recheck', 'renameFile', 'renameFolder'}:
            return
        hashes = str((payload or {}).get('hashes', (payload or {}).get('hash', ''))).lower().split('|')
        from mediaseed.conversion_mux_jobs import source_hashes
        if any(j['status'] not in TERMINAL and (source_hashes(j).intersection(hashes) or 'all' in hashes) for j in self.records()):
            raise HTTPException(409, 'Finish or cancel the conversion before removing, moving or checking its originals')

    async def read(self, endpoint, payload):
        response = await self.qbit('/api/v2/torrents/'+endpoint, payload=payload)
        if response.status_code != 200:
            raise HTTPException(503, 'Torrent information is unavailable')
        try:
            result = response.json()
            if not isinstance(result, list): raise ValueError()
            return result
        except (ValueError, TypeError):
            raise HTTPException(503, 'Torrent information is invalid') from None

    async def inspect(self, identifier):
        if not IDENTITY.fullmatch(identifier): raise HTTPException(422, 'Choose a torrent')
        rows = await self.read('info', {'hashes': identifier, 'limit': 1})
        row = next((r for r in rows if str(r.get('hash', '')).lower() == identifier.lower()), None)
        if not row or row.get('progress') != 1 or row.get('state') not in STABLE:
            raise HTTPException(409, 'Choose a completed torrent. Downloading, moving and checking torrents cannot be converted.')
        selected = self.storage.describe(str(row.get('save_path', '')).rstrip('/'))
        if not selected: raise HTTPException(409, 'Original is outside approved storage')
        _, root = self.storage.directory(selected['location'], selected['folder'])
        files = await self.read('files', {'hash': identifier})
        if not 1 <= len(files) <= 20000: raise HTTPException(409, 'Torrent file list is unavailable or too large')
        videos = []
        video_count = 0
        for index, entry in enumerate(files):
            if Path(str(entry.get('name', ''))).suffix.lower() not in VIDEO: continue
            video_count += 1
            source = file_path(root, entry['name'])
            if entry.get('progress') != 1 or type(entry.get('size')) is not int:
                continue
            try: identity = fingerprint(source)
            except (OSError, ValueError): continue
            if identity[0] != entry['size']: continue
            videos.append({'index': index, 'name': entry['name'], 'size': entry['size'], 'identity': identity})
        row=dict(row)
        row['_video_count']=video_count
        row['_nfo_files']={f['name']:(f.get('size') if f.get('progress')==1 else None) for f in files
                           if str(f.get('name','')).lower().endswith('.nfo')}
        return row, root, videos, selected

    async def create(self, choice):
        if not self.readiness()['ready']: raise HTTPException(409, self.readiness()['reason'])
        if 'conversion-audio-v2' not in self.readiness().get('capabilities',[]):
            raise HTTPException(409, 'Update the conversion worker before using conversion options. Existing jobs are preserved.')
        if choice.audio_tracks or (choice.options and (choice.options.audio != 'all' or choice.options.audio_tracks)):
            raise HTTPException(422, 'All original audio tracks are required. Reload the conversion settings.')
        async with self.lock, self.cleanup.lock:
            if len([j for j in self.records() if j['status'] not in TERMINAL]) >= 50:
                raise HTTPException(409, 'Finish or cancel pending conversions first')
            row, source_root, videos, source_storage = await self.inspect(choice.torrent_hash)
            indexes = set(choice.indexes)
            # Keep the reviewed order, including non-contiguous torrent file indexes.
            by_index = {f['index']: f for f in videos}
            chosen = [by_index[i] for i in choice.indexes if i in by_index]
            if len(indexes) != len(choice.indexes) or len(chosen) != len(indexes):
                raise HTTPException(422, 'Choose available complete video files')
            from mediaseed.conversion_mux_jobs import source_hashes
            identities={tuple(e['identity']) for e in chosen}
            if any((row['hash'] in source_hashes(j) or
                    (j.get('kind')=='library' and any(tuple(e['identity']) in identities for e in j['files'])))
                   and j['status'] not in TERMINAL for j in self.records()):
                raise HTTPException(409, 'This torrent already has a conversion')
            _, destination = self.storage.directory(choice.location, choice.folder, writable=True)
            identifier = uuid.uuid4().hex
            chosen = [{**f, 'output': converted_path(f['name'], choice.bitrate, choice.release_tag)} for f in chosen]
            label = library_folder(chosen,row.get('name','Video'),identifier)
            library = destination if choice.location=='converted-movies' or destination.name=='Konverteret' else destination/'Konverteret'
            target = library/label
            if target.exists() or target.is_symlink() or any(
                    j.get('destination')==str(target) and j['status'] not in TERMINAL for j in self.records()):
                raise HTTPException(409, 'A converted release with this name already exists. Choose another tag or destination.')
            if source_storage['folder'] and target.is_relative_to(source_root):
                raise HTTPException(409, 'Choose a destination outside the original torrent folder')
            # Output must remain outside the torrent's release tree so qBittorrent
            # cleanup cannot remove the converted copy with the original release.
            for entry in chosen:
                top = source_root/Path(entry['name']).parts[0]
                if target == top or target.is_relative_to(top):
                    raise HTTPException(409, 'Choose a destination outside the original release folder')
            names = [output_name(f) for f in chosen]
            if len(set(n.casefold() for n in names)) != len(names):
                raise HTTPException(409, 'Converted video names would collide')
            companions = {}
            source_nfos = []
            options = options_dict(choice.options.model_dump() if choice.options else None)
            listed = row.get('_nfo_files', {})
            # A release-group NFO may have a different name. Never infer ownership
            # from a neighbouring file in a shared directory or a multi-film pack.
            sole_nfo = next(iter(listed)) if len(listed)==row.get('_video_count')==1 else None
            extensions = {'.srt','.ass','.ssa','.sub','.idx','.vtt','.nfo','.jpg','.jpeg','.png'}
            for entry in chosen:
                video_path = file_path(source_root, entry['name'])
                for count, path in enumerate(video_path.parent.iterdir()):
                    if count >= 2000: raise HTTPException(409, 'Too many companion files in the video folder')
                    if path.suffix.lower() not in extensions or path.is_symlink() or not path.is_file():continue
                    relative = path.relative_to(source_root).as_posix()
                    matches = path.name.startswith(video_path.stem+'.')
                    if path.suffix.lower()=='.nfo':
                        matches = path.stem.casefold()==video_path.stem.casefold()
                        if not matches and relative!=sole_nfo:continue
                        if relative in listed and listed[relative] is None:continue
                        if not (options['archive_nfo'] or options['copy_nfo']):continue
                        if relative in listed and listed[relative]!=path.stat().st_size:
                            raise HTTPException(409,'A source NFO changed. Review the selection again.')
                        if options['archive_nfo']:conversion_nfo.capture(source_nfos,path,entry['name'])
                    elif not matches:continue
                    if keep_companion(path,video_path.stem,options):
                        suffix = path.name[len(video_path.stem):] if matches and path.suffix.lower()!='.nfo' else '.nfo'
                        output = Path(entry['output']).with_suffix('').as_posix()+suffix
                        companions[relative] = {'name': relative, 'output': output, 'identity': fingerprint(path)}
            all_names = names+[f['output'] for f in companions.values()]
            if len({n.casefold() for n in all_names}) != len(all_names):
                raise HTTPException(409, 'Converted file names would collide')
            required = sum(f['size'] for f in chosen)+1024**3
            if shutil.disk_usage(destination).free < required:
                raise HTTPException(409, 'Not enough space for a separate converted copy. Originals must remain available for seeding.')
            # Worker bind mounts are at each approved storage root, not every
            # arbitrary library subfolder. Keep staging in that shared root.
            _, staging_root = self.storage.directory(choice.location, '', writable=True)
            self.storage.incomplete(self.storage.destination(choice.location, ''))
            work = staging_root/'.incomplete'/('mediaseed-conversion-'+identifier)
            library.mkdir(exist_ok=True)
            if library.resolve(strict=True) != library or not library.is_dir():
                raise HTTPException(409, 'Converted library folder must not be a symbolic link')
            work.mkdir(mode=0o700)
            self.queue.mkdir(mode=0o700, parents=True, exist_ok=True)
            job = {'audioAc3All': True, 'id': identifier, 'created': time.time(), 'status': 'queued', 'hash': row['hash'],
                   'sourceVideoCount': len(videos),
                   'added': row.get('added_on'), 'name': str(row.get('name', ''))[:500], 'bitrate': choice.bitrate,
                   'source': str(source_root), 'work': str(work), 'destination': str(target),
                   'releaseTag': choice.release_tag, 'files': chosen, 'companions': list(companions.values()), 'error': None, 'originalBytes': sum(f['size'] for f in chosen)}
            if choice.options is not None:job['options']=choice.options.model_dump()
            self.save(job,source_nfos)  # Recovery can recreate a missing request after a crash.
            atomic(self.queue/(identifier+'.request.json'), job)
            return self.public(job)

    def film(self, name, label=None, *, source=None, enqueue=True):
        info = dict(label or identify(name))
        if self.artwork and not info.get('extra'):
            # One release poster is misleading on every member of a box set.
            artwork = self.artwork.existing(source) if source and not info.get('count') else {}
            info.update(artwork or self.artwork.lookup(name, enqueue=enqueue))
        return info

    def video_choices(self, identifier, videos):
        labels = describe_files(videos)
        result = []
        for v in videos:
            item = {k:v[k] for k in ('index','name','size')}
            item['film'] = self.film(v['name'], labels[None, v['index']], source=identifier)
            result.append(item)
        return sorted(result, key=film_order)

    def advised_excluded(self, completed=None):
        with self.database() as db:
            jobs=[json.loads(row[0]) for row in db.execute("SELECT document FROM media_conversions WHERE status != 'cancelled'")]
        excluded=set()
        for job in jobs:
            if job['status']!='complete':
                from mediaseed.conversion_mux_jobs import source_hashes
                excluded.update(source_hashes(job));continue
            # History is evidence, not proof that the converted media still exists.
            # Keep hidden/renamed real outputs excluded, but allow deleted copies
            # to appear in a later analysis without changing their old receipt.
            try:
                for entry in job['files']:
                    path=file_path(Path(job['destination']),output_name(entry))
                    try:fingerprint(path)
                    except FileNotFoundError:continue
                    if completed is None or job.get('kind') in ('library', 'mux') or not entry.get('identity'):
                        excluded.add(job['hash']);break
                    completed.add((job['hash'], entry['index'], tuple(entry['identity'])))
            except (OSError,ValueError,KeyError,HTTPException):
                excluded.add(job['hash']) # Unavailable storage is not deletion.
        return excluded

    async def analyze(self):
        if not self.queue or not self.readiness()['ready']:
            raise HTTPException(409, self.readiness()['reason'])
        async with self.analysis_lock:
            rows=await self.read('info', {'filter':'completed','limit':500})
            completed = set()
            excluded = self.advised_excluded(completed)
            candidates=[r for r in rows if r.get('progress')==1 and r.get('state') in STABLE and r.get('hash') not in excluded
                        and self.storage.describe(str(r.get('save_path','')).rstrip('/'))]
            if any(r['id']=='movies' for r in self.storage.locations):
                candidates=[r for r in candidates if self.storage.describe(str(r.get('save_path','')).rstrip('/'))['location']=='movies']
            candidates.sort(key=lambda r:int(r.get('size') or r.get('total_size') or 0),reverse=True)
            entries=[];failures=0
            scanned = 0
            for row in candidates[:80]:
                if scanned >= 40 or len(entries) >= 120:
                    break
                try:
                    _,root,videos,_=await self.inspect(row['hash'])
                    if videos and all((row['hash'], v['index'], tuple(v['identity'])) in completed for v in videos):
                        continue
                    scanned += 1
                    for video in videos:
                        if len(entries)>=120:break
                        entries.append({'hash':row['hash'],'title':str(row.get('name','Video'))[:500],
                                        'index':video['index'],'name':video['name'],'path':str(root/video['name']),'identity':video['identity']})
                except HTTPException:failures+=1
            atomic(self.queue/'analysis-inventory.json', {'at':time.time(),'files':entries,'truncated':len(candidates)>40 or len(entries)>=120,'failures':failures})
            return {'accepted':True,'files':len(entries)}

    def advice(self, bitrate):
        from mediaseed.conversion_advice import cache_key, estimate
        if not self.queue:return {'rows':[],'total':0,'pending':0,'scanned':False}
        try:inventory=json.loads((self.queue/'analysis-inventory.json').read_text())
        except (OSError,ValueError):return {'rows':[],'total':0,'pending':0,'scanned':False}
        rows=[];pending=0;errors=inventory.get('failures',0)
        completed = set()
        excluded = self.advised_excluded(completed)
        labels = describe_files(inventory['files'])
        from mediaseed.conversion_library import ledger
        with self.database() as db:active_files=ledger(db,library_only=True)
        for entry in inventory['files']:
            identity = tuple(entry.get('identity', ()))
            if (entry['hash'] in excluded or identity in active_files
                    or (entry['hash'],entry['index'],identity) in completed):
                continue
            try:data=json.loads((self.queue/('analysis-'+cache_key(entry)+'.json')).read_text())
            except (OSError,ValueError):pending+=1;continue
            if data.get('error'):errors+=1;continue
            try:
                if fingerprint(Path(entry['path']))!=entry['identity']:errors+=1;continue
                result=estimate(entry,data['metadata'],bitrate)
            except (OSError,ValueError,KeyError):errors+=1;continue
            info = labels[entry['hash'], entry['index']]
            film = self.film(entry['name'], info, source=entry['hash'])
            rows.append({**{k:entry[k] for k in ('hash','title','index','name')}, 'film':film, **result})
        rows.sort(key=lambda r:r['savingBytes'],reverse=True)
        return {'rows':rows,'total':len(inventory['files']),'pending':pending,'errors':errors,'scanned':True,
                'at':inventory['at'],'truncated':inventory['truncated']}

    def public(self, job):
        files = job['files']
        current = job.get('currentFile') or (files[0].get('name') if files else '')
        number = next((i for i, f in enumerate(files, 1) if f.get('name') == current), None)
        output = Path(output_name(files[number - 1])) if number else None
        metrics = {k:job.get(k) for k in STAGE_FIELDS}
        if job['status'] != 'encoding':
            metrics.update(fps=None, etaSeconds=None)
        source = job['hash'] if job.get('sourceVideoCount') == 1 else None
        film = self.film(current, source=source, enqueue=False) if current else {}
        return {k: job[k] for k in ('id', 'created', 'status', 'hash', 'name', 'bitrate', 'error', 'originalBytes')} | {
            'film': film, 'sourceNfos':job.get('sourceNfos',[]),
            'filmOrder': [identify(f.get('name')) for f in files[:30]] if len(files)>1 else [],
            'fileNumber': number, 'releaseTag': job.get('releaseTag'),
            'outputFile': output.name if output else None,
            'outputFolder': str(Path(job['destination']) / output.parent) if output else job['destination'],
            'fileCount': len(job['files']), 'progress': job.get('progress', 0),
            'outputBytes': job.get('outputBytes'), 'potentialSavingBytes': max(0, job['originalBytes']-job.get('outputBytes', job['originalBytes'])),
            'destination': job['destination'], 'originalsRetained': job.get('originalRemoval',{}).get('status')!='removed',
            'audioAc3': bool(job.get('audioAc3')),
            'audioAc3All': bool(job.get('audioAc3All')),
            'audioAc3Backup': bool(job.get('audioAc3Backup')),
            'audioEac3': bool(job.get('audioEac3')),
            'backupCount': job.get('backupCount', 0),
            'audioVerified': job.get('audioVerified', False),
            'measured': job.get('measured', [])[:30],
            'audioTracks': {str(f['index']):f['audioTracks'] for f in job['files'] if 'audioTracks' in f},
            'convertedRemoval':{k:v for k,v in job.get('convertedRemoval',{}).items() if k in {'status','message','requestedAt','removedAt'}},
            'originalRemoval':{k:v for k,v in job.get('originalRemoval',{}).items() if k in {'status','message','requestedAt','removedAt'}},'options':options_dict(job.get('options')),
            **metrics, **{k: job.get(k) for k in ('updated','started','currentFile','worker')},
            'kind':job.get('kind','conversion'),
            **{k:job[k] for k in ('pcPhase','pcOffline') if k in job},
            'donorName':job.get('proposal',{}).get('donor',{}).get('name'),
            'muxAudio':job.get('proposal',{}).get('audio',{}).get('label'),
            'cancelling': bool((queue := self.mux.queue if job.get('kind')=='mux' else self.queue) and (queue/(job['id']+'.cancel')).exists() and job['status'] not in TERMINAL)}

    async def tick(self):
        async with self.lock:
            try: await self.mux.tick()
            except Exception:
                import logging
                logging.exception('Could not advance mux jobs; existing conversions are preserved')
            from mediaseed.conversion_layout import flatten_pending_library
            flatten_pending_library(self)
            for job in self.records():
                if job['status'] in TERMINAL: continue
                try:
                    if job.get('pc') and await self.pc.advance(job):continue
                    queue = self.mux.queue if job.get('kind')=='mux' else self.queue
                    if not queue: continue
                    if job.get('kind')!='mux':
                        request = queue/(job['id']+'.request.json')
                        if not request.exists():
                            if job.get('kind')=='library':
                                from mediaseed.conversion_library import check_original
                                check_original(self,job)
                            atomic(request, job)
                    status_path = queue/(job['id']+'.status.json')
                    if not status_path.exists(): continue
                    status = json.loads(status_path.read_text())
                    if status.get('id') != job['id']: raise ValueError('Wrong conversion identity')
                    state = status.get('state')
                    if state not in {'encoding', 'muxing', 'verifying', 'ready', 'error', 'cancelled'}: continue
                    job.update(progress=min(100, max(0, float(status.get('progress', 0)))), status=state)
                    for key in STAGE_FIELDS:
                        job.pop(key, None)
                    for key in ('updated','started','currentFile','worker', *STAGE_FIELDS):
                        if key in status: job[key] = status[key]
                    if state in {'encoding', 'muxing', 'verifying'}:
                        job['error'] = None
                    if state == 'error':
                        job['error'] = {'mux':'Muxing eller kontrollen af lyd/billede fejlede. Begge originaler er bevaret. Analysér igen eller kontrollér mux-loggen.',
                                        'audio_integrity':'Original audio could not be verified. No copy was published.',
                                        'selection':'Ingen lydspor matcher de valgte sprog. Originalen er bevaret. Vælg andre sprog eller alle lydspor.',
                                        'no_saving':'The converted copy is not smaller. Originals are preserved; cancel this job to release its temporary space.',
                                        'space':'Not enough working space. Originals are preserved.',
                                        'validation':'Video, HDR, audio or subtitle validation failed. Originals are preserved.'}.get(status.get('errorCode'),
                                        'Conversion failed. Originals are preserved. Check the conversion log or cancel and try again.')
                    if state == 'cancelled': job['error'] = None
                    if state == 'ready':
                        if (queue/(job['id']+'.cancel')).exists(): continue
                        await self.publish(job, status)
                    self.save(job)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    job.update(status='error', error='Could not verify or publish the converted copy. Originals are preserved.')
                    self.save(job)

    async def publish(self, job, status):
        if job.get('kind')=='mux': await self.mux.validate_sources(job)
        if job.get('kind')=='library':
            from mediaseed.conversion_library import check_original
            check_original(self,job)
            source_root=Path(job['source'])
        else:
            row, source_root, videos, _ = await self.inspect(job['hash'])
            if row.get('added_on') != job['added'] or str(source_root) != job['source']:
                raise ValueError('Torrent changed')
            current = {v['index']: v for v in videos}
            if any(current.get(f['index'], {}).get('identity') != f['identity'] for f in job['files']):
                raise ValueError('Original changed')
        work, target = Path(job['work']), Path(job['destination'])
        output = work/'result'
        # A verified receipt lives inside the complete directory and follows its
        # atomic rename, allowing recovery after publish but before the DB commit.
        existing = target if target.exists() else output
        if existing.resolve(strict=True)!=existing or (existing/'.mediaseed-converted.json').is_symlink():
            raise ValueError('Output directory changed')
        receipt = json.loads((existing/'.mediaseed-converted.json').read_text())
        if job.get('options') is not None and options_dict(receipt.get('options'))!=protected_options(job['options']):
            raise ValueError('Output settings do not match the requested options')
        if job.get('audioAc3All') and receipt.get('audioAc3All') is not True:
            raise ValueError('Missing AC-3 backup verification')
        if job.get('audioAc3Backup') and receipt.get('audioAc3Backup') is not True:
            raise ValueError('Missing AC-3 policy verification')
        if job.get('audioEac3') and receipt.get('audioEac3') is not True:
            raise ValueError('Missing E-AC-3 policy verification')
        if receipt.get('id') != job['id'] or receipt.get('verified') is not True:
            raise ValueError('Missing verified receipt')
        if receipt.get('files') != [output_name(f) for f in job['files']]:
            raise ValueError('Wrong output manifest')
        if job.get('kind') != 'mux':
            # New jobs require a verification receipt even across an interrupted publication.
            if receipt.get('audioVerified') is not True:
                raise ValueError('Missing original audio verification')
            measured = receipt.get('measured', [])
            if len(measured) != len(job['files']):
                raise ValueError('Missing per-file verification')
            if not all(isinstance(row, dict) and type(row.get('audioCount')) is int
                       and row['audioCount'] >= 0 for row in measured):
                raise ValueError('Invalid per-file verification')
        total = 0
        for name in receipt['files']:
            path = file_path(existing, name)
            identity = fingerprint(path)
            if receipt.get('identities', {}).get(name) != identity: raise ValueError('Output changed')
            total += identity[0]
        for entry in job.get('companions', []):
            name = entry['name']
            if fingerprint(file_path(source_root, name)) != entry['identity']:
                raise ValueError('Companion changed')
            if fingerprint(file_path(existing, entry.get('output', name))) != receipt.get('companionIdentities', {}).get(entry.get('output', name)):
                raise ValueError('Companion output changed')
        if job.get('kind')=='mux':
            if receipt.get('kind')!='mux' or receipt.get('proposal')!=job['proposal']['id'] or receipt.get('delayMs')!=job['delayMs'] or not receipt.get('videoHash') or not receipt.get('audioHash'):
                raise ValueError('Missing mux evidence')
        if total <= 0 or (job.get('kind')!='mux' and total >= job['originalBytes']): raise ValueError('Output does not save space')
        if not target.exists(): output.rename(target)
        if job.get('kind') != 'mux':
            job.update(audioVerified=True, measured=measured[:30])
            if receipt.get('audioEac3') or receipt.get('audioAc3Backup') or receipt.get('audioAc3All'):
                job.pop('audioAc3', None)
                job.update(backupCount=sum(bool(m.get('backupAdded')) for m in measured))
            if 'options' in job:
                job['options'] = protected_options(job['options'])
            for item in job['files']:
                item.pop('audioTracks', None)
        else:
            job['audioVerified'] = receipt.get('audioVerified') is True
        job.update(status='complete', progress=100, outputBytes=total, error=None)

    async def run(self):
        while True:
            await self.tick()
            await asyncio.sleep(2)

    async def cancel(self, identifier):
        import fcntl
        async with self.lock:
            job = next((j for j in self.records() if j['id'] == identifier), None)
            if job is None: raise HTTPException(404, 'Conversion not found')
            if job['status'] in TERMINAL: return self.public(job)
            if job.get('pc') and await self.pc.cancel(job):return self.public(job)
            queue = self.mux.queue if job.get('kind')=='mux' else self.queue
            if queue is None: raise HTTPException(409, 'Restore conversion worker configuration before cancelling this job')
            atomic(queue/(identifier+'.cancel'), {'id': identifier})
            with (queue/(identifier+'.lock')).open('a') as handle:
                try: fcntl.flock(handle, fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError: return {'accepted': True}
                work = Path(job['work'])
                if (work.parent.name != '.incomplete' or work.name != 'mediaseed-conversion-'+identifier
                        or work.resolve() != work):
                    raise HTTPException(409, 'Conversion workspace changed; review storage before cancellation')
                if work.exists(): await asyncio.to_thread(shutil.rmtree, work)
                job.update(status='cancelled', error=None)
                self.save(job)
            return self.public(job)


def install_conversions(app, authorized, database, qbit, storage, cleanup, queue, mux_state=None):
    manager = Conversions(database, qbit, storage, cleanup, queue, mux_state)
    from mediaseed.conversion_mux_jobs import install_routes
    install_routes(app, authorized, manager.mux)
    from mediaseed.conversion_library import install_routes as install_library
    install_library(app,authorized,manager.library)
    from mediaseed.conversion_pc import install_routes as install_pcs
    install_pcs(app,authorized,manager.pc)
    app.state.conversions = manager
    conversion_nfo.install(app,authorized,manager)
    from mediaseed.conversion_originals import OriginalRemoval,RemoveOriginal
    originals=OriginalRemoval(manager);app.state.conversion_originals=originals
    from mediaseed.conversion_copies import install_copy_removal
    install_copy_removal(app, authorized, manager)
    dependency = Depends(authorized)

    @app.get('/api/conversions')
    async def listing(session=dependency):
        try:await originals.refresh()
        except HTTPException:pass
        jobs=manager.visible_records()
        queued=sorted((j for j in jobs if j['status']=='queued'),key=lambda j:(j['created'],j['id']))
        positions={j['id']:index+1 for index,j in enumerate(queued)}
        return {**manager.readiness(), 'serverTime':time.time(), 'jobs': [{**manager.public(j), 'queuePosition':positions.get(j['id'])} for j in jobs]}

    @app.get('/api/conversions/{identifier}/original')
    async def original_preview(identifier:str,session=dependency):
        if session.get('role')=='viewer':raise HTTPException(403,'Fjernelse kræver skriveadgang.')
        try:
            await originals.refresh(identifier)
            return {k:v for k,v in (await originals.preview(identifier)).items() if k not in {'snapshot','storage'}}
        except (OSError,ValueError,KeyError):raise HTTPException(409,'Originalen eller den konverterede kopi kunne ikke kontrolleres. Ingen filer slettes.') from None

    @app.post('/api/conversions/{identifier}/original/remove',status_code=202)
    async def remove_original(identifier:str,body:RemoveOriginal,session=dependency):
        if session.get('role')=='viewer':raise HTTPException(403,'Fjernelse kræver skriveadgang.')
        try:return await originals.remove(identifier,body)
        except (OSError,ValueError,KeyError):raise HTTPException(409,'Originalen eller den konverterede kopi kunne ikke kontrolleres. Kontrollér status før et nyt forsøg.') from None

    @app.post('/api/conversions/history/clear')
    async def clear_history(session=dependency):
        if session.get('role')=='viewer':raise HTTPException(403,'Historik kræver skriveadgang.')
        async with manager.lock:cleared=manager.clear_history()
        return {'cleared':cleared,'mediaPreserved':True}

    @app.get('/api/conversions/preferences')
    async def preferences(session=dependency):
        return manager.preferences(str(session.get('id','local')))

    @app.put('/api/conversions/preferences')
    async def save_preferences(body: ConversionPreferences, session=dependency):
        return manager.save_preferences(str(session.get('id','local')),body)

    @app.get('/api/conversions/recommendations')
    async def advice(bitrate: Literal['20','30','40'] = '30', session=dependency):
        return manager.advice(int(bitrate))

    @app.post('/api/conversions/analyze', status_code=202)
    async def analyze(session=dependency):
        return await manager.analyze()

    inspections = asyncio.Semaphore(2)

    @app.get('/api/conversions/torrents/{identifier}')
    async def files(identifier: str, session=dependency):
        row, _, videos, selected = await manager.inspect(identifier)
        return {'name': row.get('name'), 'files': manager.video_choices(identifier, videos),
                'qualityAvailable': True, 'storage': selected,
                'destinationStorage': {'location': selected['location'], 'folder': ''}}

    @app.get('/api/conversions/torrents/{identifier}/quality/{index}')
    async def file_quality(identifier: str, index: int, session=dependency):
        from mediaseed.conversion_advice import cache_key, metadata
        from mediaseed.conversion_quality import SCHEMA, comparison
        async with inspections:
            _, root, videos, _ = await manager.inspect(identifier)
            entry = next((v for v in videos if v['index'] == index), None)
            if entry is None:
                raise HTTPException(404, 'Choose available complete video files')
            path = file_path(root, entry['name'])
            info = None
            if manager.queue:
                key = cache_key(dict(entry, path=str(path)))
                try:
                    saved = json.loads((manager.queue/('analysis-'+key+'.json')).read_text())
                    if saved.get('schema') == SCHEMA:
                        info = saved.get('metadata')
                except (OSError, ValueError):
                    pass
            try:
                info = info or await asyncio.to_thread(metadata, path)
                if fingerprint(path) != entry['identity']:
                    raise ValueError()
                return {'name': entry['name'], 'size': entry['size'], 'quality': comparison(info, entry['size'])}
            except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
                raise HTTPException(409, 'Could not read the original bitrate.') from None

    @app.get('/api/conversions/torrents/{identifier}/audio/{index}')
    async def audio_files(identifier: str, index: int, session=dependency):
        _,root,videos,_=await manager.inspect(identifier)
        entry=next((f for f in videos if f['index']==index),None)
        if entry is None:raise HTTPException(404,'Videofilen findes ikke')
        path=file_path(root,entry['name'])
        try:
            data=await asyncio.to_thread(audio_metadata,path)
            if fingerprint(path)!=entry['identity']:raise ValueError('Original changed')
        except (ValueError,OSError):
            raise HTTPException(409,'Lydspor kunne ikke læses. Kontrollér filen og FFprobe-installationen.') from None
        return {'tracks':[{'index':i,'codec':s.get('codec_name','unknown'),'channels':s.get('channels'),
            'language':s.get('tags',{}).get('language','und'),'title':s.get('tags',{}).get('title',''),
            'default':bool(s.get('disposition',{}).get('default'))} for i,s in enumerate(data['streams'])]}

    @app.post('/api/conversions', status_code=202)
    async def create(body: ConversionChoice, session=dependency):
        try: return await manager.create(body)
        except OSError: raise HTTPException(409, 'Conversion storage is unavailable') from None

    @app.post('/api/conversions/{identifier}/cancel', status_code=202)
    async def cancel(identifier: str, session=dependency):
        return await manager.cancel(identifier)
    return manager
