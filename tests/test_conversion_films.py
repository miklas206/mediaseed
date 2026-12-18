"""Synthetic multi-video downloads. Nothing in this test contacts an outside service."""
import asyncio
import json
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException

from mediaseed.conversion import atomic
from mediaseed.conversion_advice import cache_key
from mediaseed.conversion_naming import output_name
from mediaseed.conversion_originals import OriginalRemoval
from mediaseed.conversion_titles import describe_files, identify, poster_identity
from test_conversion import setup, choice, HASH

ORDER = [2, 20, 14, 8, 26]
YEARS = [2007, 2009, 2011, 2014, 2017]


@pytest.fixture
def pack(setup):
    manager, root, queue, row, calls, db = setup
    row['name'] = 'Night.Sky.PENTALOGY.NORDiC.REMUX.2160p.DV.HDR'
    entries = [dict(name=f'Sidecar{i}.srt', progress=1, size=1) for i in range(27)]
    for index, year, subtitle in zip(ORDER, YEARS, ('', '.Moon.Rise', '.Late.Evening', '.Planets', '.Stars')):
        title = f'Night.Sky{subtitle}.{year}.NORDiC.REMUX.2160p.DV.HDR.HEVC.TrueHD.7.1-Test'
        name = f'{row["name"]}/{title}/{title}.mkv'
        file = root/name
        file.parent.mkdir(parents=True)
        file.write_bytes(b'v' * 1024)
        entries[index] = dict(name=name, progress=1, size=1024)

    async def qbit(path, method='GET', payload=None, files=None):
        assert method == 'GET'
        calls.append((path, method, payload))
        return httpx.Response(200, json=[row] if path.endswith('/info') else entries)

    manager.qbit = qbit
    assert asyncio.run(manager.analyze())['files'] == 5
    for entry in json.loads((queue/'analysis-inventory.json').read_text())['files']:
        atomic(queue/('analysis-'+cache_key(entry)+'.json'), {'metadata': {
            'duration': 8500, 'codec': 'hevc', 'height': 2160, 'audioBps': 400000, 'audioEstimated': False}})
    return manager, root, queue, row, calls, entries


def test_order_from_year_not_torrent_index_or_title_and_recovery(pack):
    manager, root, queue, row, calls, entries = pack
    videos = asyncio.run(manager.inspect(HASH))[2]
    choices = manager.video_choices(HASH, videos)
    assert [v['index'] for v in choices] == ORDER
    assert [v['film']['position'] for v in choices] == [1,2,3,4,5]
    assert [v['film']['releaseYear'] for v in choices] == YEARS
    assert choices[1]['film']['displayTitle'] == 'Night Sky Moon Rise'
    assert all(v['film']['chronological'] and v['film']['count']==5 for v in choices)
    assert all(v['name'] == entries[v['index']]['name'] for v in choices)
    assert 'identity' not in json.dumps(choices)
    assert {v['index']: v['film'] for v in choices} == {
        r['index']: r['film'] for r in manager.advice(30)['rows']}
    job = asyncio.run(manager.create(choice(indexes=ORDER)))
    assert [r['releaseYear'] for r in job['filmOrder']] == YEARS
    assert not manager.advice(30)['rows']
    request = queue/(job['id']+'.request.json')
    for _ in range(2):
        data = json.loads(request.read_text())
        assert [f['index'] for f in data['files']] == ORDER
        assert [f['name'] for f in data['files']] == [entries[i]['name'] for i in ORDER]
        assert not any('film' in f for f in data['files'])
        request.unlink()
        asyncio.run(manager.tick())
    assert all((root/entries[i]['name']).read_bytes() == b'v'*1024 for i in ORDER)


@pytest.mark.parametrize('bad', [[2,2],[8,9],[26,33],[-1]])
def test_accept_only_complete_unambiguous_selections(pack, bad):
    manager, *_ = pack
    with pytest.raises(HTTPException) as exc:
        asyncio.run(manager.create(choice(indexes=bad)))
    assert exc.value.status_code == 422
    assert not manager.records()


