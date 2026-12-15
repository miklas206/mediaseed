"""MediaSeed Windows worker. Uses only Python's standard library and local FFmpeg."""

import ctypes
import getpass
import hashlib
import json
import os
import re
import secrets
import shutil
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path

BLOCK = 4194304
WINDOWS = os.name == "nt"
BASE = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "MediaSeed" / "PC"
IDLE_SECONDS = 300
ENCODER = Path(sys.executable).with_name("ffmpeg.exe") if WINDOWS else "ffmpeg"


def idle_time():
    """Input inactivity for this interactive logon, in seconds."""
    if not WINDOWS:
        return 0

    class Input(ctypes.Structure):
        _fields_ = [("size", wintypes.UINT), ("tick", wintypes.DWORD)]

    data = Input()
    data.size = ctypes.sizeof(data)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(data)):
        return 0
    return ((ctypes.windll.kernel32.GetTickCount() - data.tick) & 0xFFFFFFFF) // 1000


def protect(data, lock):
    if not WINDOWS:
        raise OSError("Windows is required to store a pairing")

    class Blob(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("data", ctypes.c_void_p)]

    raw = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.addressof(raw))
    result = Blob()
    crypt = ctypes.windll.crypt32
    fn = crypt.CryptProtectData if lock else crypt.CryptUnprotectData
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise OSError("Windows could not protect pairing data")
    try:
        return ctypes.string_at(result.data, result.length)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(result.data))


@contextmanager
def singleton(folder):
    import msvcrt

    with (folder / "worker.lock").open("a+b") as handle:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise UserMessage("MediaSeed kører allerede på denne pc.") from None
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


class UserMessage(Exception):
    pass


class Cancelled(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def address(base):
    url = urllib.parse.urlsplit(base)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username
        or url.password
        or url.path not in ("", "/")
        or url.query
        or url.fragment
    ):
        raise UserMessage(
            "Brug MediaSeeds fulde HTTPS-adresse uden sti, fx https://seed.eksempel.dk"
        )
    return "https://" + url.netloc


class Client:
    def __init__(self, base, token, context=None):
        self.base = address(base) + "/api/conversion-worker/"
        self.token = token
        self.http = urllib.request.build_opener(
            NoRedirect(),
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(
                context=context or ssl.create_default_context()
            ),
        )

    def call(self, path, payload=None, *, method="POST", block=None):
        headers = {
            "Authorization": "Bearer " + self.token,
            "User-Agent": "MediaSeed-PC/1",
        }
        data = None
        if block is not None:
            data = block
            headers.update(
                {
                    "Content-Type": "application/octet-stream",
                    "X-Block-SHA256": hashlib.sha256(data).hexdigest(),
                }
            )
        elif method != "GET":
            data = json.dumps(payload or {}).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data, headers, method=method)
        try:
            with self.http.open(req, timeout=50) as reply:
                raw = reply.read(BLOCK + 1 if method == "GET" else 65537)
                if method == "GET":
                    if (
                        not raw
                        or len(raw) > BLOCK
                        or hashlib.sha256(raw).hexdigest()
                        != reply.headers.get("X-Block-SHA256")
                    ):
                        raise ConnectionError("Invalid source block")
                    return raw
                if len(raw) > 65536:
                    raise ConnectionError("Unexpected response")
                try:
                    return json.loads(raw)
                except ValueError:
                    raise ConnectionError("Invalid response") from None
        except urllib.error.HTTPError as error:
            if error.code in (401, 403):
                raise UserMessage(
                    "Adgangen er udløbet eller fjernet. Par pc’en igen i MediaSeed."
                ) from None
            if error.code in (404, 409):
                raise Cancelled() from None
            if error.code in (413, 422, 507):
                raise ValueError("Check the file and available storage") from None
            raise ConnectionError("Server busy") from None
        except urllib.error.URLError as error:
            if isinstance(error.reason, ssl.SSLCertVerificationError):
                raise UserMessage(
                    "Windows stoler ikke på serverens certifikat. Kontrollér adressen og HTTPS-certifikatet."
                ) from None
            raise ConnectionError("Offline") from None


def pair(folder):
    url = address(input("MediaSeeds HTTPS-adresse: ").strip())
    code = getpass.getpass("Engangskode fra Konvertering → Bibliotek: ").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{32}", code):
        raise UserMessage("Kontrollér engangskoden.")
    key = secrets.token_urlsafe(32)
    protected = protect(json.dumps([url, key]).encode(), True)
    Client(url, code).call("join", {"key": key})
    temp = folder / "session.tmp"
    temp.write_bytes(protected)
    os.replace(temp, folder / "session.dpapi")
    return url, key


