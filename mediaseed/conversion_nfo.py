"""Private source documentation, never part of a worker request or torrent by default."""
import os
import stat
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, HTTPException, Response

LIMIT = 1024 * 1024


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS conversion_source_nfo (
        job TEXT NOT NULL, position INTEGER NOT NULL, video TEXT NOT NULL,
        name TEXT NOT NULL, content BLOB NOT NULL, PRIMARY KEY(job, position))""")


def capture(entries, path, video):
    if path.suffix.lower() != '.nfo' or path.is_symlink() or not path.is_file():
        return
    if len(entries) >= 20:
        raise HTTPException(409, 'Too many source NFO files. Choose fewer films.')
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size > LIMIT:
            raise HTTPException(409, 'A source NFO exceeds 1 MiB. Disable archiving or choose another film.')
        data = stream.read(LIMIT + 1)
        after = os.fstat(stream.fileno())
    if (len(data) != before.st_size or before.st_ctime_ns != after.st_ctime_ns
            or not os.path.samestat(after, path.stat(follow_symlinks=False))):
        raise HTTPException(409, 'A source NFO changed. Review the selection again.')
    entries.append((video, path.name, data))


def store(db, job, entries):
    db.executemany('INSERT INTO conversion_source_nfo VALUES (?,?,?,?,?)',
                   [(job, i, *row) for i, row in enumerate(entries)])


def archived(database, job, video):
    with database() as db:
        return db.execute('SELECT name,content FROM conversion_source_nfo WHERE job=? AND video=? ORDER BY position',
                          (job, video)).fetchall()


def install(app, authorized, manager):
    @app.get('/api/conversions/{identifier}/source-nfo/{position}')
    async def download(identifier: str, position: int, session=Depends(authorized)):
        if session.get('role') != 'administrator':
            raise HTTPException(403, 'Administrator access required')
        with manager.database() as db:
            row = db.execute("""SELECT name,content FROM conversion_source_nfo
                WHERE job=? AND position=? AND EXISTS
                (SELECT 1 FROM media_conversions WHERE id=job AND status='complete')""",
                (identifier, position)).fetchone()
        if not row:
            raise HTTPException(404, 'NFO not found')
        return Response(row[1], media_type='application/octet-stream', headers={
            'Content-Disposition': "attachment; filename*=UTF-8''" + quote(Path(row[0]).name, safe=''),
            'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})
