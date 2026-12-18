"""Bounded, metadata-only advice. No conversion or torrent mutation."""
import hashlib
import json
import subprocess
import time
from pathlib import Path

from mediaseed.conversion_quality import SCHEMA, comparison, describe, plan


def cache_key(entry):
    return hashlib.sha256(json.dumps([entry['path'],entry['identity']],sort_keys=True).encode()).hexdigest()


def metadata(path):
    response=subprocess.run(['ffprobe','-v','error','-threads','1','-protocol_whitelist','file','-format_whitelist',
        'matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,avi,mpegts,mpeg','-show_format','-show_streams','-of','json',str(path)],capture_output=True,text=True,check=True,timeout=60)
    return describe(json.loads(response.stdout))


def estimate(entry, data, target):
    size = entry['identity'][0]
    return {**plan(data, size, target), 'quality': comparison(data, size)}


def analyze_inventory(queue, roots, stopped):
    """Read only app-approved exact files. Never recurse over a media library."""
    from mediaseed.conversion import atomic, fingerprint
    try:inventory=json.loads((queue/'analysis-inventory.json').read_text())
    except (OSError,ValueError):return
    for entry in inventory.get('files',[])[:120]:
        if stopped():return
        target=queue/('analysis-'+cache_key(entry)+'.json')
        if target.exists():
            try:
                old=json.loads(target.read_text())
                if old.get('schema') == SCHEMA and (not old.get('error') or time.time()-old.get('at',0)<60):continue
            except (OSError,ValueError):pass
        path=Path(entry['path'])
        try:
            if not path.is_absolute() or path.resolve()!=path or not any(path.is_relative_to(r) for r in roots):raise ValueError('Unapproved analysis path')
            if fingerprint(path)!=entry['identity']:raise ValueError('Original changed')
            data=metadata(path)
            if fingerprint(path)!=entry['identity']:raise ValueError('Original changed')
            value={'metadata':data,'at':time.time()}
        except Exception:value={'error':'Kunne ikke læse videometadata. Originalen er uændret.','at':time.time()}
        atomic(target, {**value, 'schema': SCHEMA})
