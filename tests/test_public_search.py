"""Native qBittorrent integration; only synthetic transports and search results."""
import base64
import time

import pytest
import httpx
import sqlite3
from contextlib import contextmanager
from fastapi import FastAPI, Header, HTTPException
from fastapi.testclient import TestClient
from mediaseed.native_search import install_search

@pytest.fixture
def native(tmp_path):
    app=FastAPI();calls=[];state={'ready':True,'capable':True}
    @contextmanager
    def db():
        c=sqlite3.connect(tmp_path/'test.sqlite');c.row_factory=sqlite3.Row
        try:
            with c:yield c
        finally:c.close()
    def auth(x_owner: str=Header(default=''),x_role: str=Header(default='administrator')):
        if not x_owner:raise HTTPException(401)
        return {'digest':x_owner,'role':x_role}
    async def vpn():
        capabilities = ['native-search'] if state['capable'] else []
        if state.get('ranked'):
            capabilities.extend(['ranked-search', 'search-files'])
        if state.get('enabled', True):
            capabilities.append('search-probe')
        return {'downloadsEnabled':state['ready'], 'torrentCapabilities':capabilities}
    async def qbit(path,method='GET',payload=None):
        calls.append((path,method,payload))
        result={}
        if path.endswith('/plugins'):result=[{'name':'piratebay','fullName':'The Pirate Bay','enabled':True}]
        if path.endswith('/bootstrap'):result={'plugins':[{'name':'piratebay','enabled':True}]}
        if path.endswith('/start'):result={'id':124 if payload['plugins']=='MediaSeedPublic' else 123}
        if path.endswith('/results'):result={'status':'Stopped','total':1,'results':[{'fileName':'Synthetic legal torrent','fileSize':123,'nbSeeders':4,'siteUrl':'https://example.org','fileUrl':'private-hidden'}]}
        if path.endswith('/resolve'):
            result = state.get('resolved', {'name':'Synthetic legal torrent','siteUrl':'https://example.org/some/path?secret=hidden','magnet':'magnet:?xt=urn:btih:'+'a'*40})
        if path.endswith('/ranked'): result = state['page']
        if path.endswith('/probes'): result = state['batch']
        if path.endswith('/resolveChecked'): result = state['resolved']
        if path.endswith('/probe'):
            result = state['observation']
            if isinstance(result, Exception):
                raise result
        return httpx.Response(200,json=result)
    install_search(app,auth,db,qbit,vpn)
    return TestClient(app),app,calls,state


def test_original_search_api_and_private_ownership(native):
    client,app,calls,state=native
    assert client.get('/api/search/plugins').status_code==401
    client.headers['X-Owner']='alice'
    assert client.get('/api/search/plugins').json()['plugins'][0]['name']=='piratebay'
    token=client.post('/api/search',json={'query':'Synthetic','plugin':'enabled'}).json()['token']
    assert calls[-1]==('/api/v2/search/start','POST',{'pattern':'Synthetic','plugins':'enabled','category':'all'})
    rows=client.get('/api/search/'+token).json()
    assert rows['results'][0]['index']==0 and 'private-hidden' not in str(rows)
    assert client.get('/api/search/'+token,headers={'X-Owner':'bob'}).status_code==404
    assert client.post('/api/search/'+token+'/prepare?index=0',headers={'X-Owner':'bob'}).status_code==404
    prepared=client.post('/api/search/'+token+'/prepare?index=0')
    assert prepared.status_code==200 and prepared.json()['magnet'].startswith('magnet:')
    assert app.state.torrent_sources()['a'*40]=={'name':'example.org','host':'example.org'}
    assert client.post('/api/search/'+token+'/stop').json()=={'stopped':True}
    client.post('/api/search',json={'query':'Another'})
    assert any(p.endswith('/delete') for p,_,_ in calls)
    assert not any('/torrents/' in p for p,_,_ in calls)


@pytest.mark.parametrize('option',['ready','capable'])
def test_missing_vpn_or_updated_bridge_blocks_search(native,option):
    client,app,calls,state=native;client.headers['X-Owner']='alice';state[option]=False
    for path in ['/api/search','/api/search/plugins']:
        assert client.post(path,json={'query':'Synthetic'} if path=='/api/search' else {}).status_code==409
    assert not calls


