"""Track selection, AC-3 verification and actual synthetic media integration."""
import asyncio
import copy
import json
import shutil
import subprocess
from pathlib import Path
import pytest
from fastapi import HTTPException
from mediaseed.conversion import atomic, ConversionChoice, fingerprint
from mediaseed.conversion_audio import DDP,SURROUND,prepare_audio,backup_track,source_track
from mediaseed.conversion_media import validate,probe,restore_flags
from mediaseed.conversion_options import selected_streams
from test_conversion import setup,choice,result
from test_conversion_media import media


def test_selection_order_default_and_extra_validation():
    before=media()
    before['streams'].append({'codec_type':'audio','codec_name':'ac3','channels':2,'tags':{'language':'dan'},'disposition':{'default':1}})
    options={'audio':'tracks','audio_tracks':[1]}
    assert selected_streams(before,'audio',options)==[before['streams'][1],before['streams'][-1]]
    assert source_track(before)['codec_name']=='ac3'
    assert backup_track(before) is None
    before['streams'][-1].update(channels=6, codec_name='flac')
    before['streams'].insert(1,before['streams'].pop())
    result=copy.deepcopy(before)
    backup=backup_track(before,options)
    result['streams'].append(dict(backup,codec_type='audio',sample_rate='48000'))
    result['streams'].insert(2,result['streams'].pop())
    validate(before,result,options,compatibility=True)
    result['streams'][2]['codec_name']='aac'
    with pytest.raises(ValueError,match='audio'):validate(before,result,options,compatibility=True)


def test_new_jobs_require_originals_and_disallow_per_file_exclusion(setup,monkeypatch):
    manager,root,queue,*_=setup
    monkeypatch.setattr('mediaseed.conversion.audio_metadata',lambda path:media())
    for tracks in ({1:[0]},{0:[]},{0:[2]},{0:[0,0]}):
        with pytest.raises(HTTPException):asyncio.run(manager.create(choice(audio_tracks=tracks)))
    with pytest.raises(HTTPException):asyncio.run(manager.create(choice(options={'audio':'none'})))
    with pytest.raises(HTTPException):asyncio.run(manager.create(choice(audio_tracks={0:[0]})))
    with pytest.raises(HTTPException):asyncio.run(manager.create(choice(options={'audio':'languages'})))
    assert not manager.records()
    asyncio.run(manager.create(choice()))
    job=manager.records()[0]
    assert job['audioAc3All'] is True and 'audioTracks' not in job['files'][0]
    record,out=result(manager,queue)
    receipt=out/'.mediaseed-converted.json';value=json.loads(receipt.read_text());value.pop('audioAc3All');atomic(receipt,value)
    asyncio.run(manager.tick())
    assert manager.records()[0]['status']=='error'
    assert (root/'Release/Film.mkv').read_bytes()==b'x'*1000


@pytest.mark.parametrize('codec,channels',[('ac3',2),('flac',8),('eac3',6),('ac3',6),('aac',2),('flac',1),('eac3',2),('ac3',1),('flac',4),('commentary',6)])
def test_real_ac3_backup_preserves_original_packets(tmp_path,codec,channels):
    if not all(shutil.which(tool) for tool in ('ffmpeg','ffprobe','mkvmerge','mkvpropedit')):
        pytest.skip('FFmpeg and MKVToolNix required for real media integration')
    target=tmp_path/'video.mkv'
    commentary = codec=='commentary'
    if commentary: codec='flac'
    layout = {8:'7.1',6:'5.1',4:'quad',2:'stereo',1:'mono'}[channels]
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=s=64x64:r=24:d=1',
        '-f','lavfi','-i',f'anullsrc=r=48000:cl={layout}',
        '-t','1','-c:v','ffv1','-c:a',codec,'-metadata:s:a:0','language=dan',
        '-metadata:s:a:0','title=Commentary' if commentary else 'title=Original','-disposition:a:0','default',str(target)],check=True,capture_output=True)
    before=probe(target)
    def hashes(index=0):
        return subprocess.check_output(['ffmpeg','-v','error','-i',str(target),'-map','0:v:0','-map',f'0:a:{index}','-c','copy','-f','streamhash','-'])
    original_hashes=hashes()
    source=tmp_path/'original.mkv'
    shutil.copyfile(target,source)
    stages = []
    prepare_audio(before,target,original=source,report=lambda stage,*args: stages.append(stage))
    restore_flags(before,target)
    after=probe(target)
    validate(before,after,compatibility=True)
    assert hashes(int(codec=="eac3"))==original_hashes
    audio=[s for s in after['streams'] if s['codec_type']=='audio']
    add = codec != 'ac3' and not commentary
    assert ('backup' in stages) == add
    assert stages[-1] == 'merge'
    assert len(audio)==1+add
    if add:
        backup=audio[0 if codec=='eac3' else 1]
        assert backup['codec_name']=='ac3' and backup['channels']==min(6,channels)
        assert int(backup['bit_rate'])=={1:192000,2:256000,4:448000,6:640000,8:640000}[channels] and 'Atmos' not in backup['tags']['title']
        assert [t['disposition']['default'] for t in audio]==[1,0]
    assert backup_track(after) is None
    assert not list(tmp_path.glob('*.backup.mka')) and not list(tmp_path.glob('*.audio.mkv'))


