import asyncio,json
from pathlib import Path
import httpx,pytest
from fastapi import HTTPException
from mediaseed.conversion import fingerprint,atomic
from mediaseed.conversion_naming import output_name
from mediaseed.conversion_originals import OriginalRemoval,RemoveOriginal
from test_conversion import setup,choice,result


async def prepared(fixture):
 m,root,queue,row,calls,database=fixture
 await m.create(choice());job,out=result(m,queue);await m.tick();job=m.records()[0]
 video=Path(job['destination'])/output_name(job['files'][0]);nfo=video.with_suffix('.nfo');nfo.write_bytes(b'Synthetic NFO')
 seed={'status':'seeding','hash':'b'*40,'savePath':'/downloads','files':[]}
 for path in [video,nfo]:
  stat=path.stat();seed['files'].append({'path':str(path),'size':stat.st_size,'mtime':stat.st_mtime_ns,'inode':stat.st_ino,'device':stat.st_dev})
 with database() as db:
  db.execute('CREATE TABLE uploader_seeding(job TEXT PRIMARY KEY,document TEXT)');db.execute('INSERT INTO uploader_seeding VALUES(?,?)',('c'*24,json.dumps(seed)))
 row.update(content_path='/downloads/Release',seeding_time=180000,ratio=0.1,uploaded=100,downloaded=1000)
 m.cleanup.credit=None
 m.cleanup.records.return_value=[]
 seeded={'hash':seed['hash'],'name':'Converted','save_path':'/downloads','content_path':'/downloads/'+video.parent.relative_to(root).as_posix(),'state':'stalledUP','progress':1}
 state={'rows':[row,seeded],'deleteCalls':[],'deleteFails':False,'filesProgress':1,'stopCalls':[],'stopFails':False,'stopAccepted':True}
 async def qbit(path,method='GET',payload=None,files=None):
  if method=='POST' and path.endswith('/stop'):
   assert payload=={'hashes':row['hash']}
   state['stopCalls'].append(payload)
   if state['stopFails']:raise HTTPException(503,'Synthetic stop failure')
   if state['stopAccepted']:row['state']='stoppedUP'
   if state.get('afterStop'):state['afterStop']()
   return httpx.Response(200)
  if method=='POST':
   assert row['state'] in {'stoppedUP','pausedUP'}
   assert path.endswith('/delete') and payload=={'hashes':row['hash'],'deleteFiles':'true'}
   state['deleteCalls'].append(payload)
   if state['deleteFails']:raise HTTPException(503,'Synthetic lost response')
   return httpx.Response(200,text='Ok.')
  if path.endswith('/info'):return httpx.Response(200,json=[r for r in state['rows'] if not payload.get('hashes') or r['hash']==payload['hashes']])
  if payload.get('hash')==seed['hash']:return httpx.Response(200,json=[{'name':p.relative_to(root).as_posix(),'progress':state['filesProgress']} for p in [video,nfo]])
  return httpx.Response(200,json=[{'name':'Release/Film.mkv','size':1000,'progress':1},{'name':'Release/Film.da.srt','size':len(b'subtitle original'),'progress':1}])
 m.qbit=qbit
 return m,root,job,video,seed,state,OriginalRemoval(m)


def test_explicit_remove_deletes_only_original_then_reconciles_without_repeat(setup):
 async def run():
  m,root,job,video,seed,state,remove=await prepared(setup);identity=fingerprint(video)
  plan=await remove.preview(job['id']);assert plan['fileCount']==2 and plan['deleteBytes']>1000
  assert not state['deleteCalls']
  body=RemoveOriginal(confirmed=True,confirmation=plan['confirmation'])
  assert (await remove.remove(job['id'],body))['status']=='pending'
  assert len(state['stopCalls'])==len(state['deleteCalls'])==1 and fingerprint(video)==identity
  assert (await remove.remove(job['id'],body))['status']=='pending' and len(state['deleteCalls'])==1
  state['rows']=state['rows'][1:];await remove.refresh();assert m.records()[0]['originalRemoval']['status']=='pending'
  (root/'Release/Film.mkv').unlink();(root/'Release/Film.da.srt').unlink();await remove.refresh()
  assert m.public(m.records()[0])['originalsRetained'] is False
  assert (await remove.preview(job['id']))['status']=='removed' and fingerprint(video)==identity
 asyncio.run(run())