def test_validation_and_viewer_access(native):
    client,app,calls,state=native;client.headers['X-Owner']='alice'
    assert client.post('/api/search',json={'query':'x'}).status_code==422
    assert client.post('/api/search',json={'query':'Synthetic','plugin':'https://evil/plugin.py'}).status_code==422
    assert client.post('/api/search/plugins',headers={'X-Role':'viewer'}).status_code==403
    assert client.put('/api/search/plugins',json={'name':'piratebay','enabled':False},headers={'X-Role':'user'}).status_code==403
    assert not calls
    assert client.post('/api/search/plugins').status_code==200
    assert client.put('/api/search/plugins',json={'name':'piratebay','enabled':False}).status_code==200
    assert ('/api/v2/search/enablePlugin','POST',{'names':'piratebay','enable':'false'}) in calls


def displayed(native):
    client, _, calls, state = native
    client.headers['X-Owner'] = 'alice'
    job = '/api/search/' + client.post('/api/search', json={'query':'Synthetic'}).json()['token']
    assert client.get(job).status_code == 200
    state['resolved'] = {'name':'Synthetic legal torrent', 'siteUrl':'https://example.org',
                         'magnet':'magnet:?xt=urn:btih:' + 'b'*40, 'publicPlugin':True}
    return client, calls, state, job


@pytest.mark.parametrize('observation', [
    {'status':'partial', 'percent':67},
    {'status':'complete', 'percent':100},
    {'status':'seeder', 'seeds':2, 'percent':100},
])
def test_probe_only_sends_public_identifier_and_review_uses_the_same_selection(native, observation):
    client, calls, state, job = displayed(native)
    now = time.time()
    state['observation'] = {**observation, 'checkedAt':now, 'peer':'private'}
    answer = client.post(job+'/probe?index=0', json={'hash':'c'*40}).json()
    assert answer.pop('durationMs') >= 0
    assert answer == {**observation, 'checkedAt':now}
    assert calls[-1] == ('/api/v2/search/probe', 'POST', {'hash':'b'*40})
    count = len(calls)
    state['resolved'] = {}
    assert client.post(job+'/prepare?index=0').json()['magnet'].endswith('b'*40)
    assert len(calls) == count and not any('torrents/add' in c[0] for c in calls)


@pytest.mark.parametrize('failure', ['unknown-plugin', 'private', 'invalid', 'changed', 'update'])
def test_private_changed_and_unsupported_sources_do_not_contact_peers(native, failure):
    client, calls, state, job = displayed(native)
    row = state['resolved']
    if failure == 'unknown-plugin':
        row.pop('publicPlugin')
    if failure == 'private':
        row.pop('magnet')
        row['base64'] = base64.b64encode(b'd4:infod6:lengthi12e4:name3:one7:privatei1eee').decode()
    if failure == 'invalid':
        row['magnet'] = 'magnet:?xt=urn:btih:'+'0'*40
    if failure == 'changed':
        row['name'] = 'A different result'
    if failure == 'update':
        state['enabled'] = False
    answer = client.post(job+'/probe?index=0').json()
    assert answer['status'] == 'unknown' and 'percent' not in answer
    assert answer['reason'] == {'unknown-plugin':'private', 'invalid':'metadata'}.get(failure, failure)
    assert not any(c[0].endswith('/probe') for c in calls)


@pytest.mark.parametrize('failure', ['timeout', 'old', 'malformed', 'unverified'])
def test_unreliable_measurement_has_no_confidence_and_does_not_prevent_add(native, failure):
    client, _, state, job = displayed(native)
    state['observation'] = {
        'timeout':httpx.ReadTimeout('no response'),
        'old':{'checkedAt':time.time()-75, 'status':'complete', 'percent':100},
        'malformed':{'checkedAt':time.time(), 'status':'partial', 'percent':False},
        'unverified':{'checkedAt':time.time(), 'status':'seeder', 'seeds':0, 'percent':100},
    }[failure]
    answer = client.post(job+'/probe?index=0').json()
    assert answer['status'] == 'unknown' and 'percent' not in answer
    assert answer['reason'] == ('timeout' if failure == 'timeout' else 'unavailable')
    assert client.post(job+'/prepare?index=0').status_code == 200


