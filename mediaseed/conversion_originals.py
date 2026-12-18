"""Explicit original-torrent removal after verification of the independent converted copy."""
import asyncio,hashlib,json,math,os,time
from pathlib import Path
from fastapi import HTTPException
from pydantic import BaseModel,ConfigDict,Field
from mediaseed.conversion import STABLE, VIDEO, fingerprint
from mediaseed.conversion_naming import output_name, converted_path
from mediaseed.moves import file_path,IDENTITY
from mediaseed.cleanup import cleanup_identity, CleanupPolicy, SeedBlocked


def _number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _met(mode, time_ok, ratio_ok):
    return {'time': time_ok, 'ratio': ratio_ok, 'both': time_ok and ratio_ok,
            'either': time_ok or ratio_ok}.get(mode, False)


def seed_check(cleanup, row):
    """Manual removal requires the original's own goal, plus any active cleanup thresholds."""
    unknown = 'Original seeding progress could not be verified. No files were deleted.'
    if (row.get('state') not in STABLE or not _number(row.get('progress')) or row['progress'] != 1
            or not _number(row.get('added_on')) or not row['added_on']):
        raise HTTPException(409, unknown)
    identifier = row['hash'].lower()
    rules = [r for r in cleanup.records() if identifier in r['hashes']]
    if len(rules) > 1 or any(r.get('status') != 'active' or not cleanup_identity(r, row) for r in rules):
        raise HTTPException(409, unknown)
    raw = row.get('seeding_time')
    ledger = cleanup.credit
    saved = ledger.load(identifier) if ledger else None
    if saved and saved.get('added_on') not in (None, row['added_on']):
        raise HTTPException(409, unknown)
    credit = ledger.observe(row) if ledger else {}
    target = credit.get('ratio_limit', 1)
    if not _number(target) or target < 1:
        raise HTTPException(409, unknown)
    ratio = credit.get('credited_ratio')
    if not credit and not ledger:
        ratio = row.get('ratio')
    clock = credit.get('seeding_time') if credit else raw
    if credit.get('credit_observation_stale'):
        # Never use a cached ratio. A regressed upload counter need not invalidate
        # independently verified seed time on the same import.
        ratio = clock = None
        if saved and saved.get('added_on') == row['added_on']:
            clock = saved.get('seed_clock', {}).get('seconds')
    if not _number(raw) or not _number(clock):
        seconds = None
    else:
        seconds = min(raw, clock)
    if (not _number(ratio) or not _number(row.get('ratio')) or not _number(row.get('uploaded'))
            or not _number(row.get('downloaded')) or (ratio > 0 and not row['uploaded'])):
        ratio = None
    def meets(mode, hours, goal):
        return _met(mode, seconds is not None and seconds >= hours * 3600,
                    ratio is not None and ratio >= goal)
    if not meets('either', 50, target):
        if seconds is None or ratio is None:
            raise HTTPException(409, unknown)
        raise HTTPException(409, 'The original needs 50 hours of seeding or the selected credited ratio. Check progress in Downloads.')
    policy = None
    if rules:
        rule = rules[0]
        policy = CleanupPolicy(**{k: rule[k] for k in ('mode', 'hours', 'ratio')})
        if not meets(policy.mode, policy.hours, policy.ratio):
            raise HTTPException(409, 'The original has not met its additional cleanup goal. Check the rule in Downloads.')
    return {'seconds': seconds, 'ratio': ratio, 'target': target,
            'rule': policy.model_dump(exclude={'delete_files'}) if policy else None}


