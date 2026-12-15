"""Synthetic devices with competing claims, offline recovery and restart."""

import asyncio
import hashlib
import json
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from test_conversion import setup as setup  # noqa: PLC0414 - pytest fixture

from mediaseed.conversion import Conversions
from mediaseed.conversion_library import Add, Scan
from mediaseed.conversion_pc import GRACE, Heartbeat, Result, admin


def pair(broker, label="Spare computer"):
    new = broker.enroll(label)
    token = secrets.token_urlsafe(32)
    assert broker.join(new["code"], token)["id"] == new["id"]
    device = broker.device(token)
    broker.pulse(device, Heartbeat(ready=True, idle=True, encoder="cpu"))
    return device, token, new["code"]


@pytest.fixture
def ready(setup, monkeypatch):
    m, root, queue, _row, _calls, db = setup
    monkeypatch.setattr("mediaseed.conversion_pc_media.compatible", lambda file: True)
    monkeypatch.setattr(
        "mediaseed.conversion_library.metadata",
        lambda path, ident: {"totalBps": 100000000},
    )
    (root / "Other.mkv").write_bytes(b"O" * 80)
    ident, key, code = pair(m.pc)

    async def library():
        await m.library.start(Scan(location="local"))
        await m.library.task
        files = m.library.listing("local", "user")["rows"]
        return (
            await m.library.enqueue(
                Add(
                    location="local",
                    items=[f["id"] for f in files],
                    pc=ident,
                    destination="local",
                ),
                "user",
            )
        )["jobs"]

    ids = asyncio.run(library())
    assert len(ids) == 2
    assert not list(queue.glob("*.request.json"))
    return m, ident, ids, queue, key, code, db


def stale(m):
    with m.database() as db:
        db.execute("UPDATE conversion_pcs SET last=last-?", (GRACE + 2,))
        db.execute("UPDATE conversion_owners SET offered=offered-?", (GRACE + 2,))


def test_pair_once_hash_at_rest_and_no_viewer_or_cross_device_access(ready):
    m, ident, ids, queue, key, code, db = ready
    with pytest.raises(HTTPException):
        m.pc.join(code, secrets.token_urlsafe(32))
    with pytest.raises(HTTPException):
        admin({"role": "user"})
    with db() as sql:
        for secret in (key, code):
            assert secret not in json.dumps(
                sql.execute("SELECT * FROM conversion_pcs").fetchall()
            )
            assert secret not in json.dumps(m.pc.devices())
    other, _, _ = pair(m.pc, "Another")
    assert m.pc.claim(other) is None
    claim = m.pc.claim(ident)
    assert claim["id"] == ids[0]
    with pytest.raises(HTTPException):
        m.pc.transfer(other, ids[0], 0)
    with pytest.raises(HTTPException):
        m.pc.transfer(ident, ids[1], 0)
    assert set(claim) == {"id", "size", "bitrate", "block", "received"}
    assert not list(queue.glob("*.request.json"))
    m.pc.revoke(ident)
    with pytest.raises(HTTPException):
        m.pc.device(key)
    with pytest.raises(HTTPException):
        m.pc.transfer(ident, ids[0], 0)
    asyncio.run(m.tick())
    assert all(j["status"] == "error" for j in m.records())
    assert not list(queue.glob("*.request.json"))


def test_before_claim_only_server_can_start_an_offline_offer(ready):
    m, ident, ids, queue, *_ = ready
    asyncio.run(m.tick())
    assert not list(queue.glob("*.request.json"))
    stale(m)
    asyncio.run(m.tick())
    assert sorted(p.name.split(".")[0] for p in queue.glob("*.request.json")) == sorted(
        ids
    )
    m.pc.pulse(ident, Heartbeat(ready=True, idle=True, encoder="cpu"))
    assert m.pc.claim(ident) is None
    with pytest.raises(HTTPException):
        m.pc.transfer(ident, ids[0], 0)
    with pytest.raises(HTTPException):
        m.pc.fail(ident, ids[0])


def test_lost_connection_after_reservation_stays_exclusive_while_next_job_falls_back(
    ready,
):
    m, ident, ids, queue, key, _code, db = ready
    claim = m.pc.claim(ident)
    assert m.pc.claim(ident) == claim
    stale(m)
    other = Conversions(db, m.qbit, m.storage, m.cleanup, queue)
    asyncio.run(other.tick())
    assert [p.name for p in queue.glob("*.request.json")] == [ids[1] + ".request.json"]
    assert next(j for j in other.records() if j["id"] == ids[0])["pcOffline"]
    assert not (queue / (ids[0] + ".request.json")).exists()
    assert other.pc.device(key) == ident
    other.pc.pulse(
        ident,
        Heartbeat(
            ready=True,
            idle=False,
            encoder="cpu",
            job=ids[0],
            phase="encoding",
            progress=40,
        ),
    )
    assert other.pc.claim(ident) == claim
    asyncio.run(other.cancel(ids[0]))
    assert other.pc.claim(ident) is None
    assert not (queue / (ids[0] + ".request.json")).exists()
    with pytest.raises(HTTPException):
        other.pc.transfer(ident, ids[0], 0)


