"""Conservative title/year artwork matches, independent of tracker evidence."""
import json
import logging
import re
import sqlite3
import time
import unicodedata
from urllib.parse import urlsplit

from mediaseed.public_search import fetch


def title_key(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', value).casefold() if c.isalnum())


def release_title(value):
    name = re.sub(r'\.(mkv|mp4|avi|m4v|ts|iso)$', '', str(value), flags=re.I)
    name = re.sub(r'[._]+', ' ', name)
    marker = re.search(r'\b((?:19|20)\d{2}|S\d{1,3}(?:E\d{1,3})?|\d{3,4}p|2160|1080|720|BluRay|WEB[ -]?DL|WEBRip|REMUX|HDTV)\b', name, re.I)
    title = name[:marker.start()] if marker else name
    title = title.strip(' []()-')
    year = marker.group(0) if marker and re.fullmatch(r'(19|20)\d{2}', marker.group(0)) else None
    series = bool(re.search(r'\bS\d{1,3}(?:E\d{1,3})?\b', name, re.I))
    return title, year, series


def artwork_url(value):
    if not isinstance(value, str) or len(value) > 1500:
        return None
    try:
        url = urlsplit(value)
        if url.scheme != 'https' or url.username or url.password or url.port or url.query or url.fragment:
            return None
        if re.fullmatch(r'is[1-9]-ssl\.mzstatic\.com', url.netloc) and url.path.startswith('/image/thumb/') and re.fullmatch(r'[A-Za-z0-9/_.%+-]+', url.path):
            return value
        if url.netloc == 'static.tvmaze.com' and re.fullmatch(r'/uploads/images/(medium_portrait|original_untouched)/\d+/\d+\.jpg', url.path):
            return value
    except ValueError:
        pass
    return None


async def match(name):
    title, year, series = release_title(name)
    if len(title) < 2 or (not series and not year):
        return None
    if series:
        data = json.loads(await fetch('https://api.tvmaze.com/search/shows', {'q': title}))
        matches = []
        for entry in data[:20]:
            row = entry.get('show', {})
            if title_key(row.get('name', '')) != title_key(title) or (year and str(row.get('premiered', ''))[:4] != year):
                continue
            poster = artwork_url((row.get('image') or {}).get('original'))
            if poster and type(row.get('id')) is int:
                matches.append({'url': poster, 'source': 'TVmaze', 'link': 'https://www.tvmaze.com/shows/' + str(row['id'])})
    else:
        data = json.loads(await fetch('https://itunes.apple.com/search', {'term': title, 'entity': 'movie', 'limit': 20, 'country': 'us'}))
        matches = []
        for row in data.get('results', [])[:20]:
            if title_key(row.get('trackName', '')) != title_key(title) or (year and str(row.get('releaseDate', ''))[:4] != year):
                continue
            poster = artwork_url(row.get('artworkUrl100'))
            if poster and type(row.get('trackId')) is int:
                matches.append({'url': poster, 'source': 'Apple iTunes', 'link': 'https://itunes.apple.com/movie/id' + str(row['trackId'])})
    # Different editions or remakes must not produce an arbitrary match.
    return matches[0] if len(matches) == 1 else None


class PublicCovers:
    def __init__(self, covers):
        self.covers = covers
        self.path = covers.root / 'public-artwork.sqlite'
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE IF NOT EXISTS artwork (hash TEXT PRIMARY KEY, name TEXT NOT NULL, retry REAL NOT NULL, metadata TEXT)')
        self.path.chmod(0o600)
        from mediaseed.tmdb_artwork import FilmPosters
        self.films = FilmPosters(self)

    def metadata(self, identifier):
        with sqlite3.connect(self.path) as db:
            row = db.execute('SELECT metadata FROM artwork WHERE hash=?', (identifier,)).fetchone()
        return json.loads(row[0]) if row and row[0] else None

    def clear_metadata(self, identifier):
        with sqlite3.connect(self.path) as db:
            db.execute('UPDATE artwork SET metadata=NULL WHERE hash=?', (identifier,))

    def metadata_many(self, identifiers):
        identifiers = list(identifiers)[:500]
        if not identifiers:
            return {}
        with sqlite3.connect(self.path) as db:
            rows = db.execute('SELECT hash,metadata FROM artwork WHERE hash IN (' + ','.join('?' for _ in identifiers) + ') AND metadata IS NOT NULL', identifiers)
            return {identifier: json.loads(metadata) for identifier, metadata in rows}

    def request_refresh(self, torrent):
        identifier = torrent['hash'].lower()
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE IF NOT EXISTS manual_refresh (hash TEXT PRIMARY KEY, requested REAL NOT NULL)')
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT requested FROM manual_refresh WHERE hash=?', (identifier,)).fetchone()
            if row and time.time() - row[0] < 300:
                return False
            db.execute('INSERT OR REPLACE INTO manual_refresh VALUES (?,?)', (identifier, time.time()))
            db.execute('UPDATE artwork SET retry=0 WHERE hash=?', (identifier,))
        self.films.refresh(torrent.get('name', ''))
        return True

    async def run(self, torrents):
        budget = 3
        for torrent in torrents[:500]:
            identifier = str(torrent.get('hash', '')).lower()
            path = self.covers.path(identifier)
            name = str(torrent.get('name', ''))[:500]
            if path is None or path.is_file() or not name:
                continue
            # A tracker image on the original hash always wins. Public artwork
            # is independent of tracker, swarm and credit information.
            if self.films.lookup(name, torrent=True):
                continue
            with sqlite3.connect(self.path) as db:
                previous = db.execute('SELECT name,retry FROM artwork WHERE hash=?', (identifier,)).fetchone()
                if previous and previous[0] == name and previous[1] > time.time():
                    continue
                db.execute('INSERT OR REPLACE INTO artwork VALUES (?,?,?,NULL)', (identifier, name, time.time() + 86400))
            try:
                metadata = await match(name)
                if metadata:
                    await self.covers.download(metadata['url'], path)
                    if path.is_file():
                        with sqlite3.connect(self.path) as db:
                            db.execute('UPDATE artwork SET metadata=? WHERE hash=?', (json.dumps(metadata), identifier))
            except Exception as error:
                logging.getLogger(__name__).warning('Public artwork deferred (%s)', type(error).__name__)
            budget -= 1
            if not budget:
                break
