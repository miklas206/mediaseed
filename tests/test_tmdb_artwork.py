"""Synthetic server-only metadata requests. Never use a real API key or service."""
import asyncio
import io
import json
import sqlite3
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from mediaseed.app import create_app
from mediaseed.covers import Covers
from mediaseed.tmdb_artwork import unique_match
from mediaseed.upload_engine.metadata import MetadataError, Tmdb
from test_conversion import login_for_history

TITLE = 'Northern.Light.2007.NORDiC.REMUX.2160p.DV.HDR.mkv'
MOVIE = dict(title='Nordlys', original_title='Northern Light', release_date='2007-01-19',
             id=127, poster_path='/test_a123.jpg')
SAMPLE = b'\xff\xd8\xffsynthetic'


class Api:
    def __init__(self):
        self.calls = []
        self.rows = [MOVIE]

    def configured(self):
        return True

    def search_posters(self, *args):
        self.calls.append(args)
        return {'results': self.rows, 'total_pages': 1}


def test_only_exact_unique_localized_matches():
    def match(*rows, **kw):
        return unique_match({'results':list(rows), **kw}, 'movie', 'Northern Light', 2007)
    assert match(MOVIE) == (127,'https://image.tmdb.org/t/p/w342/test_a123.jpg')
    assert match(dict(MOVIE, release_date='2008-01-19')) is None
    assert match(dict(MOVIE, adult=True)) is None
    assert match(dict(MOVIE, original_title='The Northern Light')) is None
    assert match(MOVIE,dict(MOVIE, id=1)) is None
    assert match(MOVIE,dict(MOVIE, id=1, poster_path=None)) is None
    assert match(MOVIE, total_pages=2) is None
    assert match(dict(MOVIE, id=True)) is None
    show = dict(name='Nordlys',original_name='Northern Light',id=312,poster_path='/test.png',first_air_date='2023-02-02')
    assert unique_match({'results':[show]},'tv','Nordlys',2023)[0] == 312
    assert unique_match({'results':[show]},'tv','Nordlys',2024) is None
    assert unique_match({'results':[show]},'tv','Nordlys',None)[0] == 312
    assert not unique_match({'results':[show]},'movie','Nordlys',2023)


@pytest.mark.parametrize('bad',[None, 'https://other.invalid/poster.jpg', '/../a.jpg','/file.svg','/p.jpg?key=key','/test.jpg#part','//host/p.jpg',134, 'file.jpg'])
def test_sanitized_image_path(bad):
    assert not unique_match({'results':[dict(MOVIE,poster_path=bad)]},'movie','Nordlys',2007)


@pytest.mark.parametrize('credential',['c'*32,'fake_token.'+'k'*45])
def test_existing_key_or_token_read_only_and_fixed_host(tmp_path,credential):
    requests = []
    class Transport:
        def open(self, request, timeout):
            requests.append(request)
            assert timeout==5
            return io.BytesIO(b'{"results":[]}')
    api = Tmdb(tmp_path,opener=Transport())
    api.credential.write_text(json.dumps({'credential':credential}))
    before = api.credential.stat().st_mtime_ns
    api.search_posters('movie','Northern Light',2007,'da-DK')
    api.search_posters('tv','Nordlys',2010)
    for i,request in enumerate(requests):
        url = urlsplit(request.full_url)
        assert url.scheme=='https' and url.netloc=='api.themoviedb.org'
        assert url.path == ('/3/search/tv' if i else '/3/search/movie')
        params = parse_qs(url.query)
        assert params['query']==(['Nordlys'] if i else ['Northern Light'])
        assert params['include_adult']==['false']
        assert params['first_air_date_year' if i else 'primary_release_year']==(['2010'] if i else ['2007'])
        if len(credential)==32:
            assert params['api_key']==[credential] and not request.has_header('Authorization')
        else:
            assert request.get_header('Authorization')=='Bearer '+credential
            assert 'api_key' not in params
    for args in [('movie','bad/path',2007),('movie','bad\\path',2007),('movie','bad?path',2007),('other','Night',2010),('tv','Nordlys',True)]:
        with pytest.raises(MetadataError):api.search_posters(*args)
    assert len(requests)==2 and before==api.credential.stat().st_mtime_ns


def test_new_and_upgrade_cache_dedup_without_tracker_or_changes_to_credentials(tmp_path):
    root = tmp_path/'cover-cache'
    root.mkdir()
    with sqlite3.connect(root/'public-artwork.sqlite') as db:
        db.execute('CREATE TABLE artwork (hash TEXT PRIMARY KEY, name TEXT NOT NULL, retry REAL NOT NULL, metadata TEXT)')
        db.execute("INSERT INTO artwork VALUES('old','prior',10,'{}')")
    async def qbit(*args, **kwargs):
        return httpx.Response(200,json=[{'hash':'a'*40, 'name':TITLE}])
    async def download(url,path):
        assert url == 'https://image.tmdb.org/t/p/w342/test_a123.jpg'
        path.write_bytes(SAMPLE)
    covers = Covers(tmp_path, lambda _:[], None, qbit)
    api = Api()
    films = covers.public.films
    assert films.lookup(TITLE)=={}
    films.tmdb = api
    covers.download = download
    asyncio.run(covers.tick())
    assert films.lookup('Private Name/'+TITLE) == {'coverPending':True}
    assert len(films.pending)==1
    assert asyncio.run(films.tick())
    assert api.calls==[('movie','Northern Light',2007,'da-DK')]
    result = films.lookup(TITLE)
    assert result['cover_source']=='TMDB' and result['cover_link']=='https://www.themoviedb.org/movie/127'
    assert 'Private' not in str(result) and 'image.tmdb.org' not in str(result)
    assert not covers.path('a'*40).exists()
    assert not covers.public.metadata('a'*40)
    path = covers.path(result['cover'].split('/')[-1])
    assert path.read_bytes()==SAMPLE
    for _ in range(2):
        second = Covers(tmp_path,lambda _:[],None,qbit)
        assert second.public.metadata('old')=={}
        assert second.public.films.lookup(TITLE)==result
        assert not asyncio.run(second.public.films.tick())
    path.unlink()
    assert films.lookup(TITLE).get('coverPending')


