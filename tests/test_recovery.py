"""Synthetic stalled downloads, split copies and private site controls."""
import asyncio
import base64
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from fastapi import FastAPI, Header, HTTPException
from fastapi.testclient import TestClient
import httpx
import pytest

from mediaseed.cleanup import source_hashes
from mediaseed.recovery import Preferences, Recovery, install_recovery
from mediaseed.recovery_proof import helper_file, layout, query_name
from mediaseed.storage import Storage
from mediaseed.update_gate import UpdateGate

DATA = [bytes([n]) * 16384 for n in range(1, 5)]
SHA = [hashlib.sha1(piece, usedforsecurity=False).hexdigest() for piece in DATA]
SIZE = sum(map(len, DATA))
LAYOUT = layout(SIZE, 16384, SHA)
SITE = {"id": "test", "api_key": "test-key", "name": "Private Test", "provider": "nordicbytes"}
TRACKER = "https://t.nordicswarm.org/announce/secret"


def enc(v):
    if type(v) is bytes:
        return str(len(v)).encode() + b":" + v
    if type(v) is int:
        return b"i%d" % v + b"e"
    if isinstance(v, list):
        return b"l" + b"".join(map(enc, v)) + b"e"
    return b"d" + b"".join(enc(k) + enc(v[k]) for k in sorted(v)) + b"e"


def torrent(name=b"extra.bin", private=False, info=None, outer=None):
    raw = enc({b"info": {b"name": name, b"length": SIZE, b"piece length": 16384,
                         b"pieces": bytes.fromhex("".join(SHA)), **({b"private": 1} if private else {}), **(info or {})},
               **({b"announce": TRACKER.encode()} if private else {}), **(outer or {})})
    return raw, source_hashes(content=raw)[0]


RAW, PUBLIC = torrent()
PRIVATE_RAW, PRIVATE = torrent(private=True)
_, TARGET = torrent(b"target.bin")
_, LOCAL = torrent(b"local.bin")


def row(key=TARGET, added=11, private=False, **changes):
    return {**dict(hash=key, infohash_v1=key, has_metadata=True, private=private,
                   tracker=TRACKER if private else "", dlspeed=0, amount_left=SIZE // 2, completed=SIZE // 2,
                   num_seeds=0, added_on=added, state="stalledDL", progress=.5, name="Synthetic.1080p.mkv",
                   save_path="/downloads", download_path="/downloads/.incomplete", total_size=SIZE, size=SIZE), **changes}


