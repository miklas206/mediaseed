import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from mediaseed.conversion_copies import CopyRemoval
from mediaseed.conversion_originals import RemoveOriginal
from test_conversion import setup
from test_conversion_originals import prepared


async def copy_setup(fixture):
    manager, root, job, video, seed, state, original = await prepared(fixture)
    state['rows'] = state['rows'][:1]
    with manager.database() as db:
        db.execute('CREATE TABLE upload_jobs(id TEXT,state TEXT)')
    bridge = SimpleNamespace(lock=asyncio.Lock(), native=SimpleNamespace(database=manager.database))
    return manager, root, job, video, state, CopyRemoval(manager, bridge), original


def test_remove_only_confirmed_copy_preserves_original_metadata_and_is_idempotent(setup):
    async def run():
        m, root, job, video, state, removal, original = await copy_setup(setup)
        plan = await removal.preview(job['id'])
        assert plan['fileCount'] >= 3 and not plan['originalRemoved']
        body = RemoveOriginal(confirmed=True, confirmation=plan['confirmation'])
        result = await removal.remove(job['id'], body)
        assert result['status'] == 'removed' and not Path(job['destination']).exists()
        assert (root/'Release/Film.mkv').exists() and (root/'Release/Film.da.srt').exists()
        assert not state['stopCalls'] and not state['deleteCalls']
        saved = m.records()[0]
        assert saved['name'] == job['name'] and saved['files'] == job['files']
        assert m.public(saved)['convertedRemoval']['status'] == 'removed'
        assert await removal.remove(job['id'], body) == result
        with pytest.raises(HTTPException):await original.preview(job['id'])
    asyncio.run(run())


@pytest.mark.parametrize('problem', ['unconfirmed','stale','changed','receipt','symlink','torrent','source','other-copy','seeding-queued','upload-queued','original-pending'])
def test_copy_removal_rejects_unsafe_state(setup, problem):
    async def run():
        m, root, job, video, state, removal, _ = await copy_setup(setup)
        plan = await removal.preview(job['id'])
        if problem == 'changed':video.write_bytes(b'changed')
        if problem == 'receipt':(Path(job['destination'])/'.mediaseed-converted.json').write_text('{}')
        if problem == 'symlink':(Path(job['destination'])/'outside').symlink_to(root/'Release',target_is_directory=True)
        if problem == 'torrent':state['rows'].append({'hash':'e'*40,'content_path':'/downloads/'+video.relative_to(root).as_posix()})
        if problem == 'source':job['source']=job['destination'];job['files'][0]['name']=video.name;m.save(job)
        if problem == 'other-copy':m.save({**job,'id':'e'*32})
        if problem == 'seeding-queued':
            with m.database() as db:
                row=json.loads(db.execute('SELECT document FROM uploader_seeding').fetchone()[0]);row['status']='queued'
                db.execute('UPDATE uploader_seeding SET document=?',(json.dumps(row),))
        if problem == 'upload-queued':
            with m.database() as db:db.execute("INSERT INTO upload_jobs VALUES('test','queued')")
        if problem == 'original-pending':job['originalRemoval']={'status':'pending'};m.save(job)
        body = RemoveOriginal(confirmed=problem!='unconfirmed', confirmation='0'*64 if problem=='stale' else plan['confirmation'])
        with pytest.raises(HTTPException):await removal.remove(job['id'],body)
        assert video.exists() and (root/'Release/Film.mkv').exists()
        assert not state['deleteCalls'] and not state['stopCalls']
    asyncio.run(run())


def test_original_already_removed_is_explicit_in_plan(setup):
    async def run():
        m, root, job, video, state, removal, _ = await copy_setup(setup)
        job['originalRemoval']={'status':'removed'};m.save(job)
        plan=await removal.preview(job['id']);assert plan['originalRemoved'] is True
        await removal.remove(job['id'],RemoveOriginal(confirmed=True,confirmation=plan['confirmation']))
        assert not video.exists()
    asyncio.run(run())


def test_partial_delete_can_resume_after_restart_without_deleting_changed_files(setup,monkeypatch):
    async def run():
        m, root, job, video, state, removal, _ = await copy_setup(setup)
        plan=await removal.preview(job['id']);body=RemoveOriginal(confirmed=True,confirmation=plan['confirmation'])
        erase=removal.erase
        def interrupted(snapshot):
            video.unlink();raise OSError('synthetic interruption')
        monkeypatch.setattr(removal,'erase',interrupted)
        with pytest.raises(HTTPException):await removal.remove(job['id'],body)
        assert m.records()[0]['convertedRemoval']['status']=='pending'
        m.clear_history();assert m.visible_records()
        restarted=CopyRemoval(m,removal.bridge)
        retry=await restarted.preview(job['id']);assert retry['resuming'] and retry['fileCount']<plan['fileCount']
        assert retry['confirmation']==plan['confirmation']
        await restarted.remove(job['id'],body)
        assert not Path(job['destination']).exists() and (root/'Release/Film.mkv').exists()
    asyncio.run(run())