async def guard_original_delete(manager, payload):
    """Also protect converted originals from early confirmation in Downloads and automatic cleanup."""
    identifiers = str((payload or {}).get('hashes', '')).lower().split('|')
    with manager.database() as db:
        originals = {h for h, in db.execute("""
            WITH jobs AS (
                SELECT document FROM media_conversions WHERE status='complete'
                AND coalesce(json_extract(document,'$.originalRemoval.status'),'') != 'removed'
            )
            SELECT lower(json_extract(document,'$.hash')) FROM jobs
            UNION SELECT lower(json_extract(document,'$.donor.hash')) FROM jobs
            UNION SELECT lower(value) FROM jobs, json_each(document,'$.sourceHashes')
        """) if h}
    for h in originals if 'all' in identifiers else originals.intersection(identifiers):
        try:
            rows = await manager.read('info', {'hashes': h, 'limit': 1})
            if len(rows) != 1 or rows[0].get('hash') != h:
                raise HTTPException(409, 'Original seeding progress could not be verified. No files were deleted.')
            seed_check(manager.cleanup, rows[0])
        except HTTPException as error:
            raise SeedBlocked(error.status_code, error.detail) from error


def _pool(device):
    # Only the approved mergerfs mounts can change device number on remount.
    if type(device) is not int or device <= 0 or os.major(device) != 0:
        return False
    key = f'0:{os.minor(device)}'
    return any(line.split()[2] == key and ' - fuse.mergerfs ' in line
               for line in Path('/proc/self/mountinfo').read_text().splitlines())


def _check_identities(pairs):
    """Allow one consistent device renumbering across both sides of the verified receipt."""
    if all(old == new for old, new, _ in pairs):
        return
    devices = set()
    for old, new, reason in pairs:
        if (not isinstance(old, list) or len(old) != 4 or len(new) != 4
                or any(type(n) is not int for n in old + new)
                or old[:2] != new[:2] or old[3] != new[3] or not old[3]):
            raise HTTPException(409, reason)
        devices.add((old[2], new[2]))
    if (len(devices) != 1 or len(pairs) < 2 or not _pool(pairs[0][1][2])
            or pairs[0][0][2] <= 0 or os.major(pairs[0][0][2]) != 0):
        raise HTTPException(409, 'The original and copy could not be matched to the same storage pool.')


class RemoveOriginal(BaseModel):
    model_config=ConfigDict(extra='forbid')
    confirmed:bool=False
    confirmation:str=Field(pattern=r'^[a-f0-9]{64}$')