class Lab:
    def __init__(self, path):
        self.database = lambda: sqlite3.connect(path / "test.sqlite")
        self.storage = Storage(path, "[]")
        self.app = FastAPI()
        self.app.state.update_gate = UpdateGate()
        self.listing = {TARGET: row()}
        self.states = {TARGET: [2, 2, 0, 0], LOCAL: [0, 0, 2, 2], PUBLIC: [0] * 4, PRIVATE: [0] * 4}
        self.calls = []
        self.free = 100
        self.valid = True
        self.dht = True
        self.sites = [dict(SITE)]
        self.public = []
        self.app.state.public_candidates = AsyncMock(side_effect=lambda *args: self.public)
        self.attrs = dict(name="Synthetic copy", info_hash=PRIVATE, size=SIZE, seeders=7)
        self.accounts = AsyncMock(side_effect=lambda *args: [dict(id="test", status="ok", checkedAt=time.time(),
                                  globalEvents=[], stats=dict(uploaded=10**11, downloaded=10**9))])
        self.tracker = AsyncMock(return_value={"results": [{"id": "1", "proof": "test", "size": SIZE, "seeders": 3}]})
        self.attrs_call = AsyncMock(side_effect=lambda *args: (self.sites[0], {**self.attrs, "freeleech": self.free}))
        self.file = AsyncMock(side_effect=lambda *args: (PRIVATE_RAW, {**self.attrs, "freeleech": self.free}))
        self.clean = SimpleNamespace(lock=asyncio.Lock())
        self.credit = SimpleNamespace(lock=asyncio.Lock(), _request=self.client)
        self.result = {"status": "verified", "confirmed": 32768, "offered": 32768}
        self.peer_count = 0

        def auth(x_user: str = Header(default="operator"), x_role: str = Header(default="administrator")):
            return dict(digest=x_user, role=x_role)

        self.args = (self.database, self.client, self.vpn, self.storage, self.clean, self.credit, lambda: self.sites,
                     self.tracker, self.file, self.accounts, self.attrs_call)
        self.worker = install_recovery(self.app, auth, *self.args)

    async def vpn(self):
        return dict(downloadsEnabled=self.valid, vpn="verified", torrentCapabilities=["verified-exchange", "partial-exchange"])

    async def client(self, path, method="GET", payload=None, files=None):
        self.calls.append((path, method, payload))
        key = payload.get("hash")
        assert self.valid
        result = {}
        if path.endswith("/info"):
            assert payload["filter"] == "all"
            keys = payload["hashes"].split("|") if "hashes" in payload else self.listing
            result = [self.listing[k] for k in keys if k in self.listing]
        elif path.endswith("/properties"):
            result = dict(piece_size=16384, pieces_num=4, is_private=self.listing[key]["private"],
                          pieces_have=self.states[key].count(2))
        elif path.endswith("/preferences"):
            result = dict(dht=self.dht)
        elif path.endswith("/pieceHashes"):
            result = SHA
        elif path.endswith("/pieceStates"):
            result = self.states[key]
        elif path.endswith("/assist"):
            result = dict(checkedAt=time.time(), status="seeder", percent=100,
                          seeds=3, base64=base64.b64encode(RAW).decode())
        elif path.endswith("/refreshPeers"):
            assert not self.listing[key]["private"]
            result = dict(offered=self.peer_count)
        elif path.endswith("/exchange"):
            result = self.result
        elif path.endswith("/add"):
            assert payload["stopped"] == "true" and payload["paused"] == "true"
            assert payload["savepath"].startswith("/downloads/.mediaseed-helper-")
            assert (self.storage.downloads / Path(payload["savepath"]).name).is_dir()
            content = files["torrents"][1]
            key = source_hashes(content=content)[0]
            assert key not in self.listing
            self.listing[key] = row(key, 22, key == PRIVATE, progress=0, state="stoppedDL", auto_tmm=False,
                    tags=payload["tags"], save_path=payload["savepath"], download_path=payload["savepath"] + "/.incomplete")
            result = dict(added_torrent_ids=[key], success_count=1, failure_count=0, pending_count=0)
        elif path.endswith("/start") or path.endswith("/stop"):
            assert payload["hashes"] != TARGET
            self.listing[payload["hashes"]]["state"] = "downloading" if path.endswith("/start") else "stoppedDL"
        else:
            raise AssertionError(path)
        return httpx.Response(200, json=result)

    def mutations(self):
        return [path.split("/")[-1] for path, method, _ in self.calls if method == "POST" and "/torrents/" in path]

    def public_match(self):
        self.public = [dict(hash=PUBLIC, name="Synthetic extra", source="Test", seeders=5)]

    async def allow(self, share=False, only=True):
        return await self.worker.configure(Preferences(automatic=True, onlyFree=only, sharePrivate=share, trackers=["test"]))

    async def stalled(self, delta=901):
        await self.worker.tick()
        stamp = self.worker.observations[TARGET]
        stamp["since"] -= delta
        stamp["next"] -= delta
        self.worker.next_scan = 0
        await self.worker.tick()


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setattr("mediaseed.recovery_jobs.shutil.disk_usage", lambda _: SimpleNamespace(free=20 * 1024**3))
    return Lab(tmp_path)


def run(fn):
    return asyncio.run(fn())