def test_completed_subset_stays_separate_and_cannot_delete_all_originals(pack):
    manager, root, queue, row, calls, entries = pack
    asyncio.run(manager.create(choice(indexes=[2])))
    job = manager.records()[0]
    target = Path(job['destination'])/output_name(job['files'][0])
    target.parent.mkdir(parents=True)
    target.write_bytes(b'converted')
    job['status'] = 'complete'
    manager.save(job)
    manager.clear_history()
    asyncio.run(manager.analyze())
    for rate in (20, 30, 40):
        films = manager.advice(rate)['rows']
        assert sorted(f['index'] for f in films) == sorted(ORDER[1:])
        assert {f['film']['position'] for f in films} == {2,3,4,5}
    with pytest.raises(HTTPException) as exc:
        asyncio.run(OriginalRemoval(manager).preview(job['id']))
    assert exc.value.status_code == 409 and 'andre videoer' in exc.value.detail
    assert all(method=='GET' for _,method,_ in calls)
    target.unlink()
    assert len(manager.advice(30)['rows']) == 5
    assert len(manager.records()) == 1


@pytest.mark.parametrize('path,expected,year', [
    ('Movies/1917.2019.2160p.mkv','1917',2019),
    ('Story.2049.2017.REMUX.mkv','Story 2049',2017),
    ('Night.2002/00001.m2ts','Night',2002),
    ('Summer (2023)/movie.mkv','Summer',2023),
    ('Night.Sky.2012/Night_Sky.1080p.mkv','Night Sky',2012),
    ('Summer.1990/Day.2013.NORDiC.REMUX.mkv','Day',2013),
    ('Title.S01E02.1080p.mkv','Title · S01E02',None),
    ('The.Moon.1080p.mkv','The Moon',None),
    ('Film.mkv','Film',None),
])
def test_display_title_without_path_or_release_suffix(path,expected,year):
    film = identify(path)
    assert film['displayTitle'] == expected and film['releaseYear'] == year


def test_repeated_titles_distinguish_editions():
    entries = [{'name': n, 'index':i} for i,n in enumerate(['Trip.2011.1080p.mkv','Trip.2011.720p.mkv'])]
    result = describe_files(entries)
    assert {r['variant'] for r in result.values()} == {r['name'] for r in entries}
    assert not any(r['chronological'] for r in result.values())


@pytest.mark.parametrize('text', [
    'No.Year.mkv', 'Movie.1998.mkv', 'Film.2002.mkv', 'Series.Collection.2001.mkv',
    'https://test.invalid?pass=123', 'Name@private.invalid.2009.mkv', 'Night.Sky.PENTALOGY.2017.mkv',
    'Private/Secret.2020.mkv', 'Shared\\Title.2022.mkv', 'a'*40+'.2010.mkv',
    'www.example.invalid.Title.2020.mkv', 'Title.2021.mkv?pass=hidden', 'Title.2020\nSecret',
])
def test_never_send_indeterminate_or_private_release_strings(text):
    assert poster_identity(text,torrent=True) is None


def test_local_library_readable_search_year_and_batch_order(pack,monkeypatch):
    from test_conversion_library import scan, add
    manager, root, queue, row, calls, entries = pack
    monkeypatch.setattr("mediaseed.conversion_library.metadata", lambda *args: {"codec": "hevc"})
    scan(manager, row["name"])
    listing = manager.library.listing("local", "first", order="year")
    assert [r["film"]["releaseYear"] for r in listing["rows"]] == YEARS
    found = manager.library.listing("local", "first", query="moon rise 2009")
    assert found["matches"] == 1 and found["rows"][0]["name"] == entries[20]["name"]
    assert "identity" not in str(found["rows"])
    result = add(manager, listing["rows"])
    jobs = {j["id"]: j for j in manager.records()}
    assert [jobs[i]["libraryPath"] for i in result["jobs"]] == [entries[i]["name"] for i in ORDER]
    assert all(method == "GET" for _,method,_ in calls)


def test_extras_are_available_without_reusing_or_numbering_the_movie_poster():
    entries = [dict(index=i,name=n) for i,n in enumerate([
        'Summer.2011/Extras/Cast interviews.mkv', 'Summer.2011/Summer.2011.2160p.mkv',
        'Summer.2011/Extras/Trailer.1999.mkv', 'Summer.2011/Summer.2011.sample.mkv',
        'Summer.2011/Bonus Features/Original ending.mkv'])]
    labels = describe_files(entries)
    assert len(labels) == 5
    assert labels[None,1] == {'displayTitle':'Summer','releaseYear':2011}
    for i in [0,2,3,4]:
        assert labels[None,i]['extra'] and 'count' not in labels[None,i]
        assert not poster_identity(entries[i]['name'])


def test_identical_leaf_names_remain_distinguishable():
    entries = [dict(index=i,name=f'Disc {i}/Recording.2002.mkv') for i in (0,1)]
    labels = describe_files(entries)
    assert labels[None,0]['variant'] != labels[None,1]['variant']
