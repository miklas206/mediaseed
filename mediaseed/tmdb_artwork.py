"""Conservative film and series artwork using the existing server-side TMDB connection."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import sqlite3
import time
from collections import OrderedDict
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
                # The original title is included alongside the localized Danish name.
                result = await asyncio.to_thread(self.tmdb.search_posters, *identity, 'da-DK')
                match = unique_match(result, *identity)
                # Search results may use a localized title AND a third-language original.
                # Retry in English only for a single otherwise-unmatched candidate.
                rows = result.get('results') if isinstance(result, dict) else None
                if (not match and isinstance(rows, list) and len(rows) == 1
                        and isinstance(rows[0], dict) and not rows[0].get('adult')
                        and rows[0].get('poster_path') and result.get('total_pages') == 1):
                    result_en = await asyncio.to_thread(self.tmdb.search_posters, *identity, 'en-US')
                    english = unique_match(result_en, *identity)
                    if english and english[0] == rows[0].get('id'):
                        match = english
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