@pytest.mark.parametrize('problem',['not-confirmed','stale-plan','output-changed','source-changed','reimport','shared','active-conversion'])
def test_removal_rejects_unsafe_or_stale_state_without_writes(setup,problem):
 async def run():
  m,root,job,video,seed,state,remove=await prepared(setup);plan=await remove.preview(job['id'])
  if problem=='output-changed':video.write_bytes(b'changed')
  elif problem=='source-changed':(root/'Release/Film.mkv').write_bytes(b'changed')
  elif problem=='reimport':state['rows'][0]['added_on']=999
  elif problem=='shared':state['rows'].append({'hash':'d'*40,'content_path':'/downloads/Release'})
  elif problem=='active-conversion':m.save({**job,'id':'f'*32,'created':job['created']+1,'status':'encoding'})
  confirmation='0'*64 if problem=='stale-plan' else plan['confirmation']
  with pytest.raises(HTTPException):await remove.remove(job['id'],RemoveOriginal(confirmed=problem!='not-confirmed',confirmation=confirmation))
  assert not state['deleteCalls'] and (root/'Release/Film.mkv').exists()
 asyncio.run(run())


def test_uncertain_delete_is_persisted_and_never_replayed_automatically(setup):
 async def run():
  m,root,job,video,seed,state,remove=await prepared(setup);plan=await remove.preview(job['id']);state['deleteFails']=True
  body=RemoveOriginal(confirmed=True,confirmation=plan['confirmation'])
  with pytest.raises(HTTPException):await remove.remove(job['id'],body)
  assert m.records()[0]['originalRemoval']['status']=='pending'
  assert (await remove.remove(job['id'],body))['status']=='pending' and len(state['deleteCalls'])==1
 asyncio.run(run())


def test_removal_routes_require_auth_csrf_and_write_role_and_hide_snapshot(tmp_path,monkeypatch):
 from fastapi.testclient import TestClient
 from mediaseed.app import create_app
 from test_uploader import login
 app=create_app(tmp_path,'http://testserver');path='/api/conversions/'+'a'*32+'/original';body={'confirmed':True,'confirmation':'b'*64};writes=[]
 async def preview(_):return {'status':'ready','snapshot':{'private':'internal'},'storage':{'private':'internal'},'fileCount':1}
 async def remove(identifier,choice):writes.append(identifier);return {'status':'pending'}
 monkeypatch.setattr(app.state.conversion_originals,'preview',preview);monkeypatch.setattr(app.state.conversion_originals,'remove',remove)
 with TestClient(app) as c:
  assert c.get(path).status_code==401 and c.post(path+'/remove',json=body).status_code==401
  csrf=login(c);assert c.post(path+'/remove',json=body).status_code==403 and not writes
  c.headers['X-MediaSeed-CSRF']=csrf
  assert c.get(path).json()=={'status':'ready','fileCount':1}
  assert c.post(path+'/remove',json=body).status_code==202 and len(writes)==1
  route=next(r for r in app.routes if getattr(r,'path',None)==path.replace('a'*32,'{identifier}'))
  app.dependency_overrides[route.dependant.dependencies[0].call]=lambda:{'role':'viewer'}
  assert c.get(path).status_code==403 and c.post(path+'/remove',json=body).status_code==403
  assert len(writes)==1


