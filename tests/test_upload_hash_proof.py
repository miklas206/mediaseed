import os
import pytest
from mediaseed.upload_hash_proof import verified_torrent, matches, identity
from mediaseed.upload_engine.upload_helper import make_torrent


def test_receipt_covers_whole_hashing_interval_and_single_file(tmp_path):
    a=tmp_path/'a.mkv';b=tmp_path/'b.nfo'
    a.write_bytes(b'video');b.write_bytes(b'nfo')
    def changing(files,name,announce,**kw):
        content=make_torrent(files,name,announce,**kw)
        stat=a.stat();a.write_bytes(b'other');os.utime(a,ns=(stat.st_atime_ns,stat.st_mtime_ns))
        return content
    with pytest.raises(ValueError,match='ændret'):
        verified_torrent(changing,[(a,a.name),(b,b.name)],'Movie','https://tracker.invalid/announce')
    content,proof=verified_torrent(make_torrent,[(a,a.name)],a.name,'https://tracker.invalid/announce',single_file=True)
    assert matches(proof,content,[(a.name,5)],[identity(a)])
    assert not matches(proof,content,[(b.name,5)],[identity(a)])
    assert not matches(proof,content+b'x',[(a.name,5)],[identity(a)])


@pytest.mark.parametrize('change', ['content', 'replace', 'metadata'])
def test_real_changes_still_invalidate_proof(tmp_path, change):
    path = tmp_path / 'video.mkv'
    path.write_bytes(b'video')

    def changing(files, name, announce, **kwargs):
        content = make_torrent(files, name, announce, **kwargs)
        before = path.stat()
        if change == 'replace':
            replacement = tmp_path / 'replacement'
            replacement.write_bytes(b'other')
            os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
            replacement.replace(path)
        elif change == 'content':
            path.write_bytes(b'other')
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        else:
            path.chmod(0o400)
        return content

    with pytest.raises(ValueError, match='ændret'):
        verified_torrent(changing, [(path, path.name)], path.name,
                         'https://tracker.invalid/announce', single_file=True)


def test_attribute_refresh_precedes_both_snapshots(tmp_path, monkeypatch):
    import mediaseed.upload_hash_proof as module
    path = tmp_path / 'video.mkv'
    path.write_bytes(b'video')
    events = []
    real_refresh = module.refresh_attributes

    def refresh(target):
        events.append('refresh')
        real_refresh(target)

    def make(*args, **kwargs):
        events.append('hash')
        return make_torrent(*args, **kwargs)

    monkeypatch.setattr(module, 'refresh_attributes', refresh)
    verified_torrent(make, [(path, path.name)], path.name,
                     'https://tracker.invalid/announce', single_file=True)
    assert events == ['refresh', 'hash', 'refresh']


def test_statx_unavailable_keeps_conservative_check(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import mediaseed.upload_hash_proof as module
    path = tmp_path / 'video.mkv'
    path.write_bytes(b'video')
    monkeypatch.setattr(module.ctypes, 'CDLL', lambda *a, **kw: SimpleNamespace())
    assert identity(path)['size'] == 5


def test_refresh_io_errors_are_not_hidden(tmp_path, monkeypatch):
    import ctypes
    import errno
    from types import SimpleNamespace
    import mediaseed.upload_hash_proof as module

    def failed(*args):
        ctypes.set_errno(errno.EIO)
        return -1

    monkeypatch.setattr(module.ctypes, 'CDLL', lambda *a, **kw: SimpleNamespace(statx=failed))
    with pytest.raises(OSError) as error:
        identity(tmp_path / 'video.mkv')
    assert error.value.errno == errno.EIO