def test_negative_cache_retry_and_worker_recovery(tmp_path,caplog):
    covers = Covers(tmp_path,None,None,None)
    api = Api()
    api.rows = []
    films = covers.public.films
    films.tmdb = api
    assert films.lookup(TITLE)['coverPending']
    asyncio.run(films.tick())
    new = Covers(tmp_path,None,None,None).public.films
    new.tmdb = api
    assert new.lookup(TITLE)=={} and not asyncio.run(new.tick())
    new.refresh(TITLE)
    def unavailable(*args):
        raise RuntimeError('private_details_should_never_be_logged')
    api.search_posters = unavailable
    assert asyncio.run(new.tick())
    assert not new.active and not new.pending and 'private_details' not in caplog.text
    assert new.lookup(TITLE)=={}


def test_authenticated_original_cover_takes_precedence_and_pack_is_independent(tmp_path):
    app = create_app(tmp_path,'http://testserver')
    films = app.state.public_covers.films
    assert films is app.state.conversions.artwork
    assert films.tmdb is app.state.native_uploader.helper.metadata.tmdb
    films.tmdb = Api()
    async def download(url,path):
        path.write_bytes(SAMPLE)
    films.covers.download=download
    manager = app.state.conversions
    identifier='f'*40
    films.covers.path(identifier).write_bytes(SAMPLE)
    assert manager.film(TITLE,source=identifier)['cover'].endswith(identifier)
    assert not films.pending
    entries=[dict(name=TITLE,index=1,size=40),dict(name='Summer.2012.mkv',index=4,size=40)]
    assert manager.video_choices(identifier,entries)[0]['film'].get('coverPending')
    asyncio.run(films.tick())
    info=manager.video_choices(identifier,entries)[0]['film']
    assert info['cover_source']=='TMDB' and not info['cover'].endswith(identifier)
    client = TestClient(app)
    assert client.get(info['cover']).status_code==401
    login_for_history(client)
    assert client.get(info['cover']).content==SAMPLE
    assert client.get(info['cover']).headers['content-type']=='image/jpeg'


def test_read_only_download_list_fills_missing_poster_but_keeps_tracker_image(tmp_path):
    from test_app import sign_in
    def handler(request):
        if request.url.path == "/api/v2/auth/login":
            return httpx.Response(200, text="Ok.")
        assert request.url.path == "/api/v2/torrents/info"
        return httpx.Response(200,json=[
            {"hash":"a"*40,"name":TITLE,"progress":.4},
            {"hash":"b"*40,"name":TITLE,"progress":1}])
    app=create_app(tmp_path,"http://testserver",qbit_password="test",transport=httpx.MockTransport(handler))
    films=app.state.public_covers.films
    films.tmdb=Api()
    async def download(url,path):
        path.write_bytes(SAMPLE)
    films.covers.download=download
    films.covers.path("b"*40).write_bytes(SAMPLE)
    client=TestClient(app)
    sign_in(client)
    before=client.get("/api/torrents").json()
    assert "cover" not in before[0] and before[1]["cover"].endswith("b"*40)
    assert asyncio.run(films.tick())
    after=client.get("/api/torrents").json()
    assert after[1]==before[1] and after[0]["cover_source"]=="TMDB"
    assert after[0]["tracker_provider"] is None
    assert client.get(after[0]["cover"]).content==SAMPLE
    assert len(films.tmdb.calls)==1


@pytest.mark.parametrize('second_id,visible', [(127,True),(129,False)])
def test_english_alternative_must_match_the_same_localized_record(tmp_path,second_id,visible):
    covers = Covers(tmp_path,None,None,None)
    films = covers.public.films
    class Multi(Api):
        def search_posters(self, *args):
            self.calls.append(args)
            self.rows = [dict(MOVIE, original_title='Nordlicht', title='Nordlys') if args[-1]=='da-DK' else
                         dict(MOVIE, id=second_id, original_title='Nordlicht', title='Northern Light')]
            return {'results':self.rows,'total_pages':1}
    films.tmdb = Multi()
    async def download(url,path):
        path.write_bytes(SAMPLE)
    covers.download = download
    films.lookup(TITLE)
    asyncio.run(films.tick())
    assert [a[-1] for a in films.tmdb.calls] == ['da-DK','en-US']
    assert bool(films.lookup(TITLE).get('cover')) is visible
