"""Bounded HTTP reader for public artwork metadata (not torrent search)."""
from urllib.parse import urljoin, urlsplit
import httpx


async def fetch(url, params=None, limit=2 * 1024 * 1024):
    archive_download = url.startswith('https://archive.org/download/')
    async with httpx.AsyncClient(timeout=12, follow_redirects=False, trust_env=False) as client:
        for attempt in range(4):
            async with client.stream('GET', url, params=params) as response:
                if response.is_redirect and archive_download:
                    destination = urljoin(url, response.headers.get('location', ''))
                    address = urlsplit(destination)
                    if (attempt == 3 or address.scheme != 'https' or address.username or address.password
                            or address.port not in (None, 443) or not address.hostname
                            or not (address.hostname == 'archive.org' or address.hostname.endswith('.archive.org'))):
                        raise ValueError('Untrusted archive redirect')
                    url, params = destination, None
                    continue
                response.raise_for_status()
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    content.extend(chunk)
                    if len(content) > limit:
                        raise ValueError('Response too large')
                return bytes(content)
    raise ValueError('Too many redirects')