def encoding_args(encoder, bitrate):
    if bitrate not in (20, 30, 40):
        raise ValueError("Invalid rate")
    if encoder == "nvidia":
        return [
            "-c:v",
            "hevc_nvenc",
            "-preset",
            "p5",
            "-rc",
            "vbr",
            "-cq",
            "19",
            "-b:v",
            f"{bitrate}M",
            "-maxrate",
            f"{bitrate}M",
        ]
    return [
        "-c:v",
        "libx265",
        "-preset",
        "medium",
        "-crf",
        "19",
        "-x265-params",
        f"pools=2:frame-threads=2:vbv-maxrate={bitrate * 1000}:vbv-bufsize={bitrate * 2000}",
    ]


def detect(encoder_path=ENCODER):
    for encoder in ("nvidia", "cpu"):
        try:
            proc = subprocess.run(
                [
                    str(encoder_path),
                    "-hide_banner",
                    "-v",
                    "error",
                    "-nostdin",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=size=320x240:duration=0.25",
                    "-frames:v",
                    "2",
                    *encoding_args(encoder, 20),
                    "-f",
                    "null",
                    "-",
                ],
                timeout=30,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if proc.returncode == 0:
                return encoder
        except (OSError, subprocess.TimeoutExpired):
            pass
    raise UserMessage(
        "Ingen HEVC-encoder kunne starte. Kontrollér FFmpeg og grafikkortdriveren."
    )


def encode(source, target, encoder, bitrate, cancelled, encoder_path=ENCODER):
    scratch = target.with_name("partial.mkv")
    scratch.unlink(missing_ok=True)
    cmd = [
        str(encoder_path),
        "-nostdin",
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-format_whitelist",
        "matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,avi,mpegts,mpeg",
        "-i",
        str(source),
        "-map",
        "0:V:0",
        "-an",
        "-sn",
        "-dn",
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        *encoding_args(encoder, bitrate),
        "-f",
        "matroska",
        str(scratch),
    ]
    with subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS if WINDOWS else 0,
    ) as child:
        try:
            while child.poll() is None:
                if cancelled():
                    raise Cancelled()
                if scratch.exists() and scratch.stat().st_size >= source.stat().st_size:
                    raise ValueError("No saving")
                time.sleep(0.3)
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    child.kill()
        if child.returncode != 0:
            raise ValueError("Encoder failed")
    if not 0 < scratch.stat().st_size < source.stat().st_size:
        raise ValueError("No saving")
    os.replace(scratch, target)


