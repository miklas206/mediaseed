"""Serve an origin-bound Userscripts installer without credentials."""
import json
from pathlib import Path
from urllib.parse import urlsplit, urlencode
from zipfile import ZipFile
from fastapi import HTTPException, Request, Response

STATIC = Path(__file__).with_name('static')
TRACKERS = ('https://nordicbytes.org', 'https://sagmire.org')

def validate_origin(value, host, scheme):
    value = value or scheme + '://' + host
    try:
        if len(value) > 2048 or any(ord(c) <= 32 or ord(c) == 127 for c in value) or any(c in value for c in '\\?#'):
            raise ValueError
        u = urlsplit(value)
        expected = urlsplit(u.scheme + '://' + host)
        default = 443 if u.scheme == 'https' else 80
        if u.port == 0 or u.scheme not in ('http', 'https') or u.username or u.password or u.path not in ('', '/') or not u.hostname:
            raise ValueError
        if (u.hostname, u.port or default) != (expected.hostname, expected.port or default):
            raise ValueError
        if any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789.:-[]' for c in u.netloc.lower()):
            raise ValueError
        return u.scheme + '://' + u.netloc.lower()
    except (ValueError, TypeError):
        raise ValueError('Brug denne MediaSeed-servers grundadresse.') from None

def build_userscript(origin):
    u = urlsplit(origin)
    origin = validate_origin(origin, u.netloc, u.scheme)
    install = origin + '/browser/mediaseed.user.js?' + urlencode({'origin': origin})
    host = '[' + u.hostname + ']' if ':' in u.hostname else u.hostname
    metadata = ['// ==UserScript==', '// @name MediaSeed · ' + u.netloc,
                '// @namespace ' + origin, '// @version 1.1.0',
                '// @description Send torrentlinks og RSS til MediaSeed fra Safari.',
                *['// @match ' + t + '/*' for t in TRACKERS],
                '// @match ' + u.scheme + '://' + host + '/*',
                '// @noframes', '// @inject-into content', '// @run-at document-idle',
                *['// @grant GM.' + g for g in ('getValue','setValue','deleteValue','listValues','openInTab')],
                '// @downloadURL ' + install, '// @updateURL ' + install, '// ==/UserScript==']
    with ZipFile(STATIC / 'extensions/mediaseed-safari-source.zip') as z:
        shared = z.read('common.js').decode() + '\n' + z.read('bridge.js').decode()
    runtime = (STATIC / 'safari-userscript.js').read_text()
    return '\n'.join(metadata) + '\n(async () => {\n' + shared + '\n' + runtime + '\nawait startMediaSeedUserscript(' + json.dumps(origin) + ');\n})().catch(() => console.warn("MediaSeed-scriptet kunne ikke starte. Genindlæs siden."));\n'

def install_safari(app):
    @app.get('/browser/mediaseed.user.js')
    def installer(request: Request):
        if len(request.query_params.getlist('origin')) > 1:
            raise HTTPException(400, 'Kun én serveradresse er tilladt.')
        try:
            origin = validate_origin(request.query_params.get('origin'), request.headers['host'], request.url.scheme)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        return Response(build_userscript(origin), media_type='text/javascript', headers={'Cache-Control':'no-store'})