def test_measurement_requires_owner_live_vpn_and_visible_index(native):
    client, calls, state, job = displayed(native)
    url = job + '/probe?index=0'
    assert client.post(url, headers={'X-Owner':'bob'}).status_code == 404
    assert client.post(url, headers={'X-Role':'viewer'}).status_code == 403
    assert client.post(job+'/probe?index=4').status_code == 409
    state['ready'] = False
    assert client.post(url).status_code == 409
    state['ready'] = True
    client.post('/api/search', json={'query':'Another'})
    assert client.post(url).status_code == 404
    assert not any(c[0].endswith(('/probe','/resolve')) for c in calls)




def ranked(native):
    client, _, calls, state = native
    client.headers['X-Owner'] = 'alice'
    state['ranked'] = True
    defaults = {'fileName':'Open Movie', 'siteUrl':'https://example.org/path?secret=hidden',
                'topicMagnet':'magnet:?xt=urn:btih:'+'a'*40, 'publicPlugin':True, 'fileSize':300, 'nbSeeders':2}
    state['page'] = {'results':[dict(defaults, index=i, key=c*64, publicPlugin=i!=28)
                               for i, c in zip([101,52,28], 'abc', strict=True)],
                     'total':3, 'unfiltered':108, 'status':'Stopped'}
    state['batch'] = {'observations':[{'status':'seeder', 'seeds':2, 'percent':100,
                         'checkedAt':time.time(), 'files':[{'path':'Film/Da.srt', 'size':19, 'extra':'hidden'},
                         {'path':'../escape', 'size':3}, {'path':'/home/private','size':20},
                         {'path':'bad','size':False}], 'fileCount':4}]}
    job = '/api/search/' + client.post('/api/search',json={'query':'Open'}).json()['token']
    return client, calls, state, job


def test_measure_sort_and_filter_bind_to_current_page_and_never_add(native):
    client, calls, state, job = ranked(native)
    listing = client.get(job + '?minSeeders=2&sort=size&direction=desc')
    assert listing.status_code == 200 and listing.json()['automatic']
    assert listing.json()['results'][0]['index'] == 101
    assert 'magnet:' not in listing.text and 'hidden' not in listing.text
    assert calls[-1] == ('/api/v2/search/ranked','GET',
                         {'id':123,'limit':50,'offset':0,'minSeeders':2,'sort':'size','direction':'desc'})
    checked = client.post(job + '/measure', json={'indexes':[52, 28, 101]})
    assert checked.status_code == 200
    a,b,c = checked.json()['observations']
    assert a['index'] == 52 and c['index'] == 101 and b['reason'] == 'private'
    assert a['status'] == c['status'] == 'seeder' and a['truncated'] and a['fileCount'] == 4
    assert c['files'] == [{'path':'Film/Da.srt', 'size':19}]
    assert 'hidden' not in checked.text and 'escape' not in checked.text
    assert calls[-1] == ('/api/v2/search/probes','POST',{'hashes':['a'*40]})
    assert not any('/torrents/add' in c[0] for c in calls)
    state['batch']['observations'][0].update(checkedAt=time.time()-100)
    stale = client.post(job + '/measure', json={'indexes':[52]}).json()['observations'][0]
    assert stale['status'] == 'unknown' and 'files' not in stale
    assert client.post(job+'/prepare?index=52&key='+'c'*64).status_code==409
    state['resolved']={'changed':True}
    assert client.post(job+'/prepare?index=52&key='+'b'*64).status_code==409
    assert calls[-1][2]['offset']==52 and calls[-1][2]['key']=='b'*64


def test_group_input_role_and_privacy(native):
    client,calls,state,job = ranked(native)
    assert client.post(job+'/measure',json={'indexes':[101]}).status_code == 409
    assert client.get(job).status_code == 200
    for query in ('sort=hash','direction=other','minSeeders=-2','minSeeders=1.2','minSeeders=99999999'):
        assert client.get(job+'?'+query).status_code == 422
    for body in ({'hash':'a'*40}, {'indexes':[101],'url':'https://example.org'}, {'indexes':[True]},
                 {'indexes':[101]*2}, {'indexes':list(range(7))},{'indexes':[]},{'indexes':[-1]}):
        assert client.post(job+'/measure',json=body).status_code == 422
    for headers,status in (({'X-Role':'viewer'},403),({'X-Owner':'bob'},404)):
        assert client.post(job+'/measure',json={'indexes':[101]},headers=headers).status_code == status
    assert client.post(job+'/measure',json={'indexes':[28]}).json()['observations'][0]['reason']=='private'
    state['ready']=False
    assert client.post(job+'/measure',json={'indexes':[101]}).status_code==409
    assert not any(c[0].endswith(('/probes','/resolveChecked')) for c in calls)