@pytest.mark.parametrize('hours,ratio', [(50, 0), (0, 1)])
def test_verified_copy_without_upload_can_be_kept_when_goal_met(setup, hours, ratio):
 async def run():
  m,root,job,video,seed,state,remove=await prepared(setup)
  with m.database() as db:
   db.execute('DELETE FROM uploader_seeding')
  state['rows'].pop()
  state['rows'][0].update(seeding_time=hours*3600,ratio=ratio,uploaded=ratio*1000)
  plan=await remove.preview(job['id'])
  assert plan['seed']['seconds']==hours*3600 and plan['seed']['ratio']==ratio
  await remove.remove(job['id'],RemoveOriginal(confirmed=True,confirmation=plan['confirmation']))
  assert len(state['deleteCalls'])==1 and video.exists()
 asyncio.run(run())


@pytest.mark.parametrize('problem',['early','missing','stale','wrong-import','discount','higher-target','bad-counter','both','wrong-tag','wrong-time','unknown-time'])
def test_seed_guard_covers_preview_and_downloads_even_on_batch_delete(setup,problem):
 from unittest.mock import Mock
 from mediaseed.conversion_originals import guard_original_delete,SeedBlocked
 async def run():
  m,root,job,video,seed,state,remove=await prepared(setup)
  row=state['rows'][0]
  row.update(seeding_time=179999,ratio=2,uploaded=2000)
  ledger=m.cleanup.credit=Mock()
  ledger.load.return_value={'added_on':123,'seed_clock':{'seconds':179999}}
  observed={'credited_ratio':.99,'ratio_limit':1,'seeding_time':179999}
  ledger.observe.return_value=observed
  if problem=='early':row.update(ratio=.99,uploaded=990)
  if problem=='missing':row.pop('seeding_time')
  if problem=='unknown-time':observed.update(seeding_time=float('nan'))
  if problem=='stale':observed.update(credited_ratio=2,last_credited_ratio=2,credit_observation_stale=True)
  if problem=='wrong-import':
   ledger.load.return_value['added_on']=124
   observed.update(credited_ratio=2)
  if problem=='higher-target':observed.update(credited_ratio=1.5,ratio_limit=2)
  if problem=='bad-counter':
   observed.update(credited_ratio=2)
   row['downloaded']=-1
  if problem in ('both','wrong-tag','wrong-time'):
   observed.update(credited_ratio=1)
   rule=dict(hashes=[job['hash']],added_on=123,mode='both',ratio=1,hours=50,status='active')
   if problem=='wrong-tag':rule.update(tag='other',mode='either')
   if problem=='wrong-time':rule.update(added_on=124,mode='either')
   m.cleanup.records.return_value=[rule]
  with pytest.raises(HTTPException) as error:await remove.preview(job['id'])
  assert error.value.status_code==409
  m.save({**job,'hidden':True})
  for hashes in (job['hash'],seed['hash']+'|'+job['hash'].upper(),'all'):
   with pytest.raises(SeedBlocked):await guard_original_delete(m,{'hashes':hashes,'deleteFiles':'true'})
  await guard_original_delete(m,{'hashes':seed['hash'],'deleteFiles':'true'})
  assert not state['deleteCalls'] and not state['stopCalls']
 asyncio.run(run())


def test_independent_saved_and_current_clocks_required_on_upload_regression(setup):
 from unittest.mock import Mock
 async def run():
  m,root,job,video,seed,state,remove=await prepared(setup)
  ledger=m.cleanup.credit=Mock()
  ledger.load.return_value={'added_on':123,'seed_clock':{'seconds':180001}}
  ledger.observe.return_value={'credit_observation_stale':True,'last_credited_ratio':2,'ratio_limit':1}
  plan=await remove.preview(job['id'])
  assert plan['seed']['seconds']==180000 and plan['seed']['ratio'] is None
  state['rows'][0]['seeding_time']=179999
  with pytest.raises(HTTPException):await remove.preview(job['id'])
 asyncio.run(run())


