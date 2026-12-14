"""Append a compatibility track without re-encoding the video or selected originals."""
import os
import re
import subprocess
import shutil
import time
from pathlib import Path
from mediaseed.conversion_options import selected_streams

TITLE='AC-3 · kompatibilitet'


def source_track(data,options=None):
    selected=selected_streams(data,'audio',options)
    selected=[s for s in selected if not (s.get('disposition',{}).get('comment') or s.get('disposition',{}).get('visual_impaired') or re.search(r'commentary|audio description|descriptive audio|kommentarspor|synstolkning',s.get('tags',{}).get('title',''),re.I))]
    if not selected:return None
    return next((s for s in selected if s.get('disposition',{}).get('default')),selected[0])


def extra_signature(data,options=None):
    source=source_track(data,options)
    if source is None:return None
    return ('ac3',source.get('tags',{}).get('language','und'),min(6,source['channels']),TITLE,0,0)


def append_ac3(data,target,options=None,cancelled=lambda:False):
    source=source_track(data,options)
    if source is None:
        if any(s['codec_type']=='audio' for s in data['streams']):
            raise ValueError('Ingen hovedlyd valgt til AC-3; kommentarspor kan ikke bruges som kilde')
        return
    selected=selected_streams(data,'audio',options)
    target=Path(target)
    audio=target.with_suffix('.ac3.mka');merged=target.with_suffix('.audio.mkv')
    def run(args,allowed=(0,)):
        from mediaseed.conversion_worker import terminate
        with target.with_suffix('.audio.log').open('a') as log:
            child=subprocess.Popen(args,stdout=log,stderr=log,start_new_session=True,env={**os.environ,'LC_ALL':'C.UTF-8'})
            try:
                while child.poll() is None:
                    if cancelled():return False
                    if shutil.disk_usage(target.parent).free<1024**3:raise ValueError('Insufficient working space')
                    time.sleep(.2)
                if child.returncode not in allowed:raise ValueError('AC-3-lydsporet kunne ikke oprettes; originalen er bevaret.')
                return True
            finally:terminate(child)
    args=['ffmpeg','-nostdin','-v','error','-y','-i',str(target),'-map',f'0:a:{selected.index(source)}',
          '-map_metadata','-1','-map_chapters','-1','-c:a','copy' if source.get('codec_name')=='ac3' else 'ac3']
    if source.get('codec_name')!='ac3':
        args+=['-b:a','640k','-ar','48000','-ac',str(min(6,source['channels']))]
    args+=['-metadata:s:a:0','language='+source.get('tags',{}).get('language','und'),
           '-metadata:s:a:0','title='+TITLE,'-disposition:a:0','0',str(audio)]
    try:
        if not run(args):return
        # mkvmerge preserves the encoded HEVC/Dolby Vision bitstream and MKV metadata.
        if not run(['mkvmerge','-o',str(merged),str(target),'--default-track-flag','0:no',
                    '--forced-display-flag','0:no',str(audio)],allowed=(0,1)):return
        merged.replace(target)
    finally:
        audio.unlink(missing_ok=True);merged.unlink(missing_ok=True)
