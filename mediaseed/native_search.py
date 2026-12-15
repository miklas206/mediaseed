"""Session-owned qBittorrent searches; all plugin work runs inside MediaVPN."""
import asyncio
import base64
import secrets
import time
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from mediaseed.cleanup import source_hashes
from mediaseed.search_probe import install_probe


class Search(BaseModel):
    model_config = ConfigDict(extra='forbid')
    query: str = Field(min_length=2, max_length=200)
    plugin: str = Field(default='enabled', pattern=r'^[A-Za-z0-9_]{1,80}$')


class Plugin(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(pattern=r'^[A-Za-z0-9_]{1,80}$')
    enabled: bool


def install_search(app, authorized, database, qbit, vpn_status):
    with database() as db:
        db.execute('CREATE TABLE IF NOT EXISTS torrent_sources (hash TEXT PRIMARY KEY, name TEXT NOT NULL, host TEXT NOT NULL)')
    jobs, lock = {}, asyncio.Lock()
    initialized = False

    def sources():
        with database() as db:
            return {r['hash']: {'name': r['name'], 'host': r['host']} for r in db.execute('SELECT * FROM torrent_sources')}
    app.state.torrent_sources = sources

    async def ready(session):
        if session.get('role') == 'viewer':
            raise HTTPException(403, 'Read-only app access')
        status = await vpn_status() if vpn_status else {}
        if not status.get('downloadsEnabled'):
            raise HTTPException(409, 'Forbind MediaSeed til en verificeret VPN for at bruge qBittorrents søgeplugins.')
        if 'native-search' not in status.get('torrentCapabilities', []):
            raise HTTPException(409, 'Opdatér MediaVPN for at aktivere qBittorrents søgeplugins i MediaSeed.')

        return status

    async def call(path, payload=None, method='GET'):
        response = await qbit('/api/v2/search/' + path, method, payload or {})
        if response.status_code >= 400:
            raise HTTPException(503, 'qBittorrent kunne ikke udføre søgningen. Prøv igen.')
        if not response.content:
            return {}
        try:
            return response.json()
        except ValueError:
            return {}

    def owned(token, session):
        job = jobs.get(token)
        if not job or job['owner'] != session['digest']:
            raise HTTPException(404, 'Søgningen findes ikke. Søg igen.')
        if time.monotonic() - job['created'] > 900:
            raise HTTPException(410, 'Søgningen er udløbet. Søg igen.')
        return job

    install_probe(app, authorized, ready, owned, call, lock)

    @app.get('/api/search/plugins')
    async def plugins(session=Depends(authorized)):
        await ready(session)
        rows = await call('plugins')
        if not isinstance(rows, list):
            raise HTTPException(503, 'qBittorrents søgeplugins er ikke tilgængelige.')
        return {'plugins': rows}

    @app.post('/api/search/plugins')
    async def bootstrap(session=Depends(authorized)):
        await ready(session)
        async with lock:
            return await call('bootstrap', method='POST')

    @app.put('/api/search/plugins')
    async def enable(body: Plugin, session=Depends(authorized)):
        await ready(session)
        if session.get('role') != 'administrator':
            raise HTTPException(403, 'Administrator access required')
        async with lock:
            await call('enablePlugin', {'names': body.name, 'enable': str(body.enabled).lower()}, 'POST')
            return {'plugins': await call('plugins')}

    @app.post('/api/search')
    async def start(body: Search, session=Depends(authorized)):
        nonlocal initialized
        await ready(session)
        async with lock:
            if not initialized:
                await call("reset", method="POST")
                initialized = True
            for token, job in list(jobs.items()):
                if job['owner'] == session['digest'] or time.monotonic() - job['created'] > 900:
                    await call('delete', {'id': job['id']}, 'POST')
                    del jobs[token]
            if len(jobs) >= 4:
                raise HTTPException(429, 'Der er allerede flere søgninger. Prøv igen om lidt.')
            result = await call('start', {'pattern': body.query.strip(), 'plugins': body.plugin, 'category': 'all'}, 'POST')
            if type(result.get('id')) is not int:
                raise HTTPException(503, 'qBittorrent startede ikke søgningen. Kontrollér søgeplugins.')
            token = secrets.token_hex(16)
            jobs[token] = {'id': result['id'], 'owner': session['digest'], 'created': time.monotonic()}
            return {'token': token}

    @app.get('/api/search/{token}')
    async def results(token: str, offset: int = Query(default=0, ge=0, le=10000), session=Depends(authorized)):
        await ready(session)
        async with lock:
            job = owned(token, session)
            result = await call('results', {'id': job['id'], 'offset': offset, 'limit': 50})
            if not isinstance(result.get('results'), list):
                raise HTTPException(503, 'Søgningen er ikke tilgængelig. Søg igen.')
            rows = []
            for index, row in enumerate(result['results'][:50]):
                rows.append({'index': offset + index, 'name': str(row.get('fileName', ''))[:500],
                             'size': row.get('fileSize'), 'seeders': row.get('nbSeeders'), 'leechers': row.get('nbLeechers'),
                             'source': str(row.get('siteUrl', row.get('engineName', 'qBittorrent')))[:500]})
            job['displayed'] = {offset + i: (str(row.get('fileName',''))[:500], str(row.get('siteUrl',''))[:500],row.get('fileSize'))
                                for i,row in enumerate(result['results'][:50])}
            return {'results': rows, 'status': result.get('status'), 'total': result.get('total', len(rows)), 'offset': offset}

    @app.post('/api/search/{token}/stop')
    async def stop(token: str, session=Depends(authorized)):
        await ready(session)
        async with lock:
            await call('stop', {'id': owned(token, session)['id']}, 'POST')
            return {'stopped': True}

    @app.post('/api/search/{token}/prepare')
    async def prepare(token: str, index: int = Query(ge=0, le=10000), session=Depends(authorized)):
        await ready(session)
        async with lock:
            job = owned(token, session)
            reviewed = job.get("review")
            if (reviewed and reviewed[0] == index and job.get("displayed", {}).get(index) == reviewed[1]
                    and time.monotonic() - reviewed[2] <= 90):
                selected = reviewed[3]
            else:
                selected = await call('resolve', {'id': job['id'], 'offset': index}, 'POST')
            try:
                if selected.get('magnet'):
                    from mediaseed.app import Magnet
                    magnet = Magnet(url=selected['magnet']).url
                    hashes = source_hashes(magnet=magnet)
                    result = {'magnet': magnet, 'name': str(selected.get('name', 'Torrent'))[:500]}
                else:
                    raw = base64.b64decode(selected['base64'], validate=True)
                    if len(raw) > 4 * 1024 * 1024:
                        raise ValueError('Oversized torrent')
                    hashes = source_hashes(content=raw)
                    result = {'base64': selected['base64'], 'name': 'qBittorrent-search.torrent'}
                host = urlsplit(str(selected.get('siteUrl', ''))).hostname or ''
            except (KeyError, ValueError, TypeError, IndexError):
                raise HTTPException(502, 'Søgepluginet kunne ikke hente en gyldig torrentfil.') from None
            if host and hashes:
                with database() as db:
                    for identifier in hashes:
                        db.execute('INSERT OR REPLACE INTO torrent_sources VALUES (?,?,?)', (identifier.lower(), host, host))
            return result