def test_wire_proof_and_unsafe_layouts():
    assert helper_file(RAW, PUBLIC, LAYOUT) == [dict(path="extra.bin", size=SIZE)]
    assert helper_file(PRIVATE_RAW, PRIVATE, LAYOUT, SITE)
    assert query_name("Test.Name.2027.1080p.WEB-DL.mkv") == "Test Name 2027"
    for raw, key in [torrent(b"../bad"), torrent(info={b"attr": b"l"}), torrent(info={b"piece length": 32768}),
                     torrent(info={b"pieces": bytes(80)}), torrent(outer={b"url-list": b"https://example.org/"}),
                     torrent(private=True, outer={b"announce": b"https://another.invalid/passkey"}),
                     (RAW, TARGET), (PRIVATE_RAW, PRIVATE)]:
        with pytest.raises(HTTPException):
            helper_file(raw, key, LAYOUT, SITE if raw != PRIVATE_RAW and b"private" in raw else None)


def test_same_queue_only_verified_bytes_and_no_changes_to_source(lab):
    async def scenario():
        lab.listing[LOCAL] = row(LOCAL, 23)
        await lab.stalled()
        assert lab.worker.running["source"] == LOCAL
        lab.app.state.public_candidates.assert_not_awaited()
        lab.tracker.assert_not_awaited()
        assert not lab.mutations()
        await lab.worker.tick()
        assert lab.mutations() == ["exchange"]
        assert lab.worker.snapshot(lab.listing[TARGET])["confirmed"] == 32768
        await lab.worker.stop(TARGET, 11)
        assert not lab.worker.running and lab.mutations() == ["exchange"]
        lab.worker.next_scan = 0
        await lab.worker.tick()
        assert TARGET not in lab.worker.observations
    run(scenario)


def test_new_public_uses_separate_path_and_restart_remembers_pair(lab):
    async def scenario():
        lab.public_match()
        await lab.stalled(899)
        assert not lab.mutations()
        lab.worker.observations[TARGET]["next"] -= 2
        lab.worker.next_scan = 0
        await lab.worker.tick()
        assert lab.mutations() == ["add", "start"]
        assert lab.worker.running["source"] == PUBLIC
        original = lab.listing[TARGET].copy()
        other = Recovery(lab.app, *lab.args)
        await other.tick()
        assert other.running["confirmed"] == 32768
        assert lab.mutations() == ["add", "start", "exchange", "exchange"]
        lab.listing[TARGET]["state"] = "stoppedDL"
        await other.tick()
        assert lab.mutations()[-1] == "stop" and not other.running
        assert lab.listing[PUBLIC]["state"] == "stoppedDL"
        assert lab.listing[TARGET] == {**original, "state": "stoppedDL"}
        assert "test-key" not in str(other.jobs) and "secret" not in str(other.jobs)
    run(scenario)


def test_refresh_same_public_first_without_duplicate(lab):
    async def scenario():
        lab.public_match()
        lab.peer_count = 4
        await lab.stalled()
        assert lab.worker.observations[TARGET]["status"] == "peers"
        assert not lab.mutations()
        assert any(p.endswith("/refreshPeers") for p, *_ in lab.calls)
    run(scenario)


def test_privacy_tracker_permission_rotation_and_expiry(lab):
    async def scenario():
        lab.listing[TARGET] = row(private=True)
        await lab.worker.tick()
        assert not lab.worker.observations
        lab.app.state.public_candidates.assert_not_awaited()
        lab.tracker.assert_not_awaited()
        settings = await lab.allow()
        assert "test-key" not in str(settings)
        review = lab.worker.review(lab.listing[TARGET], False)
        choices = await lab.worker.discover(review)
        assert len(choices) == 1 and choices[0]["hash"] == PRIVATE
        lab.app.state.public_candidates.assert_not_awaited()
        lab.free = 50
        with pytest.raises(HTTPException):
            await lab.worker.start(review, choices[0])
        assert not lab.mutations()
        lab.sites[0]["api_key"] = "changed"
        assert lab.worker.settings()["trackers"] == []
        with pytest.raises(HTTPException):
            await lab.worker.start(review, choices[0])
        assert not lab.mutations()
    run(scenario)


