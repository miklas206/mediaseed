"""Conservative film and series artwork using the existing server-side TMDB connection."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import sqlite3
import time
from collections import OrderedDict
from datetime import date
from threading import Lock

from mediaseed.conversion_titles import poster_identity
from mediaseed.covers import poster_url
from mediaseed.public_covers import title_key

MAX_PENDING = 180
MAX_RECORDS = 2048
NEGATIVE_TTL = 24 * 3600
ERROR_TTL = 15 * 60


def unique_match(results, kind, title, year):
    """Match the localized OR original title, and only the requested release year."""
    names = ('name', 'original_name') if kind == 'tv' else ('title', 'original_title')
    date = 'first_air_date' if kind == 'tv' else 'release_date'
    if (not isinstance(results, dict) or results.get('total_pages', 1) not in (0, 1)
            or not isinstance(results.get('results'), list) or len(results['results']) > 20):
        return None
    matches = {}
    key = title_key(title)
    for row in results['results']:
        if not isinstance(row, dict) or row.get('adult'):
            continue
        if key not in [title_key(row[name]) for name in names if isinstance(row.get(name), str)]:
            continue
        if year and not str(row.get(date, '')).startswith(f'{year}-'):
            continue
        identifier = row.get('id')
        if type(identifier) is not int or not 0 < identifier <= 2**53-1:
            return None
        # An alternative with no poster still makes this title ambiguous.
        path = row.get('poster_path')
        matches[identifier] = poster_url('https://image.tmdb.org/t/p/w342' + path) if isinstance(path, str) else None
    if len(matches) != 1:
        return None
    identifier, url = next(iter(matches.items()))
    return (identifier, url) if url else None


def _complete_page(result):
    """Only broaden or choose from a complete, internally consistent page."""
    if not isinstance(result, dict):
        return False
    rows = result.get('results')
    pages = result.get('total_pages')
    total = result.get('total_results', len(rows) if isinstance(rows, list) else None)
    page = result.get('page', 1)
    return (isinstance(rows, list) and len(rows) <= 20
            and type(page) is int and page == 1
            and type(pages) is int and (pages == 1 or (pages == 0 and not rows))
            and type(total) is int and total == len(rows))


def _nearby_movie(result, title, year):
    # Check uniqueness across ALL years before considering the distance.
    # An older remake or a second exact title without a poster is ambiguous.
    if not _complete_page(result):
        return None
    rows = result['results']
    if not all(isinstance(row, dict) for row in rows):
        return None
    match = unique_match(result, 'movie', title, None)
    if not match:
        return None
    candidates = [row for row in rows if row.get('id') == match[0]]
    if len(candidates) != 1:
        return None
    released = candidates[0].get('release_date')
    if not isinstance(released, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', released):
        return None
    try:
        actual = date.fromisoformat(released).year
    except ValueError:
        return None
    return match if abs(actual - year) <= 1 else None


def find_poster(tmdb, kind, title, year):
    """Keep the original request first. A year mismatch is a film-only retry."""
    def search(language, *, wider=False):
        if wider:
            return tmdb.search_posters(kind, title, year, language, omit_release_year=True)
        return tmdb.search_posters(kind, title, year, language)

    result = search('da-DK')
    wider = (kind == 'movie' and type(year) is int and _complete_page(result)
             and not result['results'])
    if wider:
        result = search('da-DK', wider=True)

    def choose(page):
        if wider:
            return _nearby_movie(page, title, year)
        return unique_match(page, kind, title, year)

    match = choose(result)
    if match:
        return match
    # Some movies have both a non-English original and a localized Danish title.
    # An English label may help only when the very same record comes back.
    if not _complete_page(result) or len(result['results']) != 1:
        return None
    row = result['results'][0]
    if (not isinstance(row, dict) or row.get('adult') or not row.get('poster_path')
            or type(row.get('id')) is not int):
        return None
    names = ('name', 'original_name') if kind == 'tv' else ('title', 'original_title')
    if any(isinstance(row.get(key), str) and title_key(row[key]) == title_key(title) for key in names):
        return None
    english = choose(search('en-US', wider=wider))
    if english and english[0] == row['id']:
        return english
    return None


def poster_key(identity):
    kind, title, year = identity
    return hashlib.sha256(f'mediaseed/poster/1/{kind}/{title_key(title)}/{year}'.encode()).hexdigest()


class FilmPosters:
    """One bounded worker. Lookup and library requests never wait for the network."""

    def __init__(self, public):
        self.covers = public.covers
        self.db = public.path
        self.tmdb = None
        self.lock = Lock()
        self.pending = OrderedDict()
        self.active = None
        with sqlite3.connect(self.db) as db:
            db.execute('CREATE TABLE IF NOT EXISTS film_posters (key TEXT PRIMARY KEY, tmdb INTEGER, retry REAL NOT NULL)')
            # Prior versions cached an empty exact-year lookup for a day.
            # Retry misses once on upgrade without touching hits or tracker art.
            if db.execute('PRAGMA user_version').fetchone()[0] == 0:
                db.execute('UPDATE film_posters SET retry=0 WHERE tmdb IS NULL')
                db.execute('PRAGMA user_version=1')
            rows = db.execute('SELECT key,tmdb,retry FROM film_posters ORDER BY rowid DESC LIMIT ?', (MAX_RECORDS,))
            self.cache = OrderedDict((key, (tmdb, retry)) for key, tmdb, retry in reversed(rows.fetchall()))

    def refresh(self, name):
        identity = poster_identity(name, torrent=True)
        if identity:
            key = poster_key(identity)
            with self.lock:
                if not self.cache.get(key, (None,))[0]:
                    self.cache.pop(key, None)
            self.lookup(name, torrent=True)

    def lookup(self, name, *, torrent=False, enqueue=True):
        identity = poster_identity(name, torrent=torrent)
        if not identity:
            return {}
        key = poster_key(identity)
        path = self.covers.path(key)
        with self.lock:
            identifier, retry = self.cache.get(key, (None, 0))
            if type(identifier) is int and identifier > 0 and path.is_file():
                return {'cover': '/api/covers/' + key, 'cover_source': 'TMDB',
                        'cover_link': f'https://www.themoviedb.org/{identity[0]}/{identifier}'}
            if not enqueue or (not identifier and retry > time.time()):
                return {}
            if self.active == key or key in self.pending:
                return {'coverPending': True}
            if self.tmdb and self.tmdb.configured() and len(self.pending) < MAX_PENDING:
                self.pending[key] = identity
                return {'coverPending': True}
        return {}

    def existing(self, identifier):
        path = self.covers.path(identifier)
        if path and path.is_file():
            return {'cover': '/api/covers/' + identifier.lower()}
        return {}

    def remember(self, key, identifier, retry):
        with self.lock:
            self.cache.pop(key, None)
            self.cache[key] = (identifier, retry)
            if len(self.cache) > MAX_RECORDS:
                self.cache.popitem(last=False)
        with sqlite3.connect(self.db, timeout=1) as db:
            db.execute('INSERT OR REPLACE INTO film_posters VALUES (?,?,?)', (key, identifier, retry))
            db.execute('DELETE FROM film_posters WHERE rowid <= (SELECT rowid FROM film_posters ORDER BY rowid DESC LIMIT 1 OFFSET ?)', (MAX_RECORDS,))

    async def tick(self):
        with self.lock:
            if self.active is not None or not self.pending:
                return False
            key, identity = self.pending.popitem(last=False)
            self.active = key
        try:
            identifier, retry = None, NEGATIVE_TTL
            try:
                match = await asyncio.to_thread(find_poster, self.tmdb, *identity)
                if match:
                    tmdb, url = match
                    path = self.covers.path(key)
                    await self.covers.download(url, path)
                    if path.is_file():
                        identifier = tmdb
                    else:
                        retry = ERROR_TTL
            except Exception as error:
                # Exceptions from an HTTP client may include a URL containing a key.
                logging.getLogger(__name__).warning('Poster lookup deferred (%s)', type(error).__name__)
                retry = ERROR_TTL
            await asyncio.to_thread(self.remember, key, identifier, time.time() + retry)
        finally:
            with self.lock:
                self.active = None
        return True

    async def run(self):
        while True:
            try:
                busy = await self.tick()
            except (OSError, sqlite3.Error):
                busy = False
            await asyncio.sleep(.45 if busy else 1)
