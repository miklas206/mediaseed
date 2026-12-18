"""Read-only display names. Torrent paths, hashes and file indexes stay original."""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from pathlib import PurePosixPath

from mediaseed.public_covers import title_key

EXT = re.compile(r'\.(?:mkv|mp4|m4v|avi|mov|ts|m2ts|webm|iso|wmv|mpg|mpeg)$', re.I)
YEAR = re.compile(r'\b(?:18[89]\d|19\d\d|20\d\d)\b')
EPISODE = re.compile(r'\bS\d{1,3}(?:[ .-]?E\d{1,4}(?:-?E?\d{1,4})*)?\b', re.I)
TECH = re.compile(
    r'\b(?:\d{3,4}[ip]|[48]K|UHD|REMUX|Blu[ -]?Ray|WEB[ -]?(?:DL|Rip)|HDTV|HEVC|'
    r'HDR(?:10)?|DOVI|DV|AVC|BRRip|BDRip|DVDRip|[xh][ -]?26[45]|AV1|TrueHD|DTS|AAC)\b', re.I)
LANGUAGE = re.compile(r'(?:[ \[\]()-]+(?:NORDIC|MULTI|DANISH|DANSK|DUBBED|SUBBED|SUBS|ENG|ENGLISH))+$', re.I)
BUNDLE = re.compile(r'\b(?:collection|anthology|trilogy|tetralogy|quadrilogy|pentalogy|hexalogy|pack|box[ -]?set|saga|samling|komplet)\b', re.I)
GENERIC = re.compile(r'(?:movie|film|video|main|feature|title|track|stream|bdmv|cd|disc|disk|part|del|vts|file|clip|episode|ep|sample|bonus|extras?)(?:[ -]*\d+)*', re.I)
SUPPLEMENT = re.compile(r'(?:extras?|featurettes?|bonus(?:[ ._-]?(?:material|features?|content))?|samples?|trailers?|behind[ ._-]the[ ._-]scenes|deleted[ ._-]scenes|ekstramateriale)', re.I)
UNSAFE = re.compile(r'[@\\/?#=&%<>|\x00-\x1f\x7f]|(?:www|https?|magnet)\b|\b[a-f0-9]{24,}\b', re.I)


def _parse(stem):
    text = re.sub(r'\s+', ' ', re.sub('[._]+', ' ', stem)).strip()
    tech = TECH.search(text)
    episode = EPISODE.search(text)
    cut = min([m.start() for m in (tech, episode) if m] + [len(text)])
    base = text[:cut].strip(' ()[]-')
    # Preserve numeric titles like 1917 and future numbers such as 2049.
    years = [m for m in YEAR.finditer(base) if int(m[0]) <= date.today().year + 1
             and any(c.isalnum() for c in base[:m.start()])]
    year = years[-1] if years else None
    title = base[:year.start()].strip(' ()[]-') if year else base
    if year or tech or episode:
        title = LANGUAGE.sub('', title).strip(' ()[]-')
    code = re.sub(' ', '', episode[0]).upper() if episode else ''
    return title, int(year[0]) if year else None, code


def _generic(value):
    return not value or GENERIC.fullmatch(value) or (value.isdigit() and len(value) != 4)


def identify(name, *, torrent=False):
    """Derive a succinct label, never a path or a guessed catalogue entry."""
    raw = str(name or '')[:4096]
    path = PurePosixPath(raw)
    stem = EXT.sub('', path.name)
    extra = not torrent and (any(SUPPLEMENT.fullmatch(part) for part in path.parts[:-1])
                              or SUPPLEMENT.fullmatch(stem) or re.search(r'[._ -]sample$', stem, re.I))
    title, year, episode = _parse(stem)
    if extra:
        return {'displayTitle': re.sub(r'[._]+', ' ', stem).strip() or path.name, 'releaseYear': None, 'extra': True}
    generic = _generic(title)
    if not torrent and (generic or not year):
        parent, parent_year, parent_code = _parse(path.parent.name)
        if parent_year and not BUNDLE.search(parent) and not _generic(parent):
            if generic or title_key(title) == title_key(parent):
                title, year, episode = parent, parent_year, episode or parent_code
    if not title or (_generic(title) and not year and not episode):
        title = stem.strip() or path.name or 'Video'
    if episode and episode.casefold() not in title.casefold():
        title = title + ' · ' + episode
    result = {'displayTitle': title, 'releaseYear': year}
    if episode:
        result['episode'] = episode
    return result


def poster_identity(name, *, torrent=False):
    """Only send a plausible title and a year or an explicit series marker."""
    raw = str(name or '')
    if torrent and ('/' in raw or '\\' in raw):
        return None
    leaf = PurePosixPath(raw).name
    if not leaf or len(raw)>4096 or UNSAFE.search(leaf):
        return None
    info = identify(name, torrent=torrent)
    title = info['displayTitle'].split(' · ')[0]
    episode = info.get('episode')
    year = info['releaseYear']
    if (info.get('extra') or not year and not episode or _generic(title) or BUNDLE.search(title)
            or not 2 <= len(title) <= 144 or not title_key(title) or UNSAFE.search(title)
            or TECH.search(title) or EPISODE.search(title) or re.search(r'[\[\]{}]',title)):
        return None
    return ('tv' if episode else 'movie', title, year)


def film_order(row):
    info = row.get('film') or identify(row['name'])
    return (bool(info.get('extra')), info['releaseYear'] or 9999, info['displayTitle'].casefold(), row['index'])


def describe_files(entries):
    """Return labels by (hash, index) with stable positions in the full scan."""
    groups = defaultdict(list)
    result = {}
    for entry in entries:
        groups[entry.get('hash')].append(entry)
    for identifier, files in groups.items():
        labels = [dict(index=f['index'], film=identify(f['name']), name=f['name']) for f in files]
        seen = defaultdict(int)
        leaves = defaultdict(int)
        for row in labels:
            info = row['film']
            seen[(info['displayTitle'].casefold(),info['releaseYear'])] += 1
            leaves[PurePosixPath(row['name']).name.casefold()] += 1
        main = [row for row in labels if not row['film'].get('extra')]
        dated = len({row['film']['releaseYear'] for row in main if row['film']['releaseYear']}) >= 2
        for n, row in enumerate(sorted(labels, key=film_order), 1):
            info = row['film']
            if len(main) > 1 and not info.get('extra'):
                info.update(position=n, count=len(main), chronological=dated)
            if seen[(info['displayTitle'].casefold(),info['releaseYear'])]>1:
                path = PurePosixPath(row['name'])
                info['variant'] = str(path) if leaves[path.name.casefold()] > 1 else path.name
            result[identifier, row['index']] = info
    return result