def test_torrent_metadata_without_peers_and_private_metadata_guard(native):
    client, calls, state, job = ranked(native)
    row=state['page']['results'][0]
    row.pop('topicMagnet')
    client.get(job)
    source=b'd4:infod6:lengthi12e4:name3:oneee'
    state['batch']={'observations':[{'status':'unknown','reason':'timeout','checkedAt':time.time()}]}
    state['resolved']={'name':'Open Movie','siteUrl':row['siteUrl'],'key':row['key'],'publicPlugin':True,
                       'base64':base64.b64encode(source).decode()}
    entry=client.post(job+'/measure',json={'indexes':[101]}).json()['observations'][0]
    assert entry['reason']=='timeout' and entry['files']==[{'path':'one','size':12}]
    count=len(calls)
    assert client.post(job+'/prepare?index=101').json()['base64']==state['resolved']['base64']
    assert len(calls)==count
    row['key']='f'*64
    client.get(job)
    state['resolved'].update(key=row['key'], base64=base64.b64encode(b'd4:infod6:lengthi12e4:name3:one7:privatei1eee').decode())
    entry=client.post(job+'/measure',json={'indexes':[101]}).json()['observations'][0]
    assert entry['reason']=='private' and 'files' not in entry
    assert len([c for c in calls if c[0].endswith('/probes')])==1


def test_file_preview_v1_v2_display_only_and_capped():
    from mediaseed.search_files import file_manifest
    meta={b'name':b'Film', b'files':[
        {b'path':[b'01.mkv'], b'length':42},
        {b'path':[b'sub',b'da.srt'], b'length':20},
        {b'path':[b'..',b'test'], b'length':1},
        {b'path':[b'pad'], b'length':2,b'attr':b'p'},
        {b'path':[b'link'], b'length':0,b'attr':b'l'}]}
    files=file_manifest(meta)
    assert [f['path'] for f in files['files']]==['Film/01.mkv','Film/sub/da.srt'] and files['truncated']
    assert file_manifest({b'file tree':{b'Part':{b'Film.mkv':{b'':{b'length':22}}}}})['files']==[
        {'path':'Part/Film.mkv','size':22}]
    meta[b'files'] = [{b'path':[b'part.mkv'], b'length':42}] * 600
    limited=file_manifest(meta)
    assert limited['fileCount']==600 and limited['truncated'] and len(limited['files'])==512


def test_private_worker_search_never_uses_user_job_or_custom_plugins(native):
    client, app, calls, state = native
    client.headers["X-Owner"] = "alice"
    with client:
        token = client.post("/api/search", json={"query":"Mine"}).json()["token"]
        sample = dict(fileName="Synthetic", fileSize=100000, siteUrl="https://example.invalid",
                      engineName="limetorrents", publicPlugin=True, nbSeeders=3,
                      topicMagnet="magnet:?xt=urn:btih:" + "1"*40)
        state["page"] = dict(status="Stopped", results=[
            dict(sample, publicPlugin=False), dict(sample, fileSize=80000), dict(sample, nbSeeders=0),
            dict(sample, topicMagnet="magnet:?xt=urn:btih:" + "2"*40), dict(sample, nbSeeders=0)])
        data = client.portal.call(app.state.public_candidates, "Synthetic", 100000)
        assert data == [dict(name="Synthetic", hash="2"*40, seeders=3, source="limetorrents")]
        assert [p for url, _, p in calls if url.endswith("/delete")] == [{"id":124}]
        assert [p for url, _, p in calls if url.endswith("/reset")] == [{}]
        assert [p["plugins"] for url, _, p in calls if url.endswith("/start")] == ["enabled","MediaSeedPublic"]
        assert client.get("/api/search/" + token).status_code == 200
        assert not any("/torrents/" in url for url, *_ in calls)