def test_audio_endpoint_auth_file_scope_and_changed_original(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from mediaseed.app import create_app
    app=create_app(tmp_path/'data','http://testserver')
    source=tmp_path/'Film.mkv';source.write_bytes(b'synthetic')
    async def inspect(identifier):
        return {},tmp_path,[{'index':3,'name':source.name,'identity':fingerprint(source)}],{}
    monkeypatch.setattr(app.state.conversions,'inspect',inspect)
    monkeypatch.setattr('mediaseed.conversion.audio_metadata',lambda path:{'streams':[s for s in media()['streams'] if s['codec_type']=='audio']})
    url='/api/conversions/torrents/'+('a'*40)+'/audio/'
    with TestClient(app) as client:
        assert client.get(url+'3').status_code==401
        client.post('/api/auth/setup',json={'username':'tester','password':'synthetic-password-only'})
        client.post('/api/auth/login',json={'username':'tester','password':'synthetic-password-only'})
        assert client.get(url+'99').status_code==404
        response=client.get(url+'3')
        assert response.status_code==200 and response.json()['tracks'][0]['codec']=='truehd'
        assert str(tmp_path) not in response.text
        def changed(path):
            path.write_bytes(b'changed')
            return {'streams':[]}
        monkeypatch.setattr('mediaseed.conversion.audio_metadata',changed)
        assert client.get(url+'3').status_code==409


def test_legacy_preferences_and_jobs_keep_their_saved_contract(setup):
    from mediaseed.conversion import ConversionPreferences
    manager,root,queue,*_=setup
    manager.save_preferences('test',ConversionPreferences(options={'audio':'none'}))
    assert manager.preferences('test')['options']['audio']=='all'
    asyncio.run(manager.create(choice()))
    job=manager.records()[0];job.pop('audioAc3All');manager.save(job)
    record,out=result(manager,queue)
    receipt=out/'.mediaseed-converted.json';value=json.loads(receipt.read_text());value.pop('audioAc3All');atomic(receipt,value)
    asyncio.run(manager.tick())
    assert manager.records()[0]['status']=='complete'


def test_main_surround_not_default_commentary_is_ac3_source():
    tracks={'streams':[
        {'codec_type':'audio','codec_name':'flac','channels':2,'tags':{'title':'Commentary by directors','language':'eng'},'disposition':{'default':1}},
        {'codec_type':'audio','codec_name':'dts','channels':6,'tags':{'title':'DTS-HD MA 5.1','language':'eng'}}]}
    assert source_track(tracks) is tracks['streams'][1]
    assert backup_track(tracks)['channels']==6
    tracks['streams']=tracks['streams'][:1]
    assert source_track(tracks) is None


@pytest.mark.parametrize('lang,channels,title,needed', [
    ('eng',6,'Main',False), ('eng',6,'Dolby Atmos',False), ('eng',2,'Main',True),
    ('dan',6,'Dub',True), ('eng',6,'Commentary',True), ('eng',6,'Audio description',True),
])
def test_main_language_backup_and_quality(lang, channels, title, needed):
    from mediaseed.conversion_quality import describe, comparison
    data = media()
    data['streams'][0]['tags'] = {'BPS':'68975172'}
    data['streams'][1]['profile'] = 'Dolby TrueHD + Dolby Atmos'
    data['streams'].append(dict(codec_type='audio', codec_name='ac3', channels=channels,
                                tags=dict(language=lang,title=title)))
    info = describe(data)
    assert info['extraBps'] == (640000 if needed else 0)
    assert info['videoBps'] == 68975172 and info['mainAudio'] == 'Dolby TrueHD Atmos'
    assert 'Atmos' not in info['audioFormats'][-1]
    sizes = comparison(info, 40*1024**3)['sizes']
    assert sizes['20'] < sizes['30'] < sizes['40']


def test_audio_integrity_rejects_replaced_packets(tmp_path):
    import threading
    from mediaseed.conversion_audio import verify_originals, AudioIntegrityError
    if not all(shutil.which(tool) for tool in ('ffmpeg','ffprobe')):
        pytest.skip('FFmpeg required')
    source, target = tmp_path/'source.mkv', tmp_path/'target.mkv'
    for path, frequency in ((source,440),(target,880)):
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=s=64x64:r=24:d=1',
                        '-f','lavfi','-i',f'sine=f={frequency}:d=1','-c:v','ffv1','-c:a','flac',
                        str(path)],check=True)
    with pytest.raises(AudioIntegrityError):
        verify_originals(source,target,probe(source),probe(target),tmp_path,threading.Event(),tmp_path/'cancel')