def test_freeleech_source_keeps_seeding_when_target_completes(lab):
    async def scenario():
        lab.listing[TARGET] = row(private=True)
        await lab.allow()
        await lab.stalled()
        assert lab.mutations() == ["add", "start"]
        assert lab.worker.running["source"] == PRIVATE
        lab.listing[TARGET].update(progress=1, state="uploading")
        lab.listing[PRIVATE].update(progress=1, state="uploading")
        await lab.worker.tick()
        assert not lab.worker.running and lab.worker.jobs[TARGET]["seeding"]
        assert lab.mutations() == ["add", "start"]
        assert all(not path.startswith("/api/v2/search") for path, *_ in lab.calls)
    run(scenario)


@pytest.mark.parametrize("change", ["vpn", "settings", "pause", "progress", "queue", "disk", "held"])
def test_stale_approval_no_start(lab, monkeypatch, change):
    async def scenario():
        lab.public_match()
        review = lab.worker.review(lab.listing[TARGET], True)
        choice = next(r for r in await lab.worker.discover(review) if r["kind"] == "public")
        if change == "vpn":
            lab.valid = False
        elif change == "settings":
            await lab.allow()
        elif change == "pause":
            lab.listing[TARGET]["state"] = "stoppedDL"
        elif change == "queue":
            lab.listing[PUBLIC] = row(PUBLIC, 21)
        elif change == "progress":
            lab.listing[TARGET]["progress"] = 1
        elif change == "disk":
            monkeypatch.setattr("mediaseed.recovery_jobs.shutil.disk_usage", lambda _: SimpleNamespace(free=12))
        elif change == "held":
            lab.app.state.update_gate.claim("maintenance")
            await lab.worker.tick()
            assert not lab.mutations()
            return
        with pytest.raises(HTTPException):
            await lab.worker.start(review, choice)
        assert not lab.mutations()
    run(scenario)


def test_no_stop_after_replacement_or_foreign_tag(lab):
    async def scenario():
        lab.public_match()
        await lab.stalled()
        lab.listing[PUBLIC].update(added_on=293, tags="other")
        await lab.worker.tick()
        assert lab.mutations() == ["add", "start"] and not lab.worker.running
        assert lab.worker.jobs[TARGET]["status"] == "changed"
    run(scenario)


def test_managed_endpoints_session_binding_and_redaction(lab):
    lab.public_match()
    with TestClient(lab.app) as client:
        path = "/api/recovery/" + TARGET + "/find?added=11"
        assert client.post(path, headers={"x-role": "viewer"}).status_code == 403
        assert client.get("/api/recovery/settings", headers={"x-role": "user"}).status_code == 403
        response = client.post(path)
        assert response.status_code == 200
        route = "/api/recovery/review/" + response.json()["token"]
        assert client.get(route, headers={"x-user": "bob"}).status_code == 404
        for _ in range(50):
            value = client.get(route).json()
            if value["phase"] == "ready":
                break
            time.sleep(.01)
        assert value["phase"] == "ready" and all(x not in str(value) for x in [TARGET, PUBLIC, "test-key", "raw", "endpoints"])
        option = next(x for x in value["choices"] if x["kind"] == "public")
        assert option["files"][0]["size"] == SIZE and not lab.mutations()
        choice = {"choice": option["choice"], "token": value["token"]}
        assert client.post("/api/recovery/activate", json=choice, headers={"x-user": "unauthorized"}).status_code == 404
        assert client.post("/api/recovery/activate", json=choice).json()["active"]
        assert client.post("/api/recovery/activate", json=choice).status_code == 404
        result = client.post("/api/recovery/" + TARGET + "/stop?added=11")
        assert result.json()["status"] == "stopped"
        assert lab.mutations() == ["add", "start", "stop"]


def test_offer_peers_once_then_use_proved_alternate(lab):
    async def scenario():
        lab.public_match()
        lab.peer_count = 2
        await lab.stalled()
        lab.app.state.public_candidates.assert_not_awaited()
        lab.worker.observations[TARGET]["next"] -= 901
        lab.worker.next_scan = 0
        await lab.worker.tick()
        assert lab.worker.running["source"] == PUBLIC
        assert sum(p.endswith("/refreshPeers") for p, *_ in lab.calls) == 1
        assert lab.mutations() == ["add", "start"]
    run(scenario)


