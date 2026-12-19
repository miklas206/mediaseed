"""Session-owned qBittorrent searches; all plugin work runs inside MediaVPN."""
import asyncio
import base64
import re
import secrets
import time
from typing import Literal
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from mediaseed.cleanup import source_hashes
from mediaseed.search_probe import install_probe
from mediaseed.search_checks import install_checks, legacy_results, resolve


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
    install_checks(app, authorized, ready, owned, call)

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

    async def candidates(query, size):
        """One short, privately owned search without resetting a user's tabs."""
        from .search_checks import public_metadata

        nonlocal initialized
        async with lock:
            if len(jobs) >= 4:
                raise HTTPException(429, 'Search is busy')
            if not initialized:
                await call("reset", method="POST")
                initialized = True
            response = await call('start', {'pattern': query, 'plugins': 'MediaSeedPublic', 'category': 'all'}, 'POST')
            job = response.get("id")
            if type(job) is not int or any(j["id"] == job for j in jobs.values()):
                raise HTTPException(503, 'Search unavailable')
        try:
            params = dict(id=job, offset=0, limit=50, sort='seeders', direction='desc', minSeeders=1)
            for _ in range(10):
                async with lock:
                    result = await call('ranked', params)
                if result.get("status") != "Running":
                    break
                await asyncio.sleep(.8)
            matches = {}
            resolutions = 0
            for row in result.get("results", [])[:50]:
                if (not isinstance(row, dict) or row.get("publicPlugin") is not True
                        or type(row.get("nbSeeders")) is not int or row["nbSeeders"] <= 0):
                    continue
                # Some plugins report rounded sizes. Only the exact info
                # dictionary can authorize a helper, never this prefilter.
                if type(row.get("fileSize")) is int and abs(row["fileSize"] - size) > max(1024, size // 100):
                    continue
                try:
                    if row.get('topicMagnet'):
                        selected = {"publicPlugin": True, "magnet": row["topicMagnet"]}
                    else:
                        if resolutions >= 3:
                            continue
                        resolutions += 1
                        async with lock:
                            selected = await resolve(call, {"id": job}, row["index"],
                                (row["fileName"], row["siteUrl"], row.get("fileSize"), row["key"]))
                    key, _ = public_metadata(selected)
                    if key and len(key) == 40:
                        matches.setdefault(key, {"hash": key, "name": str(row["fileName"])[:300],
                            "source": str(row.get("engineName", ""))[:80], "seeders": row["nbSeeders"]})
                except (KeyError, ValueError, TypeError, IndexError, HTTPException):
                    continue
                if len(matches) >= 5:
                    break
            return list(matches.values())
        finally:
            async with lock:
                try:
                    await call('delete', {'id': job}, 'POST')
                except HTTPException:
                    pass

    app.state.public_candidates = candidates

    @app.get('/api/search/{token}')
    async def results(
        token: str,
        offset: int = Query(default=0, ge=0, le=10000),
        sort: Literal["original", "name", "source", "seeders", "leechers", "size"] = "original",
        direction: Literal["asc", "desc"] = "asc",
        minSeeders: int = Query(default=0, ge=0, le=9999999),
        retain: bool = False,
        zeroOnly: bool = False,
        session=Depends(authorized),
    ):
        state = await ready(session)
        caps = state.get("torrentCapabilities", [])
        ranked = "ranked-search" in caps
        async with lock:
            job = owned(token, session)
            query = {"id": job["id"], "offset": offset, "limit": 50,
                     "sort": sort, "direction": direction, "minSeeders": minSeeders}
            if zeroOnly:
                if not ranked or "search-zero" not in caps:
                    raise HTTPException(409, "Update MediaVPN to search for public results without seeders.")
                query["zeroOnly"] = True
            result = await call("ranked", query) if ranked else await legacy_results(call, query)
            if not isinstance(result, dict) or not isinstance(result.get("results"), list):
                raise HTTPException(503, 'Søgningen er ikke tilgængelig. Søg igen.')
            rows, displayed, sources = [], {}, {}
            for row in result["results"][:50]:
                index = row.get("index")
                key = row.get("key") if ranked else None
                if (type(index) is not int or not 0 <= index <= 10000 or index in displayed
                        or ranked and (not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key))):
                    raise HTTPException(503, 'Søgningen er ikke tilgængelig. Søg igen.')
                name, site = str(row.get("fileName", ""))[:500], str(row.get("siteUrl", ""))[:500]
                source = site or str(row.get("engineName", "qBittorrent"))[:80]
                # Display a hostname, never a provider's query, credentials or tracker key.
                try:
                    parsed = urlsplit(source)
                    host = parsed.hostname if parsed.scheme in {"http", "https"} else None
                except ValueError:
                    host = None
                label = host or (source if re.fullmatch(r"[\w. -]{1,100}", source) else "qBittorrent")
                rows.append({"index": index, "key": key, "name": name, "size": row.get("fileSize"),
                             "seeders": row.get("nbSeeders"), "leechers": row.get("nbLeechers"), "source": label,
                             "canMeasure": row.get("publicPlugin") is True if ranked else None,
                             "needsLookup": not bool(row.get("topicMagnet"))})
                displayed[index] = (name, site, row.get("fileSize"), key)
                sources[index] = {"publicPlugin": row.get("publicPlugin") is True, "topicMagnet": row.get("topicMagnet")}
            # A merged results page may straddle two native pages. Keep only
            # fingerprints from this one job and filter, never add URLs here.
            ordering = (sort, direction, minSeeders, zeroOnly)
            if ranked and retain and offset > 0 and job.get("ordering") == ordering:
                job["displayed"].update(displayed)
                job["sources"].update(sources)
            else:
                job["displayed"], job["sources"] = displayed, sources
            job["ordering"] = ordering
            total = result.get("total", len(rows))
            return {"results": rows, "status": result.get("status"), "total": total, "offset": offset,
                    "unfiltered": result.get("unfiltered", total), "truncated": bool(result.get("truncated")),
                    "automatic": ranked and "search-files" in caps}

    @app.post('/api/search/{token}/stop')
    async def stop(token: str, session=Depends(authorized)):
        await ready(session)
        async with lock:
            await call('stop', {'id': owned(token, session)['id']}, 'POST')
            return {'stopped': True}

    @app.post('/api/search/{token}/prepare')
    async def prepare(token: str, index: int = Query(ge=0, le=10000),
                      key: str | None = Query(default=None, pattern=r"^[a-f0-9]{64}$"), session=Depends(authorized)):
        await ready(session)
        async with lock:
            job = owned(token, session)
            proof = job.get("displayed", {}).get(index)
            if not proof or key is not None and key != proof[3]:
                raise HTTPException(409, "This result changed. Search again to check it.")
            reviewed = job.get("review")
            if (reviewed and reviewed[0] == index and job.get("displayed", {}).get(index) == reviewed[1]
                    and time.monotonic() - reviewed[2] <= 90):
                selected = reviewed[3]
            elif proof[3]:
                selected = await resolve(call, job, index, proof)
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
