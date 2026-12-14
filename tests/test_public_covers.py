import asyncio
import json
import httpx
from mediaseed import public_covers
from mediaseed.covers import Covers


def test_exact_title_year_and_ambiguity(monkeypatch):
    rows = [{'trackName':'Sintel','releaseDate':'2010-01-01','trackId':123,'artworkUrl100':'https://is1-ssl.mzstatic.com/image/thumb/example/100x100bb.jpg'}]
    async def fetch(*args, **kwargs): return json.dumps({'results':rows}).encode()
    monkeypatch.setattr(public_covers,'fetch',fetch)
    assert asyncio.run(public_covers.match('Sintel.2010.1080p.mkv'))['source'] == 'Apple iTunes'
    assert asyncio.run(public_covers.match('Sintel.2011.1080p.mkv')) is None
    assert asyncio.run(public_covers.match('Different.2010.mkv')) is None
    rows.append(dict(rows[0]))
    assert asyncio.run(public_covers.match('Sintel.2010.mkv')) is None


def test_artwork_hosts_are_fixed():
    for url in ['https://localhost/image/thumb/a.jpg','http://is1-ssl.mzstatic.com/image/thumb/a.jpg','https://is1-ssl.mzstatic.com.evil/image/thumb/a.jpg','https://is1-ssl.mzstatic.com:443/image/thumb/a.jpg','https://is1-ssl.mzstatic.com/image/thumb/a.jpg?secret=yes']:
        assert public_covers.artwork_url(url) is None


def test_external_torrent_without_accounts_recovers_and_upgrade_preserves_backoff(tmp_path, monkeypatch):
    calls=[]
    async def fetch(*args,**kwargs):
        calls.append(True)
        return json.dumps({'results':[{'trackName':'Sintel','releaseDate':'2010','trackId':123,'artworkUrl100':'https://is1-ssl.mzstatic.com/image/thumb/example.jpg'}]}).encode()
    monkeypatch.setattr(public_covers,'fetch',fetch)
    async def qbit(*args,**kwargs): return httpx.Response(200,json=[{'hash':'a'*40,'name':'Sintel.2010.mkv'}])
    cache=Covers(tmp_path,lambda kind:[],None,qbit)
    async def download(url,path): path.write_bytes(b'\xff\xd8\xffsynthetic')
    cache.download=download
    asyncio.run(cache.tick())
    assert cache.path('a'*40).is_file()
    assert cache.public.metadata('a'*40)['source']=='Apple iTunes'
    assert not cache.path('a'*40).with_suffix('.json').exists() # No invented tracker evidence.
    cache.path('a'*40).unlink()
    cache=Covers(tmp_path,lambda kind:[],None,qbit)
    asyncio.run(cache.tick())
    assert len(calls)==1


def test_external_refresh_is_rate_limited_across_restart(tmp_path):
    cache=Covers(tmp_path,lambda kind:[],None,None)
    row={'hash':'a'*40,'name':'Sintel.2010.mkv'}
    assert asyncio.run(cache.refresh(row))=='queued'
    cache=Covers(tmp_path,lambda kind:[],None,None)
    assert asyncio.run(cache.refresh(row))=='cooldown'