@pytest.mark.parametrize("change", ["marker", "verified", "moving", "identity", "dht"])
def test_restart_or_decline_on_change_before_public_lookup(lab, change):
    async def scenario():
        lab.public_match()
        await lab.worker.tick()
        lab.worker.observations[TARGET]["next"] -= 901
        lab.worker.next_scan = 0
        if change == "marker":
            lab.listing[TARGET]["completed"] += 1
        elif change == "verified":
            lab.states[TARGET][2] = 2
        elif change == "moving":
            lab.listing[TARGET]["dlspeed"] = 200
        elif change == "identity":
            lab.listing[TARGET]["added_on"] += 1
        else:
            lab.dht = False
        await lab.worker.tick()
        assert not lab.mutations()
        lab.app.state.public_candidates.assert_not_awaited()
        assert all("/search/" not in path for path, *_ in lab.calls)
    run(scenario)


def test_periodic_tracker_revalidation_without_fetching_file_again(lab):
    async def scenario():
        lab.listing[TARGET] = row(private=True)
        await lab.allow()
        await lab.stalled()
        count = lab.file.await_count
        job = lab.worker.running
        job["benefitChecked"] -= 62
        await lab.worker.tick()
        assert lab.worker.running and lab.mutations()[-1] == "exchange"
        job["benefitChecked"] -= 62
        lab.free = 50
        await lab.worker.tick()
        assert job["status"] == "permission" and not lab.worker.running
        assert lab.mutations()[-1] == "stop" and lab.listing[TARGET]["state"] == "stalledDL"
        assert lab.file.await_count == count and lab.attrs_call.await_count == 2
    run(scenario)


def test_rotating_allowed_site_or_permission_during_use_stops_helper(lab):
    async def scenario():
        lab.listing[TARGET] = row(private=True)
        await lab.allow()
        await lab.stalled()
        lab.sites[0]["api_key"] = "replacement"
        await lab.worker.tick()
        assert not lab.worker.running
        assert lab.mutations() == ["add", "start", "stop"]
    run(scenario)


def test_auto_permission_withdrawal_and_bounded_transport_retries(lab):
    async def scenario():
        lab.public_match()
        await lab.stalled()
        lab.result = {"status":"transport", "confirmed":0, "offered":0}
        await lab.worker.tick()
        assert lab.worker.running["status"] == "waiting"
        await lab.worker.tick()
        assert lab.worker.running
        await lab.worker.tick()
        assert not lab.worker.running and lab.worker.jobs[TARGET]["status"] == "transport"
        assert lab.mutations()[-1] == "stop"
        assert lab.listing[TARGET]["state"] == "stalledDL"
    run(scenario)


def test_disable_auto_does_not_restart_or_delete(lab):
    async def scenario():
        lab.public_match()
        await lab.stalled()
        await lab.worker.configure(Preferences(automatic=False, onlyFree=True, sharePrivate=False, trackers=[]))
        assert not lab.worker.running
        await lab.worker.tick()
        assert lab.mutations() == ["add", "start", "stop"]
        assert set(lab.listing) == {TARGET, PUBLIC}
    run(scenario)


def test_hidden_title_and_disk_reserve(lab, monkeypatch):
    async def scenario():
        for name in ("https://tracker.invalid/d/secret", "a" * 40, "Title.?passkey=bad", "magnet:?xt=..."):
            assert not query_name(name)
        lab.public_match()
        monkeypatch.setattr("mediaseed.recovery_jobs.shutil.disk_usage",
                            lambda _: SimpleNamespace(free=8 * 1024**3 + SIZE))
        await lab.stalled()
        assert not lab.mutations()
    run(scenario)


