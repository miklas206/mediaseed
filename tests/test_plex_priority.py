"""Private Plex telemetry, fail-safe recovery and real process stop/resume."""
import json
import os
from pathlib import Path
import subprocess
import time
from unittest.mock import Mock
from xml.etree import ElementTree as ET

import pytest

from deploy import plex_priority as p
from deploy import install_plex_priority as installer


def xml(body=''):
    root = ET.fromstring('<MediaContainer>'+body+'</MediaContainer>')
    root.set('size',str(len(root)))
    return root


@pytest.mark.parametrize('body,transcode,expected',[
    ('','','idle'),
    ('<Video><Player state="playing"/></Video>','','playback'),
    ('<Video><Player state="playing"/><TranscodeSession videoDecision="copy" audioDecision="transcode"/></Video>','','playback'),
    ('<Video><Player state="buffering"/></Video>','','buffering'),
    ('<Video><Player state="paused"/></Video>','','playback'),
    ('<Video><Player state="playing"/><TranscodeSession videoDecision="transcode"/></Video>','','transcode'),
    ('<Video><Player state="playing"/></Video><Video><Player state="playing"/><Media videoDecision="transcode"/></Video>','','transcode'),
    ('','<TranscodeSession videoDecision="transcode"/>','transcode'),
    ('','<TranscodeSession complete="1" videoDecision="transcode"/>','idle'),
    ('<Video><Player state="playing"/><TranscodeSession/></Video>','','transcode'),
])
def test_plex(body,transcode,expected):
    assert p.classify(xml(body),xml(transcode))==expected


def test_bad_samples():
    assert p.classify(ET.fromstring('<MediaContainer size="1"/>'),xml())=='unknown'
    assert p.classify(xml(),ET.fromstring('<Error/>'))=='unknown'


def test_priority():
    policy=p.Policy()
    assert policy.choose('transcode',0)=='transcode'
    assert policy.choose('idle',7)=='transcode'
    assert policy.choose('playback',9)=='playback'
    assert policy.choose('idle',10)=='idle'
    for tool in p.TOOLS:
        assert p.fraction(tool,'idle')==0
    assert p.fraction('nvencc','transcode')==p.fraction('nvencc','buffering')==1
    assert 0<p.fraction('nvencc','playback')<p.fraction('nvencc','unknown')<1
    assert 0<p.fraction('ffmpeg','playback')<p.fraction('ffmpeg','transcode')<1
    assert p.fraction('mkvpropedit','transcode')==.25


def test_wrong_owner(monkeypatch):
    monkeypatch.setattr(p,'docker',lambda *args:'"/worker" true 123 other '+'a'*64)
    with pytest.raises(ValueError):
        p.inspect_container('worker','org.mediahub.mediaseed-converter')


def wait_state(path, expected):
    for _ in range(100):
        if p.stopped(path)==expected:
            return
        time.sleep(.01)
    pytest.fail('Unexpected process state')


@pytest.mark.skipif(not hasattr(os,'pidfd_open'),reason='Linux only')
def test_real_child_recovery(tmp_path):
    proc=subprocess.Popen(['sleep','30'])
    path=Path('/proc')/str(proc.pid)
    fd=os.pidfd_open(proc.pid)
    try:
        assert p.tool_of(path,Path('/proc')/str(os.getpid())) is None
        with pytest.raises(RuntimeError):
            with p.throttle(path,fd,tmp_path) as owned:
                assert owned
                wait_state(path,True)
                raise RuntimeError('interrupted')
        wait_state(path,False)
        with p.throttle(path,fd,tmp_path):
            wait_state(path,True)
            with p.throttle(path,fd,tmp_path) as owned:
                assert not owned
            wait_state(path,True)
            p.recover(tmp_path)
            wait_state(path,False)
        with p.throttle(path,fd,tmp_path):
            wait_state(path,True)
            marker=tmp_path/'stopped.json'
            record=json.loads(marker.read_text())
            record['start']='wrong'
            p.save(marker,record)
            p.recover(tmp_path)
            wait_state(path,True)
        wait_state(path,False)
        assert not (tmp_path/'stopped.json').exists()
    finally:
        os.close(fd)
        proc.kill()
        proc.wait()


def test_clean_reinstall_upgrade_rollback(tmp_path):
    folder=tmp_path/'service'
    units=tmp_path/'units'
    units.mkdir()
    run=Mock()
    source=tmp_path/'source'
    source.write_bytes(installer.SOURCE.read_bytes())
    def install():
        return installer.install(folder,units,run,source)
    assert install()
    run.reset_mock()
    assert not install()
    assert not any('restart' in c.args[0] for c in run.call_args_list)
    source.write_bytes(source.read_bytes()+b'\n# upgrade\n')
    assert install()
    old=(folder/'plex_priority.py').read_bytes()
    source.write_bytes(old+b'# broken start\n')
    run.side_effect=[None,None,RuntimeError('failed start'),None,None]
    with pytest.raises(RuntimeError):
        install()
    assert (folder/'plex_priority.py').read_bytes()==old
    (units/installer.UNIT).write_text('custom service')
    with pytest.raises(ValueError):
        install()
    assert (units/installer.UNIT).read_text()=='custom service'


def test_deadline_and_unknown_worker(monkeypatch):
    for version, limited in [('0.1.80',True), ('0.1.81',False), ('invalid',True)]:
        monkeypatch.setattr(p,'docker',lambda *args:version)
        assert p.deadline_limited('mkvpropedit') is limited
        assert not p.deadline_limited('ffmpeg')


def test_pause_until_idle_without_oscillating(monkeypatch,tmp_path):
    clock=[0]
    history=[]
    policy=p.Policy()
    policy.choose('transcode',0)
    samples=iter(['transcode','idle','transcode','idle','idle','idle','idle'])
    monkeypatch.setattr(p,'active_job',lambda *_:True)
    monkeypatch.setattr(p,'tool_of',lambda *_:'nvencc')
    monkeypatch.setattr(p,'plex_sample',lambda:next(samples))
    monkeypatch.setattr(p,'RUNTIME',tmp_path)
    monkeypatch.setattr(p.time,'monotonic',lambda:clock[0])
    def advance(seconds):
        history.append(clock[0])
        clock[0]+=seconds
    monkeypatch.setattr(p.time,'sleep',advance)
    p.keep_paused(None,None,'nvencc',policy)
    assert history==[0,2,4,6,8,10]
    assert p.fraction('nvencc',policy.choose('idle',12))==0
