"""Real RSS settings, UI and SQLite admissions with local SSO and synthetic inventory."""

import asyncio
import json
import os
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx
import uvicorn
from fastapi.responses import HTMLResponse
from playwright.sync_api import expect, sync_playwright
from test_rss_budget import Environment

from mediaseed.app import create_app


def verify(tmp):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    endpoint = "https://127.0.0.1:" + str(listener.getsockname()[1])
    os.environ["MEDIASEED_HUB_URL"] = endpoint
    os.environ.pop("MEDIASEED_VPN_URL", None)
    os.environ.pop("MEDIASEED_HUB_CA_FILE", None)
    os.environ.pop("MEDIASEED_QBIT_PASSWORD_FILE", None)
    state = {"account": "first", "count": 0}
    pictures = os.environ.get("TEST_PICTURES")
    cert, key = tmp / "cert.pem", tmp / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-nodes",
            "-newkey",
            "rsa:2048",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            "-subj",
            "/CN=localhost",
            "-days",
            "1",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    def hub(request):
        user = {
            "id": state["account"],
            "username": "review",
            "role": "administrator",
            "language": "da",
        }
        if request.url.path.endswith("/exchange"):
            state["count"] += 1
            return httpx.Response(
                200,
                json={
                    "data": {
                        "user": user,
                        "token": "x" * 64,
                        "expires": int(time.time()) + 3600,
                    }
                },
            )
        if request.url.path.endswith("/origin"):
            return httpx.Response(200, json={"data": {"origin": endpoint}})
        assert request.url.path.endswith("/session")
        return httpx.Response(200, json={"data": user})

    def client(request):
        path = request.url.path
        if path.endswith("/auth/login"):
            return httpx.Response(200, text="Ok.")
        if path.endswith("/app/version"):
            return httpx.Response(200, text="v5.1.4")
        if path.endswith("/app/preferences"):
            return httpx.Response(200, json={"max_active_downloads": 2})
        if path.endswith("/torrents/info"):
            rows = [
                {
                    "hash": f"{number:040x}",
                    "name": f"Sample {number:02d}",
                    "state": "stoppedDL",
                    "size": 1024,
                    "progress": 0.3,
                    "dlspeed": 0,
                    "upspeed": 0,
                    "ratio": 1.0,
                    "category": "MediaSeed-RSS-Example",
                }
                for number in range(1, 26)
            ]
            return httpx.Response(200, json=rows)
        return httpx.Response(200, json=[])

    app = create_app(
        tmp / "data",
        endpoint,
        qbit_password="test-only",
        transport=httpx.MockTransport(client),
        hub_transport=httpx.MockTransport(hub),
    )
    env = Environment(tmp)
    env.feed("Lille", [256 * 1024**2])
    env.feed("Stor", [384 * 1024**2])
    env.feeds[0]["name"] = "Korte klip"
    env.feeds[1]["name"] = "Dokumentarer"
    env.entries["MediaSeed-RSS-" + env.feeds[1]["id"]]["articles"][0]["title"] = (
        "Efterår ved Vadehavet"
    )
    env.clients = [
        {
            "hash": "8" * 40,
            "state": "stoppedDL",
            "amount_left": 1024**3,
            "download_path": "/downloads/.incomplete",
            "completed": 128 * 1024**2,
        }
    ]
    service = app.state.rss_worker
    env.worker = service
    env.database = service.database
    service.qbit = service.budget.qbit = env.request
    service.vpn_status = service.budget.vpn_status = env.vpn
    service.storage = service.budget.storage = env.storage
    service.cleanup = None
    with service.database() as db:
        for feed in env.feeds:
            db.execute(
                "INSERT INTO settings (id,kind,payload) VALUES(?,?,?)",
                (
                    feed["id"],
                    "feeds",
                    json.dumps(
                        {key: value for key, value in feed.items() if key != "id"}
                    ),
                ),
            )

    @app.get("/api/v1/sso/authorize")
    def authorize(state: str):
        link = (
            endpoint
            + "/auth/hub/callback?"
            + urlencode({"state": state, "code": "c" * 64})
        )
        return HTMLResponse(
            '<title>Test login</title><a href="' + link + '">Confirm</a>'
        )

    server = uvicorn.Server(
        uvicorn.Config(
            app, log_level="error", ssl_keyfile=key, ssl_certfile=cert, lifespan="off"
        )
    )
    worker = threading.Thread(
        target=server.run, kwargs={"sockets": [listener]}, daemon=True
    )
    worker.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.04)
    assert server.started

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"),
                args=["--no-sandbox"],
            )
            for width in [390, 1440]:
                state["account"] = "first"
                context = browser.new_context(
                    viewport={"width": width, "height": 850},
                    ignore_https_errors=True,
                    reduced_motion="reduce" if width == 390 else "no-preference",
                )
                page = context.new_page()
                page.set_default_timeout(8500)
                errors = []
                page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))

                # The dashboard shares the simulated provider used by the workers.
                def show_client(route):
                    reply = route.fetch()
                    data = reply.json()
                    if reply.ok:
                        vpn = {
                            "ready": True,
                            "provider": "mediavpn",
                            "downloadsEnabled": True,
                            "checkedAt": time.time(),
                            "country": "DK",
                            "profiles": [],
                        }
                        if "/dashboard" in route.request.url:
                            data["runtime"] = vpn
                        else:
                            data.update(vpn)
                    route.fulfill(response=reply, json=data)

                page.route("**/api/dashboard*", show_client)
                page.route("**/api/vpn", show_client)
                page.goto(endpoint)
                confirm = page.get_by_text("Confirm", exact=True)
                confirm.click()
                panel = page.locator("#rss-budget")
                page.locator("#workspace").wait_for()
                if not page.locator('[data-view="feeds"]').is_visible():
                    page.locator(".app-navigation-toggle").click()
                page.locator('[data-view="feeds"]').click()
                expect(panel).to_be_visible()
                expect(panel.locator('[data-budget="state"]')).to_have_text(
                    "Intet loft"
                )
                panel.locator('[data-budget="change"]').click()
                amount = panel.locator('[data-budget="amount"]')
                amount.fill("1,5")
                page.evaluate("()=>MediaSeedBudget.load()")
                expect(amount).to_have_value("1,5")
                panel.locator('[data-budget="form"] [type="submit"]').click()
                expect(panel.locator('[data-budget="limit"]')).to_have_text("1,5 GiB")
                assert service.budget.config()[0] == int((1.5) * 1024**3)
                page.evaluate("()=>document.querySelector('#message').textContent=''")
                thread = threading.Thread(target=lambda: asyncio.run(service.tick()))
                thread.start()
                thread.join(10)
                assert not thread.is_alive()
                page.evaluate("()=>MediaSeedBudget.load()")
                expect(panel.locator('[data-budget="items"]')).to_contain_text(
                    "Mangler 268.435.456 byte"
                )
                expect(panel.locator('[data-budget="reserved"]')).to_have_text(
                    "1,25 GiB"
                )
                expect(panel.locator('[data-budget="used"]')).to_have_text("128 MiB")
                expect(panel.locator('[data-budget="free"]')).to_have_text("128 MiB")
                assert env.additions() == ["Lille0"]
                assert sum(k == "start" for k, name in env.calls) == 1
                assert not any(row["url"] in panel.inner_text() for row in env.feeds)
                page.reload()
                page.locator("#workspace").wait_for()
                if not page.locator('[data-view="feeds"]').is_visible():
                    page.locator(".app-navigation-toggle").click()
                page.locator('[data-view="feeds"]').click()
                expect(panel.locator('[data-budget="items"]')).to_contain_text(
                    "Mangler 268.435.456 byte"
                )
                panel.evaluate(
                    "element=>scrollBy(0,element.getBoundingClientRect().top-(innerWidth<700?201:150))"
                )
                page.wait_for_timeout(300)
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth+1"
                )
                if pictures:
                    page.screenshot(path=str(Path(pictures) / f"rss-{width}.png"))
                panel.locator('[data-budget="change"]').click()
                expect(panel.locator('[data-budget="unit"]')).to_have_value("MiB")
                amount.fill("1408")
                panel.locator('[data-budget="form"] [type="submit"]').click()
                expect(panel.locator('[data-budget="state"]')).to_have_text(
                    "Loftet er nået"
                )
                panel.locator('[data-budget="change"]').click()
                panel.locator('[data-budget="disable"]').click()
                expect(panel.locator('[data-budget="state"]')).to_have_text(
                    "Intet loft"
                )
                assert all(feed["enabled"] for feed in service.rows("feeds"))
                assert not errors, errors
                context.close()
                with service.database() as db:
                    db.execute("UPDATE rss_budget SET cursor=0")
                    for table in (
                        "rss_history",
                        "rss_reservations",
                        "rss_observations",
                        "rss_pending_starts",
                        "rss_downloads",
                    ):
                        db.execute("DELETE FROM " + table)
                env.calls.clear()
                print(
                    "PASS",
                    width,
                    "SSO, edit, input retained, smaller job starts, exact shortfall, reload, full, clear, feeds preserved",
                )
            browser.close()
    finally:
        server.should_exit = True
        worker.join(timeout=5)
        listener.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory))