@pytest.mark.parametrize('change',['rule','after-stop','before-stop'])
def test_seed_requirements_rechecked_at_confirmation_and_stop(setup,change):
 async def run():
  m,root,job,video,seed,state,remove=await prepared(setup)
  plan=await remove.preview(job['id'])
  if change=='after-stop':state['afterStop']=lambda:state['rows'][0].update(seeding_time=1)
  elif change=='before-stop':state['rows'][0]['seeding_time']=1
  else:m.cleanup.records.return_value=[dict(hashes=[job['hash']],added_on=123,mode='time',ratio=1,hours=49,status='active')]
  with pytest.raises(HTTPException):
   await remove.remove(job['id'],RemoveOriginal(confirmed=True,confirmation=plan['confirmation']))
  assert not state['deleteCalls'] and bool(state['stopCalls'])==(change=='after-stop')
 asyncio.run(run())


@pytest.mark.parametrize('change',['remount','mixed','inode','timestamp','local'])
def test_remount_requires_consistent_pair_and_same_metadata(setup,monkeypatch,change):
 async def run():
  m,root,job,video,seed,state,remove=await prepared(setup)
  monkeypatch.setattr('mediaseed.conversion_originals._pool',lambda dev:change!='local')
  old=job['files'][0]['identity']
  old[2]=70 if old[2]!=70 else 69
  if change=='inode':old[3]+=1
  if change=='timestamp':old[1]+=1
  m.save(job)
  path=Path(job['destination'])/'.mediaseed-converted.json'
  receipt=json.loads(path.read_text())
  receipt['identities'][output_name(job['files'][0])][2]=71 if change=='mixed' else old[2]
  path.write_text(json.dumps(receipt))
  if change=='remount':assert (await remove.preview(job['id']))['status']=='ready'
  else:
   with pytest.raises(HTTPException):await remove.preview(job['id'])
  assert not state['stopCalls'] and not state['deleteCalls']
 asyncio.run(run())


def test_automatic_cleanup_skips_only_protected_original(setup):
 from mediaseed.cleanup import CleanupManager
 from mediaseed.conversion_originals import guard_original_delete
 async def run():
  m,root,job,video,seed,state,remove=await prepared(setup)
  deleted=[]
  async def client(path,method='GET',payload=None):
   if path.endswith('/delete'):
    await guard_original_delete(m,payload)
    deleted.append(payload['hashes'])
    return httpx.Response(200)
   if path.endswith('/info'):return httpx.Response(200,json=[r for r in state['rows'] if r['hash'] in payload['hashes'].split('|')])
   return await m.qbit(path,method,payload)
  m.cleanup=CleanupManager(m.database,client,None)
  for row in state['rows']:
   row.update(added_on=123,seeding_time=3601,ratio=.1,uploaded=100,downloaded=1000,num_leechs=0,upspeed=0)
   m.cleanup.save(dict(id=row['hash'],hashes=[row['hash']],added_on=123,status='active',mode='time',hours=1,ratio=1,delete_files=True))
  await m.cleanup.tick()
  assert deleted==[seed['hash']] and m.cleanup.public(job['hash'])['status']=='active'
  state['rows'][0].update(seeding_time=180000)
  await m.cleanup.tick()
  assert deleted==[seed['hash'],job['hash']]
 asyncio.run(run())


def test_downloads_early_confirmation_cannot_override_converted_original(tmp_path):
 from fastapi.testclient import TestClient
 from mediaseed.app import create_app
 from test_app import sign_in
 row=dict(hash='a'*40,added_on=123,progress=1,state='uploading',ratio=.1,uploaded=100,downloaded=1000,seeding_time=179999)
 deletes=[]
 def client(request):
  if request.url.path.endswith('/info'):return httpx.Response(200,json=[row])
  if request.url.path.endswith('/delete'):deletes.append(request)
  return httpx.Response(200,text='Ok.')
 app=create_app(tmp_path,'http://testserver',qbit_password='synthetic',transport=httpx.MockTransport(client))
 with TestClient(app) as c:
  sign_in(c)
  job=dict(id='c'*32,created=123,status='complete',hash=row['hash'],added=123)
  body=dict(torrent_hash=row['hash'],confirm_early=True,delete_files=True)
  for converted in (job,dict(job,kind='mux',hash='b'*40,donor={'hash':row['hash']}),dict(job,kind='library',hash='b'*40,sourceHashes=[row['hash']])):
   app.state.conversions.save(converted)
   assert c.post('/api/torrents/remove',json=body).status_code==409
   assert not deletes
  row.update(seeding_time=180000)
  assert c.post('/api/torrents/remove',json=body).status_code==200
  assert len(deletes)==1