def test_new_unconfirmed_file_is_never_deleted_on_retry(setup,monkeypatch):
    async def run():
        m, root, job, video, state, removal, _ = await copy_setup(setup)
        plan=await removal.preview(job['id'])
        extra=Path(job['destination'])/'new-file.txt'
        def interrupted(snapshot):extra.write_text('preserve');raise OSError('synthetic interruption')
        monkeypatch.setattr(removal,'erase',interrupted)
        with pytest.raises(HTTPException):await removal.remove(job['id'],RemoveOriginal(confirmed=True,confirmation=plan['confirmation']))
        with pytest.raises(HTTPException):await removal.preview(job['id'])
        assert extra.read_text()=='preserve' and video.exists()
    asyncio.run(run())


def test_copy_routes_require_auth_csrf_write_role_and_hide_snapshot(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from mediaseed.app import create_app
    from test_uploader import login
    app=create_app(tmp_path,'http://testserver');path='/api/conversions/'+'a'*32+'/copy';writes=[]
    async def preview(self,identifier):return {'status':'ready','fileCount':1,'snapshot':{'internal':True}}
    async def remove(self,identifier,body):writes.append(identifier);return {'status':'removed'}
    monkeypatch.setattr(CopyRemoval,'status',preview);monkeypatch.setattr(CopyRemoval,'remove',remove)
    body={'confirmed':True,'confirmation':'b'*64}
    with TestClient(app) as client:
        assert client.get(path).status_code==401 and client.post(path+'/remove',json=body).status_code==401
        csrf=login(client)
        assert client.post(path+'/remove',json=body).status_code==403 and not writes
        client.headers['X-MediaSeed-CSRF']=csrf
        assert client.get(path).json()=={'status':'ready','fileCount':1}
        assert client.post(path+'/remove',json=body).status_code==200 and len(writes)==1
        route=next(r for r in app.routes if getattr(r,'path',None)==path.replace('a'*32,'{identifier}'))
        app.dependency_overrides[route.dependant.dependencies[0].call]=lambda:{'role':'viewer'}
        assert client.get(path).status_code==403 and client.post(path+'/remove',json=body).status_code==403
        assert len(writes)==1


def test_mux_donor_using_copy_blocks_deletion(setup):
    async def run():
        m,root,job,video,state,removal,_=await copy_setup(setup)
        other={**job,'id':'f'*32,'kind':'mux','destination':str(root/'another-copy'),
               'donor':{'source':str(video.parent),'files':[{'name':video.name}]}}
        m.save(other)
        with pytest.raises(HTTPException):await removal.preview(job['id'])
        assert video.exists()
    asyncio.run(run())


async def seeded_copy(fixture):
    import httpx
    m,root,job,video,state,removal,original=await copy_setup(fixture)
    row={'hash':'b'*40,'added_on':777,'name':'Converted synthetic movie','content_path':'/downloads/'+Path(job['destination']).relative_to(root).as_posix(),
         'save_path':'/downloads','progress':1,'state':'stalledUP'}
    state['rows'].append(row);state.update(copyStops=[],copyDeletes=[],removeImmediately=True,copyStopAccepted=True,copyStopFails=False,copyDeleteFails=False)
    previous=m.qbit
    async def qbit(path,method='GET',payload=None,files=None):
        if method=='POST' and payload.get('hashes')==row['hash']:
            if path.endswith('/stop'):
                state['copyStops'].append(payload)
                if state['copyStopFails']:raise OSError('synthetic stop failure')
                if state['copyStopAccepted']:row['state']='stoppedUP'
                if state.get('afterCopyStop'):state['afterCopyStop']()
            elif path.endswith('/delete'):
                assert row['state'] in {'stoppedUP','pausedUP'}
                assert payload['deleteFiles']=='false'
                state['copyDeletes'].append(payload)
                if state['removeImmediately']:state['rows'].remove(row)
                if state['copyDeleteFails']:raise OSError('synthetic uncertain delivery')
            else:raise AssertionError(path)
            return httpx.Response(200)
        if path.endswith('/files') and payload.get('hash')==row['hash']:
            return httpx.Response(200,json=state.get('copyFiles',[{'name':video.relative_to(root).as_posix(),'progress':1,'size':video.stat().st_size}]))
        return await previous(path,method,payload,files)
    m.qbit=qbit
    return m,root,job,video,state,removal,row


def test_confirmed_seeding_copy_stops_only_converted_torrent_then_deletes(setup):
    async def run():
        m,root,job,video,state,removal,row=await seeded_copy(setup)
        plan=await removal.preview(job['id']);assert plan['torrents']==[{'hash':row['hash'],'name':row['name']}]
        assert not state['copyStops'] and not state['copyDeletes']
        result=await removal.remove(job['id'],RemoveOriginal(confirmed=True,confirmation=plan['confirmation']))
        assert result['status']=='removed' and not video.exists()
        assert len(state['copyStops'])==len(state['copyDeletes'])==1
        assert not state['stopCalls'] and not state['deleteCalls']
        assert (root/'Release/Film.mkv').exists() and state['rows'][0]['state']=='uploading'
    asyncio.run(run())


@pytest.mark.parametrize('problem',['stop-fails','stop-not-confirmed','reimport','file-changed','outside-file','incomplete','new-torrent'])
def test_seeding_copy_rejects_unsafe_changes(setup,monkeypatch,problem):
    async def no_wait(_):pass
    monkeypatch.setattr('mediaseed.conversion_copies.asyncio.sleep',no_wait)
    async def run():
        m,root,job,video,state,removal,row=await seeded_copy(setup)
        plan=await removal.preview(job['id'])
        if problem=='stop-fails':state['copyStopFails']=True
        if problem=='stop-not-confirmed':state['copyStopAccepted']=False
        if problem=='reimport':state['afterCopyStop']=lambda:row.update(added_on=999)
        if problem=='file-changed':state['afterCopyStop']=lambda:video.write_bytes(b'changed')
        if problem=='outside-file':state['copyFiles']=[{'name':'Release/Film.mkv','progress':1,'size':1000}]
        if problem=='incomplete':row['progress']=.5
        if problem=='new-torrent':state['rows'].append({**row,'hash':'e'*40})
        with pytest.raises(HTTPException):await removal.remove(job['id'],RemoveOriginal(confirmed=True,confirmation=plan['confirmation']))
        assert video.exists() and (root/'Release/Film.mkv').exists() and not state['copyDeletes']
    asyncio.run(run())


@pytest.mark.parametrize('lost_response',[False,True])
def test_client_confirmation_and_restart_reconcile_without_resending_delete(setup,lost_response):
    async def run():
        m,root,job,video,state,removal,row=await seeded_copy(setup)
        state.update(removeImmediately=False,copyDeleteFails=lost_response)
        plan=await removal.preview(job['id']);body=RemoveOriginal(confirmed=True,confirmation=plan['confirmation'])
        if lost_response:
            with pytest.raises(HTTPException):await removal.remove(job['id'],body)
        else:assert (await removal.remove(job['id'],body))['status']=='pending'
        assert video.exists() and len(state['copyDeletes'])==1
        restarted=CopyRemoval(m,removal.bridge)
        assert (await restarted.status(job['id']))['status']=='pending'
        assert (await restarted.remove(job['id'],body))['status']=='pending'
        assert len(state['copyDeletes'])==1 and video.exists()
        state['rows'].remove(row)
        assert (await restarted.status(job['id']))['status']=='removed'
        assert not video.exists() and len(state['copyDeletes'])==1 and (root/'Release/Film.mkv').exists()
    asyncio.run(run())


def test_multiple_confirmed_torrents_are_stopped_before_one_client_removal(setup):
    async def run():
        import httpx
        m,root,job,video,state,removal,first=await seeded_copy(setup)
        second={**first,'hash':'c'*40,'name':'Second tracker copy'};state['rows'].append(second)
        previous=m.qbit;events=[]
        async def qbit(path,method='GET',payload=None,files=None):
            if method=='POST' and path.endswith('/stop'):
                events.append(('stop',payload['hashes']))
                if payload['hashes']==second['hash']:
                    second['state']='stoppedUP';return httpx.Response(200)
            if method=='POST' and path.endswith('/delete'):
                assert payload=={'hashes':first['hash']+'|'+second['hash'],'deleteFiles':'false'}
                assert first['state']==second['state']=='stoppedUP'
                events.append(('delete',payload['hashes']));state['rows']=[state['rows'][0]];return httpx.Response(200)
            if path.endswith('/files') and payload.get('hash')==second['hash']:
                return await previous(path,method,{'hash':first['hash']},files)
            return await previous(path,method,payload,files)
        m.qbit=qbit
        plan=await removal.preview(job['id']);assert len(plan['torrents'])==2
        await removal.remove(job['id'],RemoveOriginal(confirmed=True,confirmation=plan['confirmation']))
        assert [e[0] for e in events]==['stop','stop','delete']
        assert not video.exists() and (root/'Release/Film.mkv').exists()
    asyncio.run(run())