def test_truehd_first_and_only_atmos_preserved():
    from mediaseed.conversion_audio import audio_plan
    data = media()
    master = data['streams'][1]
    master['profile'] = 'Dolby TrueHD + Dolby Atmos'
    ddp = dict(codec_type='audio', codec_name='eac3', channels=6, tags={'language':'eng'},
               profile='Dolby Digital Plus + Dolby Atmos', disposition={'default':1})
    data['streams'].insert(1, ddp)
    assert [i for i, _ in audio_plan(data)] == [1, None, 0]
    assert [i for i, _ in audio_plan(data, policy=DDP)] == [0, 1]
    data['streams'].remove(master)
    assert [i for i, _ in audio_plan(data)] == [0, None]
    ddp.pop('profile')
    ddp['tags']['title'] = 'Atmos'
    assert [i for i, _ in audio_plan(data)] == [None, 0]


@pytest.mark.parametrize('direct,existing', [(True,True), (True,False), (False,True), (False,False)])
def test_mixed_tracks_reorder_and_verify_each_packet(tmp_path,direct,existing):
    import threading
    from mediaseed.conversion_audio import verify_originals
    if not all(shutil.which(tool) for tool in ('ffmpeg','ffprobe','mkvmerge','mkvpropedit')):
        pytest.skip('FFmpeg and MKVToolNix required')
    source, target = tmp_path/'source.mkv', tmp_path/'target.mkv'
    args = ['ffmpeg','-v','error','-f','lavfi','-i','color=s=64x64:r=24:d=1',
            '-f','lavfi','-i','anullsrc=r=48000:cl=5.1:d=1','-map','0:v',
            '-c:v','libx265','-x265-params','pools=1:frame-threads=1']
    for i, codec in enumerate(['eac3','flac'] + (['ac3'] if existing else [])):
        args += ['-map','1:a',f'-c:a:{i}',codec,f'-metadata:s:a:{i}','language=eng',
                 f'-disposition:a:{i}','default' if not i else '0']
    subprocess.run(args + [str(source)], check=True, capture_output=True)
    shutil.copyfile(source, target)
    before = probe(source)
    prepare_audio(before,target,original=source if direct else None)
    restore_flags(before,target)
    after = probe(target)
    tracks = selected_streams(after, 'audio')
    assert [s['codec_name'] for s in tracks] == ['flac','ac3','eac3']
    assert [s['disposition']['default'] for s in tracks] == [1,0,0]
    validate(before, after, compatibility=True)
    result = verify_originals(source,target,before,after,tmp_path,threading.Event(),tmp_path/'cancel')
    assert result['backupAdded'] == (not existing)
    if not existing:
        tracks[1]['bit_rate'] = '448000'
        with pytest.raises(ValueError,match='audio'):
            validate(before,after,compatibility=True)
    after['streams'] = [after['streams'][0], *reversed(tracks)]
    with pytest.raises(ValueError,match='audio'):
        validate(before,after,compatibility=True)


