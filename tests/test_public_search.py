"""Native qBittorrent integration; only synthetic transports and search results."""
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
    async def vpn():return {'downloadsEnabled':state['ready'],'torrentCapabilities':['native-search'] if state['capable'] else []}
    async def qbit(path,method='GET',payload=None):
        calls.append((path,method,payload))
        result={}
        if path.endswith('/plugins'):result=[{'name':'piratebay','fullName':'The Pirate Bay','enabled':True}]
        if path.endswith('/bootstrap'):result={'plugins':[{'name':'piratebay','enabled':True}]}
        if path.endswith('/start'):result={'id':123}
        if path.endswith('/results'):result={'status':'Stopped','total':1,'results':[{'fileName':'Synthetic legal torrent','fileSize':123,'nbSeeders':4,'siteUrl':'https://example.org','fileUrl':'private-hidden'}]}
        if path.endswith('/resolve'):result={'name':'Synthetic legal torrent','siteUrl':'https://example.org/some/path?secret=hidden','magnet':'magnet:?xt=urn:btih:'+'a'*40}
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
