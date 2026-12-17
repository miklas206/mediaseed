"""One-worker admission for a managed app or VPN update. No torrent names leave the app."""

from contextlib import contextmanager
import hmac
import sqlite3
from pathlib import Path
import time
from typing import Literal

from fastapi import Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

RESERVED = (
    "MediaHub is updating the app. Wait for the update before starting another job."
)
LEASE_SECONDS = 90


class UpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["check", "hold", "release"]
    app: Literal["mediaseed", "mediavpn"]
    owner: str = Field(pattern=r"^[a-f0-9]{32}$")
    at: int = Field(strict=True)

    def verify(self, path, signature):
        if not path or abs(time.time() - self.at) > 45:
            return False
        try:
            token = Path(path).read_bytes().strip()
        except OSError:
            return False
        data = (
            f"mediahub-maintenance-v1:{self.app}:{self.action}:{self.owner}:{self.at}"
        )
        expected = hmac.digest(token, data.encode(), "sha256").hex()
        return len(token) >= 32 and hmac.compare_digest(
            expected.encode(), signature.encode()
        )


class UpdateGate:
    def __init__(self):
        self.owner = None
        self.until = 0
        self.writes = 0

    @property
    def held(self):
        return self.owner is not None and time.monotonic() < self.until

    @contextmanager
    def admission(self):
        # No await between checking a lease and registering admission. This also
        # covers RSS and other background starts that have no browser request.
        if self.held:
            raise HTTPException(409, RESERVED)
        self.writes += 1
        try:
            yield
        finally:
            self.writes -= 1

    def release(self, owner):
        if self.owner == owner:
            self.until = 0
            self.owner = None

    def claim(self, owner):
        if self.writes or (self.held and self.owner != owner):
            return False
        self.owner = owner
        self.until = time.monotonic() + LEASE_SECONDS
        return True

    def counts(self, database, uploader):
        with database() as db:
            conversions = db.execute(
                "SELECT COUNT(*) FROM media_conversions WHERE status NOT IN ('complete','cancelled','error')"
            ).fetchone()[0]
            moves = db.execute(
                "SELECT COUNT(*) FROM torrent_moves WHERE status NOT IN ('complete','needs_attention')"
            ).fetchone()[0]
        with uploader.database() as db:
            uploads = db.execute(
                "SELECT COUNT(*) FROM upload_jobs WHERE state IN ('queued','working')"
            ).fetchone()[0]
        return {
            key: count
            for key, count in {
                "conversions": conversions,
                "moves": moves,
                "uploads": uploads,
                "requests": self.writes,
            }.items()
            if count
        }


def install_update_gate(app, database, token_path, vpn_status, qbit):
    gate = app.state.update_gate = UpdateGate()

    @app.post("/api/hub/maintenance")
    async def maintenance(
        body: UpdateRequest, signature: str = Header("", alias="X-MediaHub-Job")
    ):
        if not body.verify(token_path, signature):
            raise HTTPException(403, "Managed update authorization required")
        owner = (body.app, body.owner)
        if body.action == "release":
            gate.release(owner)
            return {"held": False, "blockers": {}}
        if gate.held:
            if owner != gate.owner:
                return {"held": False, "blockers": {"maintenance": 1}}
            if body.action == "hold":
                gate.claim(owner)
            return {"held": True, "blockers": {}}
        try:
            blockers = gate.counts(database, app.state.native_uploader)
        except (sqlite3.Error, OSError):
            # A storage fault must never be treated as an empty queue.
            raise HTTPException(
                503,
                "Cannot verify conversion and upload jobs. Check free space and write access in app and uploader storage before updating.",
            ) from None
        if blockers:
            return {"held": False, "blockers": blockers}
        if body.action == "hold" and not gate.claim(owner):
            return {"held": False, "blockers": {"requests": 1}}
        try:
            # An app-only update keeps qBittorrent running. A VPN update can
            # replace its namespace, so also wait for current data transfers.
            if body.app == "mediavpn" and (await vpn_status()).get("downloadsEnabled"):
                response = await qbit(
                    "/api/v2/torrents/info", payload={"filter": "downloading"}
                )
                rows = response.json()
                if (
                    not response.is_success
                    or not isinstance(rows, list)
                    or not all(
                        isinstance(row, dict) and isinstance(row.get("state"), str)
                        for row in rows
                    )
                ):
                    raise HTTPException(503, "Cannot verify active transfers")
                count = sum(
                    row.get("state")
                    in {"downloading", "forcedDL", "metaDL", "forcedMetaDL"}
                    for row in rows
                )
                if count:
                    blockers["downloads"] = count
            if blockers and body.action == "hold":
                gate.release(owner)
            return {"held": gate.held and gate.owner == owner, "blockers": blockers}
        except BaseException:
            if body.action == "hold":
                gate.release(owner)
            raise

    return gate
