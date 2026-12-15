"""An interrupted scan has no path back to adding a torrent."""
import json
import time
from urllib.parse import parse_qs,urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from mediaseed.app import create_app

HASH="a"*40
ID="3"*64
FILM="Skagen (2026)/Skagen (2026).mp4"
DEST="/downloads/media/movies"
CHOICE={"id":ID,"folder":"","provider":"plex","name":"Familiefilm","location":"movies","path":"/media/movies/1","type":"movie"}
SELECTION={"provider":"plex","choice":ID,"confirmed":True}
BODY={"library":SELECTION,"url":"magnet:?xt=urn:btih:"+HASH,"location":"movies"}


class Fixture:
    def __init__(self,root,monkeypatch):
        self.home=root
        self.film=root/"downloads/media/movies"/FILM
        self.film.parent.mkdir(parents=True)
        self.complete=False
        self.adds=[]
        self.remote=[]
        self.offline=True
        self.role="administrator"
        self.user="member"
        self.choice=CHOICE.copy()
        self.mapped=True
        self.savepath=DEST
        monkeypatch.setenv("MEDIASEED_STORAGE_ROOTS",json.dumps([{"id":"movies","path":DEST,"label":"Film"}]))
        monkeypatch.setenv("MEDIASEED_HUB_URL","https://hub.example")

    def torrent(self,request):
        path=request.url.path.split("/api/v2/")[1]
        if path=="auth/login":return httpx.Response(200,text="Ok.")
        if path=="app/version":return httpx.Response(200,text="v5.1.4")
        if path=="torrents/add":
            self.adds.append(request.content)
            return httpx.Response(200,text="Ok.")
        if path=="torrents/info":
            return httpx.Response(200,json=[{"hash":HASH,"name":"Skagen","progress":1 if self.complete else 0,
                "save_path":self.savepath,"state":"stoppedUP" if self.complete else "stoppedDL"}] if self.adds else [])
        if path=="torrents/files":
            return httpx.Response(200,json=[{"name":FILM,"size":len(self.film.read_bytes()) if self.film.exists() else 5,
                "progress":1,"index":0,"priority":1}])
        if path=="app/preferences":
            return httpx.Response(200,json={"max_active_downloads":3,"queueing_enabled":True})
        return httpx.Response(200,json=[])

    def hub(self,request):
        path=request.url.path
        public={"id":self.user,"username":self.user,"role":self.role,"language":"da"}
        if path.endswith("origin"):response={"origin":"https://seed.example"}
        elif path.endswith("exchange"):
            response={"user":public,"token":"t"*64,"expires":int(time.time())+3600}
        elif path.endswith("session"):response=public
        elif path.endswith("libraries/mediaseed"):
            assert request.headers["authorization"]=="Bearer "+"t"*64
            body=json.loads(request.content)
            assert body["purpose"] in {"download","upload"}
            if body["action"]=="list":
                response={"libraries":[self.choice] if self.mapped and body["provider"]=="plex" else [],
                    "state":"ready" if body["provider"]=="plex" else "stopped"}
            else:
                assert body["choice"]==ID
                assert body["file"]==FILM
                self.remote.append(body["action"])
                if self.offline:return httpx.Response(503)
                response={"state":"found" if body["action"]=="check" else "requested"}
        else:raise AssertionError(path)
        return httpx.Response(200,json={"data":response})

    def app(self,url="https://seed.example"):
        return create_app(self.home,url,qbit_password="synthetic",transport=httpx.MockTransport(self.torrent),
            hub_transport=httpx.MockTransport(self.hub))

    def client(self):
        client=TestClient(self.app(),base_url="https://seed.example")
        reply=client.get("/auth/hub/start",follow_redirects=False)
        state=parse_qs(urlsplit(reply.headers["location"]).query)["state"][0]
        callback=client.get("/auth/hub/callback",params={"state":state,"code":"z"*64},follow_redirects=False)
        assert callback.status_code==303
        client.headers["X-MediaSeed-CSRF"]=client.get("/api/auth/me").json()["csrf"]
        return client