def test_claim_and_local_fallback_are_transactional(ready):
    m, ident, ids, queue, _key, _code, db = ready
    with db() as sql:
        sql.execute("UPDATE conversion_owners SET offered=offered-?", (GRACE + 4,))
        sql.execute("UPDATE conversion_pcs SET idle=0")
    barrier = threading.Barrier(2)

    def client():
        barrier.wait()
        m.pc.pulse(ident, Heartbeat(ready=True, idle=True, encoder="cpu"))
        return m.pc.claim(ident)

    def server():
        barrier.wait()
        return m.pc.decide(ids[0], True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(client), pool.submit(server)
        claim, state = a.result(), b.result()
    asyncio.run(m.tick())
    owners = [m.pc.decide(i, True)["state"] for i in ids]
    assert owners.count("claimed") == 1
    assert claim["id"] == ids[owners.index("claimed")]
    assert not (queue / (claim["id"] + ".request.json")).exists()
    if state["state"] == "server":
        assert (queue / (ids[0] + ".request.json")).exists()


def test_resumable_chunks_verify_length_and_reject_wrong_or_stale_blocks(ready):
    m, device, _ids, queue, _key, _code, _db = ready
    job = m.pc.claim(device)
    ident = job["id"]
    assert m.pc.transfer(device, ident, 0) == b"O" * 80
    assert m.pc.transfer(device, ident, 0, b"part") == 4
    assert m.pc.transfer(device, ident, 0, b"part") == 4
    with pytest.raises(HTTPException):
        m.pc.transfer(device, ident, 0, b"evil")
    with pytest.raises(HTTPException):
        m.pc.transfer(device, ident, 6, b"gap")
    assert m.pc.claim(device)["received"] == 4
    assert m.pc.transfer(device, ident, 4, b"two") == 7
    receipt = Result(size=7, sha256=hashlib.sha256(b"parttwo").hexdigest())
    assert m.pc.finish(device, ident, receipt)["accepted"]
    assert m.pc.finish(device, ident, receipt)["accepted"]
    with pytest.raises(HTTPException):
        m.pc.transfer(device, ident, 0, b"part")

    async def run():
        await m.tick()
        await m.pc.close()
        await m.tick()

    asyncio.run(run())
    assert next(j for j in m.records() if j["id"] == ident)["status"] == "error"
    assert not list(queue.glob("*.request.json"))
    asyncio.run(m.cancel(ident))
    assert (m.storage.downloads / "Other.mkv").read_bytes() == b"O" * 80


def test_no_local_gpu_never_invents_a_local_assignment(ready):
    m, device, ids, queue, *_ = ready
    (queue / "worker.json").unlink()
    stale(m)
    asyncio.run(m.tick())
    assert not list(queue.glob("*.request.json"))
    assert m.pc.decide(ids[0], False)["state"] == "offered"
    m.pc.pulse(device, Heartbeat(ready=True, idle=False, encoder="nvidia"))
    assert m.pc.claim(device) is None
    m.pc.pulse(device, Heartbeat(ready=True, idle=True, encoder="nvidia"))
    assert m.pc.claim(device)["id"] == ids[0]


@pytest.mark.parametrize("when", ["before-claim", "during-transfer"])
def test_changed_source_cannot_loop_or_block_next_job(ready, when):
    m, device, ids, queue, *_ = ready
    original = m.storage.downloads / "Other.mkv"
    if when == "during-transfer":
        assert m.pc.claim(device)["id"] == ids[0]
    original.write_bytes(b"replacement")
    if when == "before-claim":
        assert m.pc.claim(device) is None
    else:
        with pytest.raises(HTTPException):
            m.pc.transfer(device, ids[0], 0)
    asyncio.run(m.tick())
    item = next(j for j in m.records() if j["id"] == ids[0])
    assert item["status"] == "error" and item["pcPhase"] == "changed"
    assert m.pc.claim(device)["id"] == ids[1]
    stale(m)
    asyncio.run(m.tick())
    assert not list(queue.glob("*.request.json"))
    asyncio.run(m.cancel(ids[0]))
    assert original.read_bytes() == b"replacement"


def test_api_keeps_browser_and_pc_credentials_separate(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from test_publication import Fixture

    from mediaseed.conversion_pc_package import windows_zip

    fixture = Fixture(tmp_path, monkeypatch)
    c = fixture.client()
    root = "/api/conversions/pcs"
    device = "/api/conversion-worker"
    assert c.get(root + "/windows.zip").content == windows_zip()
    entry = c.post(root, json={"name": "Test PC"}).json()
    assert entry["code"] not in c.get(root).text
    header = {"Authorization": "Bearer " + entry["code"]}
    url = device + "/join"
    key = secrets.token_urlsafe(32)
    data = {"key": key}
    assert c.post(url, headers=header, json=data).status_code == 403
    assert (
        TestClient(c.app, base_url="http://seed.example")
        .post(url, headers=header, json=data)
        .status_code
        == 403
    )
    worker = TestClient(c.app, base_url="https://seed.example")
    assert (
        worker.post(
            url, headers={**header, "Origin": "https://seed.example"}, json=data
        ).status_code
        == 403
    )
    assert worker.post(url, headers=header, json=data).json()["id"] == entry["id"]
    assert worker.post(url, headers=header, json=data).status_code == 401
    worker.headers["Authorization"] = "Bearer " + key
    pulse = {"idle": True, "ready": True, "encoder": "cpu"}
    assert worker.post(device + "/heartbeat", json=pulse).status_code == 200
    assert worker.get(root).status_code == 401
    assert c.delete(root + "/" + entry["id"]).is_success
    assert worker.post(device + "/heartbeat", json=pulse).status_code == 401
    expired = c.post(root, json={"name": "Expired"}).json()
    with c.app.state.conversions.database() as db:
        db.execute("UPDATE conversion_pcs SET expires=0")
    assert (
        worker.post(
            url, headers={"Authorization": "Bearer " + expired["code"]}, json=data
        ).status_code
        == 401
    )
    assert c.get(root).json()["devices"] == []
    for role in ["user", "viewer"]:
        fixture.role = role
        browser = fixture.client()
        assert browser.get(root).status_code == 403
        assert browser.get(root + "/windows.zip").status_code == 403
        assert browser.post(root, json={"name": "Test"}).status_code == 403