@pytest.mark.parametrize('previous', [DDP, SURROUND])
def test_existing_job_can_still_publish_verified_result(setup,previous):
    manager,root,queue,*_=setup
    asyncio.run(manager.create(choice()))
    job=manager.records()[0]
    job.pop('audioAc3All')
    job[previous]=True
    manager.save(job)
    record,out=result(manager,queue)
    receipt=out/'.mediaseed-converted.json'
    value=json.loads(receipt.read_text())
    value.pop('audioAc3All')
    value[previous]=True
    atomic(receipt,value)
    asyncio.run(manager.tick())
    assert manager.records()[0]['status']=='complete'


def test_old_worker_cannot_accept_new_backup_jobs(setup):
    import time
    manager,root,queue,*_=setup
    atomic(queue/'worker.json',dict(at=time.time(),ready=True,
           capabilities=['conversion-options-v1','conversion-audio-v2','ac3-backup-v1','audio-copy-sha256']))
    assert not manager.readiness()['ready']
    assert 'AC-3' in manager.readiness()['reason']
    with pytest.raises(HTTPException):
        asyncio.run(manager.create(choice()))
    assert not manager.records()


@pytest.mark.parametrize('codec,profile,first', [
    ('truehd','Dolby TrueHD + Dolby Atmos','truehd'),
    ('truehd','Dolby TrueHD','eac3'),
    ('dts','DTS-HD MA','eac3'),
])
def test_original_atmos_priority_and_reserve(codec,profile,first):
    from mediaseed.conversion_audio import audio_plan
    from mediaseed.conversion_quality import describe
    data = media()
    data['streams'][1].update(codec_name=codec,profile=profile,disposition={'default':1})
    data['streams'].append(dict(codec_type='audio',codec_name='eac3',profile='Dolby Digital Plus + Dolby Atmos',
                                channels=6,tags={'language':'eng'}))
    plan = audio_plan(data)
    assert plan[0][1]['codec_name']==first and plan[1][0] is None
    assert [s['disposition']['default'] for _,s in plan]==[1,0,0]
    assert 'Atmos' in describe(data)['mainAudio']


def test_stereo_reuses_reserve_in_main_language_only():
    from mediaseed.conversion_audio import audio_plan
    from mediaseed.conversion_quality import describe
    data=media()
    data['streams'][1].update(codec_name='flac',channels=2)
    for lang,title in [('dan','Dub'),('eng','Commentary')]:
        data['streams'].append(dict(codec_type='audio',codec_name='ac3',channels=2,
                                   tags=dict(language=lang,title=title)))
    assert describe(data)['extraBps']==256000
    assert describe(data)['backupLabel']=='AC-3 2.0 · 256 kbit/s'
    for policy in (SURROUND,DDP):
        assert backup_track(data,policy=policy) is None
    data['streams'][-1]['tags']['title']='Main'
    assert backup_track(data) is None
    assert [i for i,_ in audio_plan(data)]==[0,2,1]


def test_no_programme_no_generated_audio():
    from mediaseed.conversion_audio import audio_plan
    data = media()
    data['streams'].pop(1)
    assert audio_plan(data) == []
    assert backup_track(data) is None


def test_atmos_stereo_dub_and_wrong_language_do_not_displace_reserve():
    from mediaseed.conversion_audio import audio_plan
    data = media()
    data['streams'][1]['profile']='Dolby TrueHD + Dolby Atmos'
    for lang,channels in [('dan',6),('eng',2),('eng',6)]:
        data['streams'].append(dict(codec_type='audio',codec_name='ac3',channels=channels,
                                   tags=dict(language=lang)))
    assert [i for i,_ in audio_plan(data)]==[0,3,1,2]
    data['streams'].pop()
    assert [i for i,_ in audio_plan(data)]==[0,None,1,2]