def test_clipped_result_uses_public_display_name_without_peer_or_queue_writes(native):
    client, calls, state, job = ranked(native)
    row = state['page']['results'][0]
    row.pop('topicMagnet')
    row['fileName'] = 'Sintel..'
    assert client.get(job).json()['results'][0]['needsLookup']
    state['resolved'] = dict(name=row['fileName'], siteUrl=row['siteUrl'], key=row['key'], publicPlugin=True,
        magnet='magnet:?xt=urn:btih:'+'1'*40+'&dn=Sintel.2010.Full-MDTECH&tr=https%3A%2F%2Fexample.org%2Fsecret')
    query = job+'/preview?index=101&key='+row['key']
    for headers, status in (({'X-Role':'viewer'},403),({'X-Owner':'other'},404)):
        assert client.post(query,headers=headers).status_code == status
    assert client.post(query+'f').status_code == 409
    assert client.post(query).json() == dict(index=101, key=row['key'], fullName='Sintel.2010.Full-MDTECH')
    assert not any(c[0].endswith(('/probes','/add')) for c in calls)
    state['batch'] = {'observations':[{'status':'unknown','reason':'timeout','checkedAt':time.time()}]}
    result = client.post(job+'/measure',json={'indexes':[101]}).json()['observations'][0]
    assert result['fullName'] == 'Sintel.2010.Full-MDTECH' and result['status']=='unknown'
    assert len([c for c in calls if c[0].endswith('/resolveChecked')]) == 1
    assert 'secret' not in str(result)


def test_preview_rejects_private_and_untrusted_names(native):
    client,calls,state,job = ranked(native)
    row = state['page']['results'][0]
    client.get(job)
    source=b'd4:infod6:lengthi12e4:name3:one7:privatei1eee'
    state['resolved'] = dict(name=row['fileName'],siteUrl=row['siteUrl'],key=row['key'],publicPlugin=True,
                             base64=base64.b64encode(source).decode())
    url=job+'/preview?index=101&key='+row['key']
    assert client.post(url).status_code==409
    del state['resolved']['base64']
    state['resolved']['magnet']='magnet:?xt=urn:btih:'+'1'*40+'&dn=..%2Fprivate'
    assert 'fullName' not in client.post(url).json()
    assert not any(c[0].endswith(('/probes','/add')) for c in calls)


def test_public_preview_takes_name_from_single_file_without_claiming_availability(native):
    client, calls, state, job = ranked(native)
    client.get(job)
    state['batch']={'observations':[dict(status='unknown',reason='timeout',checkedAt=time.time(),
        files=[dict(path='Sintel.2010.Movie.mkv',size=300)],fileCount=1)]}
    result=client.post(job+'/measure',json={'indexes':[101]}).json()['observations'][0]
    assert result['fullName']=='Sintel.2010.Movie.mkv' and result['status']=='unknown'
    assert 'percent' not in result


def test_slow_provider_defers_remaining_lookup_then_accepts_it_alone(native, monkeypatch):
    from types import SimpleNamespace
    from mediaseed import search_checks

    client, calls, state, job = ranked(native)
    for row in state['page']['results'][:2]:
        row.pop('topicMagnet')
    assert client.get(job).status_code == 200
    elapsed = 0

    async def slow_lookup(call, job, index, proof):
        nonlocal elapsed
        elapsed += 12
        return dict(publicPlugin=True, magnet='magnet:?xt=urn:btih:'+'1'*40)

    monkeypatch.setattr(search_checks, 'time', SimpleNamespace(monotonic=lambda: elapsed, time=time.time))
    monkeypatch.setattr(search_checks, 'resolve', slow_lookup)
    first, second = client.post(job+'/measure', json={'indexes':[101,52]}).json()['observations']
    assert first['status'] == 'seeder' and second['reason'] == 'deferred'
    assert elapsed == 12
    retry = client.post(job+'/measure', json={'indexes':[52]}).json()['observations'][0]
    assert retry['status'] == 'seeder' and elapsed == 24
    assert not any(url.endswith('/add') for url, *_ in calls)
