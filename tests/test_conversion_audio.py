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
from mediaseed.conversion_audio import append_ac3,extra_signature,source_track
from mediaseed.conversion_media import validate,probe,restore_flags
from mediaseed.conversion_options import selected_streams
from test_conversion import setup,choice,result
from test_conversion_media import media


def test_selection_order_default_and_extra_validation():
    before=media()
    before['streams'].append({'codec_type':'audio','codec_name':'ac3','channels':2,'tags':{'language':'dan'},'disposition':{'default':1}})
    options={'audio':'tracks','audio_tracks':[1]}
    assert selected_streams(before,'audio',options)==[before['streams'][-1]]
    assert source_track(before)['codec_name']=='ac3'
    result=copy.deepcopy(before)
    result['streams']=[s for s in result['streams'] if s.get('codec_name')!='truehd']
    signature=extra_signature(before,options)
    result['streams'].append({'codec_type':'audio','codec_name':signature[0],'channels':signature[2],
                             'tags':{'language':signature[1],'title':signature[3]}})
    validate(before,result,options,ac3=True)
    result['streams'][-1]['codec_name']='aac'
    with pytest.raises(ValueError,match='audio'):validate(before,result,options,ac3=True)
    for indexes in ([],[2],[0,0],[-1]):
        with pytest.raises(ValueError):selected_streams(before,'audio',{'audio':'tracks','audio_tracks':indexes})


def test_new_jobs_require_ac3_worker_and_persist_per_file_selection(setup,monkeypatch):
    manager,root,queue,*_=setup
    monkeypatch.setattr('mediaseed.conversion.audio_metadata',lambda path:media())
    for tracks in ({1:[0]},{0:[]},{0:[2]},{0:[0,0]}):
        with pytest.raises(HTTPException):asyncio.run(manager.create(choice(audio_tracks=tracks)))
    with pytest.raises(HTTPException):asyncio.run(manager.create(choice(options={'audio':'none'})))
    asyncio.run(manager.create(choice(audio_tracks={0:[0]})))
    job=manager.records()[0]
    assert job['audioAc3'] is True and job['files'][0]['audioTracks']==[0]
    record,out=result(manager,queue)
    receipt=out/'.mediaseed-converted.json';value=json.loads(receipt.read_text());value.pop('audioAc3');atomic(receipt,value)
    asyncio.run(manager.tick())
    assert manager.records()[0]['status']=='error'
    assert (root/'Release/Film.mkv').read_bytes()==b'x'*1000


@pytest.mark.parametrize('codec,channels',[('ac3',2),('flac',8),('aac',2)])
def test_real_ac3_append_preserves_original_packets(tmp_path,codec,channels):
    if not all(shutil.which(tool) for tool in ('ffmpeg','ffprobe','mkvmerge','mkvpropedit')):
        pytest.skip('FFmpeg and MKVToolNix required for real media integration')
    target=tmp_path/'video.mkv'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=s=64x64:r=24:d=1',
        '-f','lavfi','-i',f'anullsrc=r=48000:cl={"7.1" if channels==8 else "stereo"}',
        '-t','1','-c:v','ffv1','-c:a',codec,'-metadata:s:a:0','language=dan',
        '-metadata:s:a:0','title=Original','-disposition:a:0','default',str(target)],check=True,capture_output=True)
    before=probe(target)
    def hashes():
        return subprocess.check_output(['ffmpeg','-v','error','-i',str(target),'-map','0:v:0','-map','0:a:0','-c','copy','-f','streamhash','-'])
    original_hashes=hashes()
    append_ac3(before,target)
    restore_flags(before,target)
    after=probe(target)
    validate(before,after,ac3=True)
    assert hashes()==original_hashes
    audio=[s for s in after['streams'] if s['codec_type']=='audio']
    assert len(audio)==2 and audio[-1]['codec_name']=='ac3' and audio[-1]['channels']==min(channels,6)
    if codec=='ac3':
        streams=[]
        for index in (0,1):
            streams.append(subprocess.check_output(['ffmpeg','-v','error','-i',str(target),'-map',f'0:a:{index}','-c','copy','-f','hash','-']))
        assert streams[0]==streams[1]
    assert not list(tmp_path.glob('*.ac3.mka')) and not list(tmp_path.glob('*.audio.mkv'))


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
    job=manager.records()[0];job.pop('audioAc3');manager.save(job)
    record,out=result(manager,queue)
    receipt=out/'.mediaseed-converted.json';value=json.loads(receipt.read_text());value.pop('audioAc3');atomic(receipt,value)
    asyncio.run(manager.tick())
    assert manager.records()[0]['status']=='complete'


def test_main_surround_not_default_commentary_is_ac3_source():
    tracks={'streams':[
        {'codec_type':'audio','codec_name':'flac','channels':2,'tags':{'title':'Commentary by directors','language':'eng'},'disposition':{'default':1}},
        {'codec_type':'audio','codec_name':'dts','channels':6,'tags':{'title':'DTS-HD MA 5.1','language':'eng'}}]}
    assert source_track(tracks) is tracks['streams'][1]
    assert extra_signature(tracks)[2]==6
    tracks['streams']=tracks['streams'][:1]
    assert source_track(tracks) is None
