"""Normal MediaHub session and MediaSeed library routes. No external traffic."""

import threading
import time
from pathlib import Path

import pytest
from test_publication import Fixture
from test_subtitle_text import SAMPLE

from mediaseed import subtitle_jobs as jobs
from mediaseed import subtitle_media as media
from mediaseed.subtitle_text import parse

P = jobs.PREFIX


class Translator:
    def translate(self, values):
        return ["Dansk tekst " + value for value in values]


@pytest.fixture
def film(tmp_path, monkeypatch):
    fx = Fixture(tmp_path, monkeypatch)
    fx.film.write_bytes(b"synthetic film")
    source = fx.film.with_suffix(".en.srt")
    source.write_bytes(SAMPLE.encode())
    monkeypatch.setattr("mediaseed.conversion_library.metadata", lambda *_: None)
    monkeypatch.setattr(jobs, "translator", Translator)
    monkeypatch.setattr(media, "PROBE", ["-protocol_whitelist", "file"])
    return fx, source


def scan(client):
    client.post(
        "/api/conversions/library/scan", json={"location": "movies"}
    ).raise_for_status()
    for _ in range(160):
        page = (
            client.get("/api/conversions/library?location=movies")
            .raise_for_status()
            .json()
        )
        if page.get("rows"):
            break
        time.sleep(0.025)
    return {"location": "movies", "item": page["rows"][0]["id"]}


def selection(c, query):
    result = c.post(P + "/tracks", json=query).raise_for_status().json()
    return {
        **query,
        "language": "en",
        "track": result["tracks"][0]["id"],
        "output": "da",
    }


def begin(c, payload):
    return P + "/" + c.post(P, json=payload).raise_for_status().json()["id"]


def wait(c, base, phase="review"):
    for _ in range(200):
        result = c.get(base).raise_for_status().json()
        if result["phase"] not in jobs.ACTIVE:
            break
        time.sleep(0.02)
    assert result["phase"] == phase, result.get("reason")
    return result


def test_edits_exclusive_save_and_restart(film):
    fx, source = film
    old = fx.film.with_suffix(".da.srt")
    old.write_bytes(b"keep me")
    with fx.client() as c:
        query = scan(c)
        payload = selection(c, query)
        url = begin(c, payload)
        assert c.post(P, json=payload).status_code == 409
        draft = wait(c, url)
        assert draft["outputs"][0]["exists"]
        first = {
            "revision": draft["revision"],
            "edits": [{"number": 1, "value": "Godmorgen!"}],
        }
        assert (
            c.post(
                url + "/review",
                json={**first, "edits": [{"number": 1, "value": "a\n\nb"}]},
            ).status_code
            == 409
        )
        assert c.post(url + "/review", json=first).is_success
        assert c.post(url + "/review", json=first).status_code == 409
        assert (
            c.get(url + "/download", params={"revision": draft["revision"]}).status_code
            == 409
        )
    with fx.client() as c:
        assert c.get(P).json()["drafts"][0]["id"] == url.split("/")[-1]
        assert c.post(P + "/tracks", json=query).json()["draft"] == url.split("/")[-1]
        current = wait(c, url)
        assert current["rows"][0]["text"] == "Godmorgen!"
        confirm = {"revision": current["revision"], "confirmed": True}
        assert c.post(url + "/save", json=confirm).status_code == 409
        confirm["alternate"] = True
        assert (
            c.post(url + "/save", json={**confirm, "confirmed": False}).status_code
            == 409
        )
        result = c.post(url + "/save", json=confirm).raise_for_status().json()
        assert c.post(url + "/save", json=confirm).json() == result
        output = source.parent / result["saved"]
        assert parse(output.read_bytes())[0] == {
            "start": 1234,
            "end": 4567,
            "source": "Godmorgen!",
        }
        assert (
            c.get(url + "/download", params={"revision": current["revision"]}).content
            == output.read_bytes()
        )
        assert c.delete(url).status_code == 200
        assert c.get(url).status_code == 404 and output.is_file()
        assert c.get(P).json()["drafts"] == []
    assert old.read_bytes() == b"keep me" and source.read_bytes() == SAMPLE.encode()
    assert fx.film.read_bytes() == b"synthetic film"