@pytest.mark.parametrize('scenario', ['match','changed','wrong-proof','wrong-torrent','wrong-list','wrong-inode','no-hours','fresh-list'])
def test_legacy_upload_recheck_keeps_all_guards(setup, scenario):
 import os
 from mediaseed.conversion_naming import converted_path
 from mediaseed.conversion_recheck import UploadRecheck
 from mediaseed.upload_engine.upload_helper import make_torrent
 from mediaseed.cleanup import source_hashes
 async def run():
  m,root,job,video,seed,state,remove=await prepared(setup)
  dest=Path(job['destination'])
  entry=job['files'][0]
  prior=converted_path(entry['name'],job['bitrate'],job['releaseTag'])
  job['previousDestinations']=[str(dest.with_name(Path(prior).stem))]
  new=dest/(dest.name+'.mkv')
  video.rename(new)
  nfo=new.with_suffix('.nfo')
  video.with_suffix('.nfo').rename(nfo)
  entry['output']=new.name
  m.save(job)
  receipt=dest/'.mediaseed-converted.json'
  original=json.loads(receipt.read_text())
  old=fingerprint(new)
  original.update(files=[prior],identities={new.name:list(old)})
  if scenario=='wrong-list':original['files']=['Other.mkv']
  if scenario=='fresh-list':original['files']=[new.name]
  if scenario=='wrong-inode':original['identities'][new.name][3]+=1
  atomic(receipt,original)
  for f,path in zip(seed['files'],[new,nfo]):f['path']=str(path)
  upload='c'*24
  data=root.parent/'data'
  store=data/'uploader-seeding';store.mkdir(parents=True)
  torrent=make_torrent([(new,new.name),(nfo,nfo.name)],dest.name,'https://tracker.invalid/announce')
  (store/(upload+'.torrent')).write_bytes(torrent)
  seed['hash']=source_hashes(content=torrent)[0] if scenario!='wrong-torrent' else 'f'*40
  proof={'id':job['id'] if scenario!='wrong-proof' else 'a'*32,'originalFile':entry['name']}
  with m.database() as db:
   db.execute('UPDATE uploader_seeding SET document=?',(json.dumps(seed),))
   db.execute('CREATE TABLE upload_jobs(id TEXT,state TEXT,result TEXT)')
   db.execute('INSERT INTO upload_jobs VALUES(?,?,?)',(upload,'done',json.dumps({'mediaMode':'in_place','conversionProof':proof})))
  if scenario=='changed':new.write_bytes(b'z'*old[0])
  if scenario=='no-hours':state['rows'][0].update(seeding_time=0)
  os.utime(new,ns=(old[1],old[1]+1000000))
  remove.recheck=UploadRecheck(data,m.database,m.database)
  if scenario in ('match','changed','fresh-list'):
   result=await remove.preview(job['id'])
   assert result['status']=='checking' and 'confirmation' not in result
   task=remove.recheck.pending[job['id']][0]
   assert (await remove.preview(job['id']))['status']=='checking'
   assert remove.recheck.pending[job['id']][0] is task
   await task
  if scenario in ('match','fresh-list'):
   remove.recheck=UploadRecheck(data,m.database,m.database)
   plan=await remove.preview(job['id'])
   assert plan['status']=='ready'
   new.write_bytes(b'w'*old[0])
   os.utime(new,ns=(old[1],old[1]+1000000))
   with pytest.raises(HTTPException):await remove.remove(job['id'],RemoveOriginal(confirmed=True,confirmation=plan['confirmation']))
   await remove.recheck.pending[job['id']][0]
  with pytest.raises(HTTPException) as err:await remove.preview(job['id'])
  assert err.value.status_code==409 and not state['deleteCalls'] and not state['stopCalls']
  assert not remove.recheck.pending
 asyncio.run(run())