class Worker:
    def __init__(self, client, folder, encoder):
        self.client, self.folder, self.encoder = client, folder, encoder
        self.job = None
        self.phase = "idle"
        self.progress = 0
        self.stopped = threading.Event()
        self.rejected = False

    def heartbeat(self, idle):
        return self.client.call(
            "heartbeat",
            {
                "idle": idle,
                "ready": True,
                "encoder": self.encoder,
                "job": self.job,
                "progress": self.progress,
                "phase": self.phase,
            },
        )["state"]

    def monitor(self):
        while not self.stopped.wait(8):
            try:
                if self.heartbeat(False) not in (
                    "claimed",
                    "checking",
                    "verified",
                    "complete",
                ):
                    self.rejected = True
            except (UserMessage, Cancelled, ValueError):
                self.rejected = True
            except OSError:
                # The server retains ownership until a confirmed result, failure or cancellation.
                continue
            if self.rejected:
                return

    def resume(self, job):
        root = self.folder / job["id"]
        root.mkdir(exist_ok=True)
        if root.resolve() != root:
            raise ValueError("Invalid work directory")
        source = root / "video.source"
        output = root / "output.mkv"
        total = job["size"]
        if job["block"] != BLOCK or total <= 0:
            raise ValueError()
        if not output.exists():
            self.phase = "download"
            print("Henter kildefil …", flush=True)
            with source.open("ab") as stream:
                start = stream.tell()
                if start > total:
                    raise ValueError()
                if shutil.disk_usage(root).free < total * 2 - start + 512 * 1024**2:
                    raise ValueError()
                while start < total:
                    if self.rejected:
                        raise Cancelled()
                    chunk = self.client.call(
                        self.job + "/source?offset=" + str(start), method="GET"
                    )
                    if len(chunk) != min(total - start, BLOCK):
                        raise ConnectionError("Incomplete block")
                    stream.write(chunk)
                    stream.flush()
                    start = stream.tell()
                    self.progress = 30 * start / total
            self.phase = "encoding"
            print("Konverterer video til HEVC …", flush=True)
            encode(source, output, self.encoder, job["bitrate"], lambda: self.rejected)
        self.phase = "upload"
        self.progress = 70
        print("Sender videoen tilbage til MediaSeed …", flush=True)
        with output.open("rb") as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
            size = output.stat().st_size
            at = job["received"]
            if not 0 <= at <= size:
                raise ValueError()
            stream.seek(at)
            while at < size:
                if self.rejected:
                    raise Cancelled()
                chunk = stream.read(BLOCK)
                reply = self.client.call(
                    self.job + "/output?offset=" + str(at), method="PUT", block=chunk
                )
                if reply["received"] != at + len(chunk):
                    raise ConnectionError()
                at += len(chunk)
                self.progress = 70 + 30 * at / size
        self.client.call(self.job + "/complete", {"size": size, "sha256": checksum})
        print(
            "Overførsel afsluttet. MediaSeed kontrollerer filen på serveren.",
            flush=True,
        )

    def clear(self, ident):
        if not re.fullmatch(r"[0-9a-f]{32}", ident):
            return
        root = self.folder / ident
        if root.exists() and root.resolve() == root:
            for name in ["video.source", "output.mkv", "partial.mkv"]:
                (root / name).unlink(missing_ok=True)
            if not any(root.iterdir()):
                root.rmdir()
        (self.folder / "current").unlink(missing_ok=True)

    def step(self, idle):
        previous = self.folder / "current"
        if previous.exists():
            ident = previous.read_text().strip()
            if not re.fullmatch(r"[0-9a-f]{32}", ident):
                raise UserMessage("Kontrollér den lokale arbejdsmappe.")
            self.job = ident
            try:
                if self.heartbeat(False) != "claimed":
                    self.clear(ident)
            except Cancelled:
                self.clear(ident)
            finally:
                self.job = None
        self.heartbeat(idle)
        job = self.client.call("claim")["job"]
        if not job:
            return False
        if not re.fullmatch(r"[0-9a-f]{32}", job["id"]):
            raise ValueError()
        self.job = job["id"]
        self.phase = "waiting"
        self.progress = 0
        self.rejected = False
        self.stopped.clear()
        tmp = self.folder / "current.tmp"
        tmp.write_text(self.job)
        os.replace(tmp, previous)
        thread = threading.Thread(target=self.monitor, daemon=True)
        thread.start()
        try:
            self.resume(job)
        except Cancelled:
            self.clear(self.job)
            print("Jobbet er trukket tilbage. Kontrollér køen i MediaSeed.", flush=True)
        except ValueError:
            self.client.call(self.job + "/fail")
            self.clear(self.job)
            print("Kontrollér plads og videokodning. Kilden er bevaret.", flush=True)
        else:
            self.clear(self.job)
        finally:
            self.stopped.set()
            thread.join(timeout=52)
            self.job = None
            self.phase = "idle"
            self.progress = 0
        return True


def main():
    if not WINDOWS:
        raise UserMessage("Åbn programmet i Windows 10 eller nyere på en 64-bit pc.")
    BASE.mkdir(exist_ok=True, parents=True)
    with singleton(BASE):
        keyfile = BASE / "session.dpapi"
        if "--forget" in sys.argv:
            keyfile.unlink(missing_ok=True)
            print("Parringen er fjernet her. Fjern også pc’en i MediaSeed.")
            return
        if "--pair" in sys.argv or not keyfile.exists():
            url, key = pair(BASE)
        else:
            url, key = json.loads(protect(keyfile.read_bytes(), False))
        folder = BASE / hashlib.sha256(key.encode()).hexdigest()[:20]
        folder.mkdir(exist_ok=True)
        encoder = detect()
        now = "--now" in sys.argv
        print(
            "Klar til MediaSeed med "
            + ("NVIDIA" if encoder == "nvidia" else "CPU")
            + "."
        )
        print(
            "Modtager valgte job nu."
            if now
            else "Starter nye job efter fem minutter uden tastatur- eller museaktivitet."
        )
        print(
            "Lad programmet være åbent. Ctrl+C afbryder forbindelsen. En reservation kan genoptages her."
        )
        worker = Worker(Client(url, key), folder, encoder)
        offline = False
        while True:
            try:
                worked = worker.step(now or idle_time() >= IDLE_SECONDS)
                if offline:
                    print("Forbindelsen er tilbage.")
                offline = False
                time.sleep(2 if worked else 10)
            except (OSError, Cancelled):
                if not offline:
                    print(
                        "Kontrollér netværket og den ledige plads. Prøver igen om ti sekunder."
                    )
                offline = True
                time.sleep(10)


if __name__ == "__main__":
    try:
        main()
    except UserMessage as e:
        print(e)
        sys.exit(1)
    except KeyboardInterrupt:
        print("Forbindelsen er lukket.")
    except Exception:  # noqa: BLE001 - never expose local credentials in a traceback
        print(
            "Kunne ikke gennemføre handlingen. Kontrollér adressen, pc-parringen og den lokale disk."
        )
        sys.exit(1)
