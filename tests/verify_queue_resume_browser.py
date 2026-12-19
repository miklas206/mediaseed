"""Playwright + real MediaSeed SSO, synthetic identity service and queue. No external traffic."""
from pathlib import Path
import os
import socket
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlencode
from fastapi.responses import HTMLResponse

import httpx
import uvicorn
from playwright.sync_api import sync_playwright, expect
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
    subprocess.run(["openssl", "req", "-x509", "-nodes", "-newkey", "rsa:2048",
                    "-keyout", str(key), "-out", str(cert), "-subj", "/CN=localhost", "-days", "1"],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def hub(request):
        user = {"id": state["account"], "username": "review", "role": "administrator", "language": "da"}
        if request.url.path.endswith("/exchange"):
            state["count"] += 1
            return httpx.Response(200, json={"data": {"user": user, "token": "x"*64,
                                                      "expires": int(time.time()) + 3600}})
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
            rows = [{"hash": f"{number:040x}", "name": f"Sample {number:02d}", "state": "stoppedDL",
                     "size": 1024 * number, "progress": .3, "dlspeed": 0, "upspeed": 0, "ratio": 1.0,
                     "category": "MediaSeed-RSS-Example"} for number in range(1, 26)]
            return httpx.Response(200, json=rows)
        return httpx.Response(200, json=[])

    app = create_app(tmp / "data", endpoint, qbit_password="test-only",
                     transport=httpx.MockTransport(client), hub_transport=httpx.MockTransport(hub))
    @app.get("/api/v1/sso/authorize")
    def authorize(state: str):
        link = endpoint + '/auth/hub/callback?' + urlencode({"state": state, "code": "c" * 64})
        return HTMLResponse('<title>Test login</title><a href="' + link + '">Confirm</a>')

    server = uvicorn.Server(uvicorn.Config(app, log_level="error", ssl_keyfile=key, ssl_certfile=cert,
                                           lifespan="off"))
    worker = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    worker.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(.04)
    assert server.started

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"),
                                         args=["--no-sandbox"])
            for width in [390, 1440]:
                state["account"] = "first"
                context = browser.new_context(viewport={"width": width, "height": 850}, ignore_https_errors=True,
                                             reduced_motion="reduce" if width == 390 else "no-preference")
                page = context.new_page()
                page.set_default_timeout(8500)
                page.set_default_navigation_timeout(45000)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(endpoint)
                confirm = page.get_by_text("Confirm", exact=True)
                confirm.click()
                search = page.locator("#search")
                queue = page.locator("#torrents .torrent")
                queue.first.wait_for()
                if page.locator("#show-torrent-filters").is_visible():
                    page.locator("#show-torrent-filters").click()
                page.locator(".seed-list-options summary").click()
                page.locator("#page-size").select_option("10")
                page.locator(".seed-list-options summary").click()
                page.locator("#filter").select_option("stopped")
                page.locator("#source-filter").select_option("rss")
                page.locator("#sort").select_option("size")
                if width == 390:
                    if page.locator("#sort-direction").input_value() == "desc":
                        page.locator("#reverse-downloads").click()
                    page.locator("#reverse-downloads").click()
                    expect(queue.first).to_have_attribute("data-hash", f"{25:040x}")
                    page.locator("#reverse-downloads").click()
                else:
                    page.locator(".seed-list-options summary").click()
                    page.locator("#sort-direction").select_option("asc")
                    page.locator(".seed-list-options summary").click()
                expect(queue.first).to_have_attribute("data-hash", f"{1:040x}")
                search.fill("Sample")
                page.locator("#next-page").click()
                expect(queue).to_have_count(10)
                expect(page.locator("[data-conversion-history]")).to_have_text("Konverteringer")
                first = queue.first.get_attribute("data-hash")
                assert first == f"{11:040x}", first
                search.focus()
                page.evaluate("scrollTo(0,320)")
                top = page.evaluate("scrollY")
                if pictures:
                    page.screenshot(path=f"{pictures}/queue-before-{width}.png")

                def expire(account):
                    context.clear_cookies()
                    page.evaluate("void refresh()")
                    confirm.wait_for()
                    state["account"] = account
                    confirm.click()
                    queue.first.wait_for()
                    assert page.evaluate("sessionStorage.getItem('mediaseed.return.v1')") is None
                    assert "Sample" not in page.evaluate("JSON.stringify(localStorage)")

                expire("first")
                expect(search).to_have_value("Sample")
                expect(search).to_be_focused()
                expect(page.locator("#filter")).to_have_value("stopped")
                expect(page.locator("#source-filter")).to_have_value("rss")
                expect(queue.first).to_have_attribute("data-hash", first)
                assert abs(page.evaluate("scrollY") - top) <= 5
                if width == 390:
                    assert page.locator("#downloads").evaluate("n => getComputedStyle(n).animationName") == "none"
                if pictures:
                    page.screenshot(path=f"{pictures}/queue-return-{width}.png")
                page.locator("#workspace").wait_for()
                if not page.locator('[data-view="torrent-search"]').is_visible():
                    page.locator(".app-navigation-toggle").click()
                page.locator('[data-view="torrent-search"]').click()
                expect(page.locator("#torrent-search")).to_be_visible()
                page.locator("#workspace").wait_for()
                if not page.locator('[data-view="downloads"]').is_visible():
                    page.locator(".app-navigation-toggle").click()
                page.locator('[data-view="downloads"]').click()
                expect(search).to_be_focused()
                expect(queue.first).to_have_attribute("data-hash", first)
                expect(search).to_have_value("Sample")
                expect(page.locator("#sort")).to_have_value("size")
                expect(page.locator("#sort-direction")).to_have_value("asc")
                expire("second")
                expect(search).to_have_value("")
                expect(page.locator("#page-size")).to_have_value("25")
                expect(page.locator("#filter")).to_have_value("all")
                expect(page.locator("#source-filter")).to_have_value("all")
                expect(queue.first).to_have_attribute("data-hash", f"{1:040x}")
                assert not errors, errors
                print("PASS", width, "SSO expiry, page 2, filters, focus and scroll restored, second account clean")
                context.close()
            browser.close()
        assert state["count"] == 6
    finally:
        server.should_exit = True
        worker.join(timeout=5)
        listener.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory))