def test_individual_exemption_persists_and_never_grants_new_permissions(lab):
    route = "/api/recovery/" + TARGET + "/automatic?added=11"
    with TestClient(lab.app) as client:
        for role, status in (("viewer",403), ("user",200)):
            assert client.put(route, json={"enabled":False}, headers={"x-role":role}).status_code == status
        assert client.put(route+"2", json={"enabled":True}).status_code == 409
        assert client.put(route, json={"enabled":1}).status_code == 422
        assert lab.worker.snapshot(lab.listing[TARGET])["excluded"]
        other = Recovery(lab.app, *lab.args)
        assert other.excluded(TARGET, 11) and not other.excluded(TARGET, 23)
        assert other.settings()["trackers"] == [] and other.settings()["automatic"]
        client.portal.call(other.tick)
        assert TARGET not in other.observations
        assert client.put(route, json={"enabled":True}).json() == {"excluded":False}
        assert not lab.worker.excluded(TARGET, 11)
        assert lab.worker.settings()["sharePrivate"] is False
        assert not lab.mutations()


def test_exclude_while_searching_does_not_add_or_disclose_more(lab):
    async def scenario():
        lab.public_match()
        review = lab.worker.review(lab.listing[TARGET], True)
        lab.worker.auto_review = review
        options = await lab.worker.discover(review)
        await lab.worker.set_automatic(TARGET, 11, False)
        assert review["cancelled"]
        with pytest.raises(HTTPException):
            await lab.worker.start(review, next(v for v in options if v["kind"] == "public"))
        assert not lab.mutations()
    run(scenario)


def test_stop_response_has_to_be_confirmed(lab, monkeypatch):
    async def scenario():
        lab.public_match()
        await lab.stalled()
        original = lab.worker.qbit

        async def late(path, *args, **kwargs):
            if path.endswith("/stop"):
                return httpx.Response(200, json={})
            return await original(path,*args,**kwargs)

        lab.worker.qbit = late
        monkeypatch.setattr("mediaseed.recovery_jobs.asyncio.sleep", AsyncMock())
        value = await lab.worker.stop(TARGET, 11)
        assert value["active"] is True and value["status"] == "stopping"
        lab.worker.qbit = original
        await lab.worker.tick()
        assert lab.worker.jobs[TARGET]["status"] == "stopped" and not lab.worker.running
    run(scenario)


def test_empty_exchange_backs_off_until_progress_but_still_checks_pause(lab):
    async def scenario():
        lab.public_match()
        await lab.stalled()
        lab.result = {"status": "waiting", "offered": 0, "confirmed": 0}
        await lab.worker.tick()
        assert lab.mutations() == ["add", "start", "exchange", "exchange"]
        await lab.worker.tick()
        assert len(lab.mutations()) == 4
        lab.listing[PUBLIC]["completed"] += 16384
        await lab.worker.tick()
        assert len(lab.mutations()) == 6
        previous, marker, _ = lab.worker.idle_pair
        lab.worker.idle_pair = previous, marker, time.monotonic() - 1
        await lab.worker.tick()
        assert len(lab.mutations()) == 8
        lab.listing[TARGET]["state"] = "stoppedDL"
        await lab.worker.tick()
        assert lab.mutations()[-1] == "stop" and not lab.worker.running
    run(scenario)


def test_bytes_offered_to_client_are_rechecked_without_delay(lab):
    async def scenario():
        lab.listing[LOCAL] = row(LOCAL, 23)
        await lab.stalled()
        lab.result = {"status": "waiting", "offered": 16384, "confirmed": 0}
        await lab.worker.tick()
        await lab.worker.tick()
        assert lab.mutations() == ["exchange", "exchange"]
        assert lab.worker.running["confirmed"] == 0
    run(scenario)


def test_only_partial_piece_left_can_resume_from_verified_donor(lab):
    async def scenario():
        lab.states[TARGET] = [2, 2, 2, 1]
        lab.listing[TARGET].update(amount_left=8192, completed=SIZE-8192, progress=(SIZE-8192)/SIZE)
        lab.listing[LOCAL] = row(LOCAL, 23)
        assert not LAYOUT.overlap(lab.states[TARGET], [2, 2, 2, 1])
        assert LAYOUT.overlap(lab.states[TARGET], lab.states[LOCAL]) == 16384
        await lab.stalled()
        assert lab.worker.running["source"] == LOCAL
        lab.app.state.public_candidates.assert_not_awaited()
        lab.result = {"status": "verified", "offered": 8192, "confirmed": 8192}
        await lab.worker.tick()
        assert lab.worker.snapshot(lab.listing[TARGET])["confirmed"] == 8192
    run(scenario)


