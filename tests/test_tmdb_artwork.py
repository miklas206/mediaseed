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
from mediaseed.tmdb_artwork import unique_match, find_poster, poster_key
from mediaseed.conversion_titles import poster_identity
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

    def search_posters(self, *args, **kwargs):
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


class YearApi(Api):
    def __init__(self, broad, strict=None, translated=None):
        super().__init__()
        self.strict = strict if strict is not None else self.page()
        self.broad = broad
        self.translated = translated

    @staticmethod
    def page(*rows, **fields):
        return {'results': list(rows), 'total_pages': 1, 'page': 1, 'total_results': len(rows), **fields}

    def search_posters(self, kind, title, year, language, *, omit_release_year=False):
        self.calls.append((kind, title, year, language, omit_release_year))
        if language == 'en-US':
            return self.translated
        return self.broad if omit_release_year else self.strict


@pytest.mark.parametrize('year', [2006, 2007, 2008])
def test_one_complete_title_match_within_one_year(year):
    api = YearApi(YearApi.page(MOVIE))
    assert find_poster(api, 'movie', 'Northern Light', year)[0] == MOVIE['id']
    assert api.calls == [('movie', 'Northern Light', year, 'da-DK', False),
                         ('movie', 'Northern Light', year, 'da-DK', True)]


@pytest.mark.parametrize('broad', [
    YearApi.page(), YearApi.page(MOVIE, dict(MOVIE, id=1, release_date='1980-11-22')),
    YearApi.page(MOVIE, dict(MOVIE, id=1, poster_path=None)),
    YearApi.page(MOVIE, MOVIE), YearApi.page(MOVIE, total_pages=2),
    YearApi.page(MOVIE, page=2), YearApi.page(MOVIE, total_results=2),
    YearApi.page(MOVIE, total_pages=False), YearApi.page(MOVIE, None),
    YearApi.page(dict(MOVIE, release_date='2008-05-06')),
    YearApi.page(dict(MOVIE, release_date='2004-03-01')),
    YearApi.page(dict(MOVIE, release_date='2007-02-29')),
    YearApi.page(dict(MOVIE, release_date='2007')), YearApi.page(dict(MOVIE, release_date=None)),
    YearApi.page(dict(MOVIE, adult=True)), YearApi.page(dict(MOVIE, poster_path=None)),
    YearApi.page(dict(MOVIE, poster_path='/../bad.jpg')), YearApi.page(dict(MOVIE,id=True)),
    YearApi.page(dict(MOVIE, original_title='Northern Lights')), {'results': [MOVIE]}, None
])
def test_no_guess_for_unverified_broader_matches(broad):
    api = YearApi(broad)
    assert find_poster(api,'movie','Northern Light',2006) is None
    assert len(api.calls) <= 3


@pytest.mark.parametrize('strict', [
    YearApi.page(MOVIE), YearApi.page(MOVIE, dict(MOVIE, id=2)),
    YearApi.page(dict(MOVIE, poster_path=None)), YearApi.page(dict(MOVIE, adult=True)),
    YearApi.page(total_pages=2), YearApi.page(total_results=1), {}, {'results': []},
    {'results': None, 'total_pages':1}
])
def test_broader_search_requires_empty_complete_year_results(strict):
    api = YearApi(YearApi.page(MOVIE), strict=strict)
    result = find_poster(api, 'movie','Northern Light',2007)
    assert bool(result) == (strict == YearApi.page(MOVIE))
    assert len(api.calls)==1


def test_empty_series_does_not_change_release_year():
    api = YearApi(YearApi.page(MOVIE))
    assert not find_poster(api,'tv','Northern Light',2006)
    assert api.calls==[('tv','Northern Light',2006,'da-DK',False)]


@pytest.mark.parametrize('translated_id', [127, 190])
def test_localized_title_across_years_requires_same_movie(translated_id):
    localized = dict(MOVIE,original_title='Nordlicht')
    other = dict(localized,title='Northern Light',id=translated_id)
    api = YearApi(YearApi.page(localized),translated=YearApi.page(other))
    result = find_poster(api,'movie','Northern Light',2006)
    assert bool(result) == (translated_id == MOVIE['id'])
    assert [r[-2:] for r in api.calls] == [('da-DK',False),('da-DK',True),('en-US',True)]