def test_ocr_requires_manual_approval_and_never_uses_stale_edits(film, monkeypatch):
    fx, source = film
    source.rename(source.with_suffix(".sup"))
    monkeypatch.setattr(
        media,
        "extract",
        lambda *_: [{"source": "", "image": b"test", "start": 75, "end": 4876}],
    )
    with fx.client() as c:
        url = begin(c, selection(c, scan(c)))
        draft = wait(c, url, "ocr")
        revision = draft["revision"]
        assert draft["rows"][0]["image"]
        assert (
            c.get(url + "/download", params={"revision": revision}).status_code == 409
        )
        assert (
            c.post(
                url + "/save", json={"confirmed": True, "revision": revision}
            ).status_code
            == 409
        )
        approve = {"revision": revision, "approve": True}
        assert c.post(url + "/review", json=approve).status_code == 409
        assert c.post(
            url + "/review",
            json={**approve, "edits": [{"number": 1, "value": "Correction"}]},
        ).is_success
        assert c.post(url + "/review", json=approve).status_code == 409
        assert wait(c, url)["rows"][0]["text"] == "Dansk tekst Correction"


@pytest.mark.parametrize("attack", ["change", "symlink", "video", "collision"])
def test_changed_or_redirected_inputs_preserve_originals(film, attack):
    fx, source = film
    elsewhere = source.parent.parent / "unrelated"
    elsewhere.write_bytes(b"unchanged")
    output = fx.film.with_suffix(".da.srt")
    with fx.client() as c:
        url = begin(c, selection(c, scan(c)))
        version = wait(c, url)["revision"]
        if attack == "symlink":
            source.unlink()
            source.symlink_to(elsewhere)
        elif attack == "change":
            source.write_bytes(b"different")
        elif attack == "video":
            fx.film.write_bytes(b"new")
        else:
            output.symlink_to(elsewhere)
        res = c.post(url + "/save", json={"revision": version, "confirmed": True})
        assert res.status_code == 409
        assert elsewhere.read_bytes() == b"unchanged"
        assert not output.exists() or output.is_symlink()
        assert not list(output.parent.glob(".mediaseed-*.part"))


def test_private_per_user_and_review_not_allowed_for_viewer(film):
    fx, _ = film
    with fx.client() as c:
        body = selection(c, scan(c))
        assert c.post(P, json={**body, "path": "/tmp/forbidden"}).status_code == 422
        assert (
            c.post(P, json=body, headers={"X-MediaSeed-CSRF": "bad"}).status_code == 403
        )
        url = begin(c, body)
        wait(c, url)
    fx.user = "bob"
    with fx.client() as c:
        assert not c.get(P).json()["drafts"]
        assert c.get(url).status_code == 404
        assert c.post(url + "/review", json={"revision": 1}).status_code == 404
        assert c.delete(url).status_code == 404
    fx.user = "member"
    fx.role = "viewer"
    with fx.client() as c:
        assert c.get(url).status_code == 403
        assert c.get(P).status_code == 403
        assert c.get(url + "/download?revision=1").status_code == 403
        assert c.post(P, json=body).status_code == 403


def test_interrupted_translation_resumes_only_incomplete_blocks(film, monkeypatch):
    fx, source = film
    source.write_text(
        "\n\n".join(
            f"{i}\n00:00:00,000 --> 00:00:01,000\nCue {i}" for i in range(1, 21)
        )
    )
    invoked = []
    seen = threading.Event()
    release = threading.Event()

    class Pause:
        def translate(self, values):
            invoked.append(values)
            if len(invoked) == 1:
                seen.set()
                assert release.wait(timeout=10)
            return ["Tekst " + v for v in values]

    monkeypatch.setattr(jobs, "translator", Pause)
    with fx.client() as c:
        url = begin(c, selection(c, scan(c)))
        assert seen.wait(4)
        assert c.app.state.update_gate.writes > 0
        c.app.state.subtitles.stop.set()
        release.set()
    with fx.client() as c:
        result = wait(c, url)
        assert result["total"] == 20 and result["pages"] == 2
        assert c.get(url + "?page=2").json()["rows"][-1]["text"] == "Tekst Cue 20"
        assert [len(v) for v in invoked] == [16, 4]
        assert c.app.state.update_gate.writes == 0


def test_fresh_image_installs_ocr_and_pinned_local_model():
    import tomllib

    root = Path(__file__).parents[1]
    requirements = tomllib.loads((root / "pyproject.toml").read_text())["project"][
        "dependencies"
    ]
    assert {v.partition("==")[0] for v in requirements} >= {
        "Pillow",
        "sacremoses",
        "subword-nmt",
        "ctranslate2",
    }
    recipe = (root / "Dockerfile").read_text()
    assert "tesseract-ocr-eng tesseract-ocr-dan" in recipe
    assert "RUN python /tmp/subtitle_runtime.py" in recipe
    assert recipe.index("RUN python /tmp/subtitle_runtime.py") < recipe.index(
        "USER mediaseed"
    )