def test_require_partial_exchange_capability_before_search(lab):
    async def scenario():
        lab.worker.vpn_status = AsyncMock(return_value=dict(downloadsEnabled=True, vpn="verified",
                                                       torrentCapabilities=["verified-exchange"]))
        with pytest.raises(HTTPException) as error:
            await lab.worker.ready()
        assert "Update MediaVPN" in error.value.detail
        assert not lab.calls
    run(scenario)


@pytest.mark.parametrize("final_state", ["stalledDL", "checkingDL", "queuedDL", "checkingResumeData"])
def test_accept_start_once_then_wait_out_old_stopped_snapshot(lab, monkeypatch, final_state):
    async def scenario():
        lab.public_match()
        pauses = []

        async def change_state(delay):
            pauses.append(delay)
            if len(pauses) == 3:
                lab.listing[PUBLIC]["state"] = final_state

        async def slow_start(path, *args, **kwargs):
            result = await lab.client(path, *args, **kwargs)
            if path.endswith("/start"):
                lab.listing[PUBLIC]["state"] = "stoppedDL"
            return result

        lab.credit._request = slow_start
        monkeypatch.setattr("mediaseed.recovery_jobs.asyncio.sleep", change_state)
        await lab.stalled()
        assert len(pauses) == 3 and sum(pauses) >= 1
        assert lab.worker.running["status"] == ("active" if final_state == "stalledDL" else "queued")
        assert lab.mutations() == ["add", "start"]
        if final_state != "stalledDL":
            await lab.worker.tick()
            assert lab.mutations() == ["add", "start"]
        lab.listing[PUBLIC]["state"] = "stalledDL"
        await lab.worker.tick()
        assert lab.worker.running["confirmed"] == 32768
        lab.listing[PUBLIC]["state"] = "stoppedDL"
        await lab.worker.tick()
        assert not lab.worker.running and lab.worker.jobs[TARGET]["status"] == "paused"
        assert lab.mutations() == ["add", "start", "exchange", "exchange"]
    run(scenario)


@pytest.mark.parametrize("change", ["timeout", "replace", "vpn", "reply", "user_pause"])
def test_start_never_repeats_or_touches_a_replaced_torrent(lab, monkeypatch, change):
    async def scenario():
        lab.public_match()
        original = lab.listing[TARGET].copy()

        async def delayed(path, *args, **kwargs):
            response = await lab.client(path, *args, **kwargs)
            if path.endswith("/start"):
                lab.listing[PUBLIC]["state"] = "stoppedDL"
                if change == "reply":
                    raise TimeoutError
            return response

        async def transition(_):
            if "stop" in lab.mutations():
                return
            if change == "replace":
                lab.listing[PUBLIC].update(tags="Other", added_on=23, state="downloading")
            if change == "vpn":
                lab.valid = False
            if change == "user_pause":
                lab.listing[TARGET]["state"] = "stoppedDL"
                lab.listing[PUBLIC]["state"] = "downloading"

        lab.credit._request = delayed
        monkeypatch.setattr("mediaseed.recovery_jobs.asyncio.sleep", transition)
        await lab.stalled()
        assert lab.mutations() == ["add", "start"]
        assert lab.worker.running["status"] == "stopping"
        lab.valid = True
        other = Recovery(lab.app, *lab.args)
        await other.tick()
        assert not other.running
        if change == "replace":
            assert lab.mutations() == ["add", "start"]
            assert other.jobs[TARGET]["status"] == "changed"
        else:
            assert lab.mutations() == ["add", "start", "stop"]
        if change == "user_pause":
            original["state"] = "stoppedDL"
        assert lab.listing[TARGET] == original
    run(scenario)