def test_broader_request_keeps_known_year_and_reuses_clean_title(tmp_path):
    requests = []
    class Transport:
        def open(self, request, timeout):
            requests.append(request)
            page = YearApi.page() if len(requests)==1 else YearApi.page(MOVIE)
            return io.BytesIO(json.dumps(page).encode())
    tmdb = Tmdb(tmp_path, opener=Transport())
    tmdb.credential.write_text(json.dumps({'credential':'f'*32}))
    identity = poster_identity('Northern in Light 2006 1080p HULU WEB-DL DDP 5 1 H 264-EXAMPLE',torrent=True)
    assert identity == ('movie','Northern in Light',2006)
    name = 'Northern Light 2006 1080p HULU WEB-DL DDP 5 1 H 264-EXAMPLE'
    assert find_poster(tmdb,*poster_identity(name,torrent=True))[0]==127
    assert len(requests)==2
    for i,request in enumerate(requests):
        url = urlsplit(request.full_url)
        assert url.netloc=='api.themoviedb.org' and url.path=='/3/search/movie'
        params=parse_qs(url.query)
        assert params['query']==['Northern Light'] and params['include_adult']==['false']
        assert params.get('primary_release_year')==(None if i else ['2006'])
    for kind,title,year in [('movie','Northern Light',None),('movie','bad/path',2007),('tv','Nordlys',2006)]:
        with pytest.raises(MetadataError):
            tmdb.search_posters(kind,title,year,omit_release_year=True)
    assert len(requests)==2


def test_one_time_retry_of_old_miss_preserves_prior_posters_and_new_cooldown(tmp_path):
    import time
    root=tmp_path/'cover-cache'
    root.mkdir()
    original='Northern.Light.2006.1080p.WEB-DL.mkv'
    key=poster_key(poster_identity(original))
    hit=poster_key(poster_identity(TITLE))
    old_retry=time.time()+83000
    with sqlite3.connect(root/'public-artwork.sqlite') as db:
        db.execute('CREATE TABLE film_posters (key TEXT PRIMARY KEY, tmdb INTEGER, retry REAL NOT NULL)')
        db.executemany('INSERT INTO film_posters VALUES (?,?,?)', [(key,None,old_retry),(hit,127,old_retry)])
    covers=Covers(tmp_path,None,None,None)
    covers.path(hit).write_bytes(SAMPLE)
    films=covers.public.films
    assert films.lookup(TITLE)['cover_source']=='TMDB'
    assert films.cache[hit]==(127,old_retry)
    films.tmdb=YearApi(YearApi.page())
    assert films.lookup(original)['coverPending'] and asyncio.run(films.tick())
    assert len(films.tmdb.calls)==2
    restarted=Covers(tmp_path,None,None,None).public.films
    restarted.tmdb=YearApi(YearApi.page(MOVIE))
    assert restarted.lookup(original)=={} and not asyncio.run(restarted.tick())
    assert not restarted.tmdb.calls
    assert restarted.lookup(TITLE)==films.lookup(TITLE)
    async def download(url,path):
        path.write_bytes(SAMPLE)
    restarted.covers.download=download
    restarted.refresh(original)
    assert asyncio.run(restarted.tick())
    assert restarted.lookup(original)['cover_source']=='TMDB'
    assert restarted.lookup(original)==Covers(tmp_path,None,None,None).public.films.lookup(original)
    assert restarted.lookup(original)['cover']!=restarted.lookup(TITLE)['cover']


def test_api_serves_matching_poster_after_retry_preserving_original_names(tmp_path):
    from test_app import sign_in
    name='Northern Light 2006 1080p HULU WEB-DL DDP 5 1 H 264-EXAMPLE'
    def handler(request):
        if request.url.path=='/api/v2/auth/login':
            return httpx.Response(200,text='Ok.')
        assert request.url.path=='/api/v2/torrents/info'
        return httpx.Response(200,json=[{'hash':ch*40,'name':name,'progress':.42} for ch in 'ab'])
    app=create_app(tmp_path,'http://testserver',qbit_password='test',transport=httpx.MockTransport(handler))
    client=TestClient(app)
    sign_in(client)
    films=app.state.public_covers.films
    films.tmdb=YearApi(YearApi.page(MOVIE))
    async def download(url,path):
        path.write_bytes(SAMPLE)
    films.covers.download=download
    films.covers.path('b'*40).write_bytes(SAMPLE+b'tracker')
    before=client.get('/api/torrents').json()
    assert 'cover' not in before[0] and before[1]['cover'].endswith('b'*40)
    assert asyncio.run(films.tick())
    after=client.get('/api/torrents').json()
    assert after[1]==before[1] and after[0]['name']==name
    assert after[0]['cover_link']=='https://www.themoviedb.org/movie/127'
    assert client.get(after[0]['cover']).content==SAMPLE
    assert TestClient(app).get(after[0]['cover']).status_code==401
    film=app.state.conversions.film(name+'.mkv', source='a'*40)
    assert film['cover']==after[0]['cover'] and film['releaseYear']==2006
    assert len(films.tmdb.calls)==2 and not films.pending