def test_publish_through_real_sso_with_restart_and_one_add(tmp_path,monkeypatch):
    fx=Fixture(tmp_path,monkeypatch)
    c=fx.client()
    catalog=c.get("/api/library/catalog?purpose=download&provider=plex").json()
    assert catalog["libraries"][0]["id"]==ID
    r=c.post("/api/torrents",json=BODY)
    assert r.status_code==200,r.text
    path="/api/library/receipts/"+r.json()["receipt"]
    assert c.post(path,json={"action":"progress"}).json()["state"]=="waiting"
    assert not fx.remote
    fx.film.write_bytes(b"movie")
    fx.complete=True
    saved=c.post(path,json={"action":"progress"}).json()
    inode=fx.film.stat().st_ino
    assert (saved["state"],saved["issue"])==("saved","offline")
    c.close()
    c=fx.client()
    assert c.get("/api/library/receipts").json()["receipts"]==[saved]
    fx.offline=False
    assert c.post(path,json={"action":"retry"}).json()["state"]=="requested"
    assert c.post(path,json={"action":"check"}).json()["state"]=="found"
    assert c.post(path,json={"action":"retry"}).json()["state"]=="found"
    assert fx.remote==["scan","scan","check"]
    assert fx.film.stat().st_ino==inode and len(fx.adds)==1
    assert HASH not in str(saved) and "digest" not in str(saved)
    fx.user="other"
    c=fx.client()
    assert not c.get("/api/library/receipts").json()["receipts"]
    assert c.post(path,json={"action":"retry"}).status_code==404


@pytest.mark.parametrize("reason",["removed","wrong-folder","unsafe","stale-choice","cleanup","changed-role","confirmation"])
def test_mapping_or_access_mismatch_blocks_before_add(tmp_path,monkeypatch,reason):
    fx=Fixture(tmp_path,monkeypatch)
    c=fx.client()
    body=dict(BODY)
    if reason=="wrong-folder":body["folder"]="Skagen (2026)"
    if reason=="removed":fx.mapped=False
    if reason=="unsafe":fx.choice["folder"]="../"
    if reason=="stale-choice":fx.choice["id"]="8"*64
    if reason=="cleanup":body["cleanup"]={"mode":"time","delete_files":True}
    if reason=="changed-role":fx.role="user"
    if reason=="confirmation":body["library"]=dict(SELECTION,confirmed=False)
    assert c.post("/api/torrents",json=body).status_code in {403,409,422}
    assert not fx.adds
    if reason=="changed-role":
        assert c.get("/api/library/receipts").status_code==403


@pytest.mark.parametrize("change",["link","replace","move"])
def test_scan_does_not_follow_changed_media(tmp_path,monkeypatch,change):
    fx=Fixture(tmp_path,monkeypatch)
    c=fx.client()
    path="/api/library/receipts/"+c.post("/api/torrents",json=BODY).json()["receipt"]
    fx.complete=True
    fx.film.write_bytes(b"movie")
    if change=="move":fx.savepath="/downloads"
    if change=="link":
        fx.film.rename(tmp_path/"outside.mp4")
        fx.film.symlink_to(tmp_path/"outside.mp4")
    if change=="replace":
        assert c.post(path,json={"action":"progress"}).json()["state"]=="saved"
        fx.film.write_bytes(b"different")
        fx.remote.clear()
    response=c.post(path,json={"action":"retry"}).json()
    assert response["issue"]=="file"
    assert not fx.remote


def test_torrent_file_requires_confirmation_and_preserves_receipt(tmp_path,monkeypatch):
    fx=Fixture(tmp_path,monkeypatch)
    c=fx.client()
    query="/api/torrents/upload?filename=film.torrent&location=movies&provider=plex&library="+ID
    content=b"d4:infod6:lengthi5e4:name8:film.mp4ee"
    headers={"content-type":"application/x-bittorrent"}
    assert c.post(query,content=content,headers=headers).status_code==422
    result=c.post(query+"&confirmed=true",content=content,headers=headers)
    assert result.status_code==200,result.text
    assert result.json()["receipt"]
    assert len(fx.adds)==1


def test_embedded_uploader_reuses_approved_copy_and_worker_runs_without_browser(tmp_path,monkeypatch):
    fx=Fixture(tmp_path,monkeypatch)
    c=fx.client()
    fx.film.write_bytes(b"synthetic film")
    job="9"*24
    helper=c.app.state.native_uploader.helper
    result={"title":"Skagen","videos":[{"file":fx.film.name}],"contentFolder":str(fx.film.parent),
        "destination":{"location":"movies","folder":""}}
    with helper.database() as db:
        db.execute("INSERT INTO upload_jobs VALUES(?,?,?,?,?)",(job,"studio","done",json.dumps(result),time.time()))
    fx.offline=False
    created=c.post("/api/library/upload/"+job,json=SELECTION)
    assert created.status_code==200,created.text
    with helper.database() as db:
        assert db.execute("SELECT COUNT(*) FROM upload_queue").fetchone()[0]==0
    import asyncio
    asyncio.run(c.app.state.publications.work_once())
    receipt=c.get("/api/library/receipts").json()["receipts"][0]
    assert receipt["state"]=="requested"
    assert receipt["file"]==FILM
    assert fx.remote==["scan"] and not fx.adds