class OriginalRemoval:
    def __init__(self,manager):
        self.manager=manager
        self.recheck=None
    def job(self,identifier):
        job=next((j for j in self.manager.records() if j['id']==identifier),None)
        if not job:raise HTTPException(404,'Konverteringen findes ikke.')
        if job.get('kind')=='library':raise HTTPException(409,'Library originals are always preserved')
        if job.get('kind')=='mux':raise HTTPException(409,'Begge mux-originaler bevares. Administrér originaltorrents hver for sig efter trackerens seedkrav.')
        if job['status']!='complete':raise HTTPException(409,'Konverteringen skal være færdig først.')
        return job
    async def preview(self,identifier):
        m=self.manager;job=self.job(identifier)
        if job.get('convertedRemoval',{}).get('status') in {'pending','removed'}:raise HTTPException(409,'Den konverterede kopi er slettet eller ved at blive slettet. Originalen bevares.')
        previous=job.get('originalRemoval',{})
        if previous.get('status') in {'pending','removed'}:
            return {k:v for k,v in previous.items() if k in {'status','message','phase','requestedAt','checkedAt','removedAt','remainingFiles','totalFiles'}}
        if not IDENTITY.fullmatch(job['hash']):raise HTTPException(409,'Originalens identitet mangler.')
        m.guard('/api/v2/torrents/delete',{'hashes':job['hash']})
        rows=await m.read('info',{})
        original=next((r for r in rows if r.get('hash')==job['hash']),None)
        if not original:raise HTTPException(409,'Originaltorrenten findes ikke i klienten. Ingen filer slettes.')
        if original.get('added_on')!=job['added']:
            raise HTTPException(409,'Originaltorrentens placering eller identitet er ændret. Ingen filer slettes.')
        fresh,root,videos,selected=await m.inspect(job['hash'])
        if (fresh.get('hash') != job['hash'] or fresh.get('added_on') != job['added']
                or fresh.get('save_path') != original.get('save_path')
                or fresh.get('content_path') != original.get('content_path')):
            raise HTTPException(409,'Originaltorrentens identitet er ændret. Ingen filer slettes.')
        if str(root)!=job['source']:raise HTTPException(409,'Originaltorrentens placering er ændret.')
        current={v['index']:v for v in videos}
        pairs=[]
        changed='En originalfil er ændret siden konverteringen.'
        for entry in job['files']:
            item=current.get(entry['index'])
            if not item or item['name'] != entry['name']:
                raise HTTPException(409,changed)
            pairs.append((entry['identity'], item['identity'], changed))
        m.storage.directory(selected['location'],selected['folder'],writable=True)
        entries=await m.read('files',{'hash':job['hash']})
        if not entries or len(entries)>20000:raise HTTPException(409,'Originaltorrentens filliste kunne ikke bekræftes.')
        selected_names = {f['name'] for f in job['files']}
        if any(Path(e['name']).suffix.lower() in VIDEO and e['name'] not in selected_names for e in entries):
            raise HTTPException(409,'Pakken indeholder andre videoer. Hele originaltorrenten bevares.')
        if not selected_names or any(f['index'] >= len(entries) or entries[f['index']]['name'] != f['name'] for f in job['files']):
            raise HTTPException(409,changed)
        files=[]
        for index, entry in enumerate(entries):
            path=file_path(root,entry['name']);identity=fingerprint(path)
            if entry.get('progress')!=1 or type(entry.get('size')) is not int or identity[0]!=entry['size']:raise HTTPException(409,'Originaltorrentens filer er ikke komplette og uændrede.')
            if entry['name'] in selected_names and current[index]['identity'] != identity:
                raise HTTPException(409,changed)
            files.append({'name':entry['name'],'path':str(path),'identity':identity})
        destination=Path(job['destination'])
        try:client_destination='/downloads/'+destination.relative_to(m.storage.downloads).as_posix()
        except ValueError:raise HTTPException(409,'Den konverterede placering er ikke godkendt.') from None
        location=m.storage.describe(client_destination)
        if location is None:raise HTTPException(409,'Den konverterede placering er ikke godkendt.')
        _,approved=m.storage.directory(location['location'],location['folder'])
        if approved!=destination:raise HTTPException(409,'Den konverterede placering er ændret.')
        receipt_path=file_path(destination,'.mediaseed-converted.json')
        receipt=json.loads(receipt_path.read_text())
        if receipt.get('id')!=identifier or receipt.get('verified') is not True:raise HTTPException(409,'Konverteringens kvittering kunne ikke bekræftes.')
        expected=[output_name(entry) for entry in job['files']]
        # Older in-place uploads updated identities and job outputs but left the
        # original generated name in the list. Only accept that precise rename.
        legacy = False
        if len(expected)==1 and job.get('previousDestinations') and job.get('releaseTag'):
            prior=converted_path(job['files'][0]['name'],job['bitrate'],job['releaseTag'])
            legacy=(receipt.get('files')==[prior] and prior!=expected[0]
                    and job['previousDestinations'][-1]==str(destination.with_name(Path(prior).stem))
                    and expected[0]==destination.name+'.mkv'
                    and not os.path.lexists(destination/prior))
        if (receipt.get('files') != expected and not legacy) or set(receipt.get('identities',{}))!=set(expected):
            raise HTTPException(409,'Konverteringens kvittering kunne ikke bekræftes.')
        outputs={}
        recheck=None
        for entry in job['files']:
            name=output_name(entry);path=file_path(destination,name);identity=fingerprint(path)
            recorded=receipt['identities'][name]
            if (self.recheck and len(expected)==1 and isinstance(recorded,list) and len(recorded)==4
                    and recorded[1]!=identity[1] and type(recorded[1]) is int):
                # Defer only the timestamp check to full piece verification.
                # Device, size and inode still have to pass the normal checks.
                recheck=(path,recorded)
                recorded=[recorded[0],identity[1],*recorded[2:]]
            pairs.append((recorded, identity, 'Den konverterede video er ændret eller mangler.'))
            if not identity[0] or any(f['identity'][2:] == identity[2:] for f in files):
                raise HTTPException(409,'Den konverterede video er ændret eller mangler.')
            outputs[str(path)]=identity
        _check_identities(pairs)
        client_root=Path(original['save_path'])
        client_content=Path(original.get('content_path') or client_root/Path(entries[0]['name']).parts[0])
        if not client_content.is_relative_to(client_root):raise HTTPException(409,'Originaltorrentens filplacering kunne ikke bekræftes.')
        source_content=file_path(root,client_content.relative_to(client_root).as_posix())
        if any(not Path(f['path']).is_relative_to(source_content) for f in files):
            raise HTTPException(409,'Originaltorrentens filplacering kunne ikke bekræftes.')
        if destination==source_content or destination.is_relative_to(source_content):raise HTTPException(409,'Den konverterede kopi ligger i originaltorrentens mappe.')
        for row in rows:
            if row.get('hash')==job['hash']:continue
            content=row.get('content_path')
            if not isinstance(content,str) or not content.startswith('/'):raise HTTPException(409,'Andre torrents placeringer kunne ikke kontrolleres.')
            other=Path(content)
            if (other==client_content or other.is_relative_to(client_content) or client_content.is_relative_to(other)
                    or any(client_root/Path(f['name'])==other or (client_root/Path(f['name'])).is_relative_to(other) for f in files)):
                raise HTTPException(409,'En anden torrent bruger originalens filer eller mappe. Ingen filer slettes.')
        seed = seed_check(m.cleanup, fresh)
        if recheck:
            progress=self.recheck.check(job,*recheck,receipt)
            if progress:return progress
        snapshot={'conversion':identifier,'hash':job['hash'],'added':job['added'],'source':str(root),'files':files,'outputs':outputs,'target':seed['target'],'rule':seed['rule'],'receipt':fingerprint(receipt_path)}
        token=hashlib.sha256(json.dumps(snapshot,sort_keys=True).encode()).hexdigest()
        return {'status':'ready','seed':seed,'confirmation':token,'name':original.get('name',job['name']),'sourceFolder':str(source_content),'deleteBytes':sum(f['identity'][0] for f in files),'fileCount':len(files),'files':[f['name'] for f in files[:30]],'convertedFolder':str(destination),'snapshot':snapshot,'storage':selected}
    async def stop_original(self,job):
        m=self.manager
        async def observed():
            rows=await m.read('info',{'hashes':job['hash'],'limit':1})
            original=next((r for r in rows if r.get('hash')==job['hash']),None)
            if not original or original.get('added_on')!=job['added']:
                raise HTTPException(409,'Originaltorrentens identitet er ændret. Ingen filer slettes.')
            seed_check(m.cleanup, original)
            return original.get('state') in {'stoppedUP','pausedUP'}
        if await observed():return
        try:
            response=await m.qbit('/api/v2/torrents/stop','POST',{'hashes':job['hash']})
            if response.status_code not in {200,204}:raise ValueError('Stop rejected')
        except Exception:
            raise HTTPException(503,'Originalens seeding kunne ikke stoppes sikkert. Ingen sletning er bestilt. Opdater status og prøv igen.') from None
        for attempt in range(20):
            if await observed():return
            if attempt<19:await asyncio.sleep(.25)
        raise HTTPException(409,'Afventer at originalens seeding stopper. Ingen sletning er bestilt. Opdater status og prøv igen.')

    async def remove(self,identifier,body):
        if body.confirmed is not True:raise HTTPException(422,'Bekræft at originaltorrenten og dens filer skal slettes.')
        m=self.manager
        async with m.lock,m.cleanup.lock:
            plan=await self.preview(identifier)
            if plan['status'] in {'pending','removed'}:return plan
            if plan['status']!='ready':raise HTTPException(409,'The converted video is still being checked.')
            if body.confirmation!=plan['confirmation']:raise HTTPException(409,'Filer eller torrentoplysninger er ændret. Åbn gennemgangen igen før sletning.')
            job=self.job(identifier)
            await self.stop_original(job)
            # Stopping is asynchronous. Recheck original files and the verified converted copy before deletion.
            plan=await self.preview(identifier)
            if plan.get('confirmation')!=body.confirmation:
                raise HTTPException(409,'Filer eller torrentoplysninger er ændret efter stop. Ingen filer slettes. Åbn gennemgangen igen.')
            snapshot=plan['snapshot'];root=Path(snapshot['source']);stat=root.stat()
            job['originalRemoval']={'status':'pending','message':'Originalens seeding er stoppet. Fjernelse bestilt; venter på bekræftelse fra torrentklienten.','requestedAt':time.time(),'snapshot':snapshot,'storage':plan['storage'],'rootIdentity':[stat.st_dev,stat.st_ino]}
            m.save(job)
            try:
                response=await m.qbit('/api/v2/torrents/delete','POST',{'hashes':job['hash'],'deleteFiles':'true'})
                if response.status_code not in {200,204}:raise HTTPException(503,'Torrentklienten kunne ikke bekræfte sletningen. Kontrollér status før et nyt forsøg.')
            except SeedBlocked:
                job.pop('originalRemoval')
                m.save(job)
                raise
            except Exception:
                # Delivery may have succeeded. Preserve intent and reconcile; never repeat blindly.
                raise HTTPException(503,'Sletningen kunne ikke bekræftes. Opdater status; der sendes ikke automatisk et nyt slettekald.') from None
            m.cleanup.forget(job['hash'])
            return {'status':'pending','message':job['originalRemoval']['message']}
    async def refresh(self,identifier=None):
        m=self.manager
        async with m.lock:
            pending=[j for j in m.records() if j.get('originalRemoval',{}).get('status')=='pending' and (identifier is None or j['id']==identifier)]
            if not pending:return
            for job in pending:
                value=job['originalRemoval']
                rows=await m.read('info',{'hashes':job['hash'],'limit':1})
                present=any(r.get('hash')==job['hash'] for r in rows)
                value.update(checkedAt=time.time(),totalFiles=len(value['snapshot']['files']))
                if present:
                    value.update(phase='client',message='Venter på at torrentklienten fjerner originaltorrenten. Ingen ny sletteanmodning sendes.')
                    m.save(job);continue
                try:
                    _,root=m.storage.directory(value['storage']['location'],value['storage']['folder'])
                    stat=root.stat()
                    if [stat.st_dev,stat.st_ino]!=value['rootIdentity']:
                        raise ValueError('Storage changed')
                    remaining=0
                    for entry in value['snapshot']['files']:
                        try:Path(entry['path']).lstat()
                        except FileNotFoundError:continue
                        remaining+=1
                except (OSError,HTTPException,ValueError):
                    value.update(phase='storage',message='Torrenten er fjernet fra klienten, men lageret kan ikke bekræftes. Filernes sletning er endnu ikke verificeret.')
                    m.save(job);continue
                value['remainingFiles']=remaining
                if remaining:
                    value.update(phase='files',message=f'Torrenten er fjernet fra klienten. Afventer sletning af {remaining} af {value["totalFiles"]} originalfiler.')
                else:
                    value.update(status='removed',phase='complete',removedAt=time.time(),message='Originaltorrenten og dens filer er fjernet. Den konverterede kopi er bevaret.')
                m.save(job)
