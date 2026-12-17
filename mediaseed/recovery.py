"""Opt-in tracker permissions and a bounded server-side stalled download worker."""
import asyncio
import json
import secrets
import time

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .recovery_jobs import RecoveryJobs
from .recovery_proof import (
    HASH, HELPER, account_key, active, blocked, fingerprint,
)


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    automatic: StrictBool
    sharePrivate: StrictBool
    onlyFree: StrictBool
    trackers: list[str] = Field(max_length=10)


class AutomaticChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(pattern=r"^[a-f0-9]{32}$")
    choice: str = Field(pattern=r"^[a-f0-9]{32}$")


class Recovery(RecoveryJobs):
    def __init__(self, app, database, qbit, vpn_status, storage, cleanup, credit, accounts,
                 tracker_search, tracker_file, refresh_accounts, tracker_attributes):
        self.app, self.database, self.qbit, self.vpn_status = app, database, qbit, vpn_status
        self.storage, self.cleanup, self.credit, self.accounts = storage, cleanup, credit, accounts
        self.tracker_search, self.tracker_file, self.refresh_accounts = tracker_search, tracker_file, refresh_accounts
        self.tracker_attributes = tracker_attributes
        self.guard = asyncio.Lock()
        self.reviews, self.observations = {}, {}
        self.next_scan = 0
        self.auto_review = None
        self.idle_pair = None
        with database() as db:
            db.execute("CREATE TABLE IF NOT EXISTS recovery_preferences (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS recovery_pairs (target TEXT PRIMARY KEY, added INTEGER NOT NULL, payload TEXT NOT NULL)")
            self.jobs = {k: json.loads(v) for k, v in db.execute("SELECT target,payload FROM recovery_pairs")}

    def policy(self):
        with self.database() as db:
            row = db.execute("SELECT payload FROM recovery_preferences WHERE id=1").fetchone()
        config = json.loads(row[0]) if row else dict(automatic=True, onlyFree=True, sharePrivate=False, allowed={})
        if config["allowed"]:
            config["allowed"] = {a["id"]: account_key(a) for a in self.accounts() if self.allowed(a, config)}
        return config

    @staticmethod
    def allowed(account, config):
        return config["allowed"].get(account["id"]) == account_key(account)

    def same_account(self, account):
        return any(a["id"] == account["id"] and account_key(a) == account_key(account) for a in self.accounts())

    def settings(self):
        config = self.policy()
        sites = [{"id": a["id"], "name": a["name"]} for a in self.accounts()]
        return {"trackers": list(config.pop("allowed")), **config, "accounts": sites}

    async def configure(self, body):
        keys = set(body.trackers)
        allowed = {a["id"]: account_key(a) for a in self.accounts() if a["id"] in keys}
        if set(allowed) != keys or len(keys) != len(body.trackers) or body.sharePrivate and not keys:
            blocked("Choose an authorized tracker before sharing private titles.")
        config = {**body.model_dump(exclude={"trackers"}), "allowed": allowed}
        async with self.guard:
            with self.database() as db:
                db.execute("INSERT OR REPLACE INTO recovery_preferences VALUES (1,?)", (json.dumps(config),))
            self.cancel_all()
            self.observations.clear()
        if self.running:
            await self.tick()
        return self.settings()

    def cancel_all(self):
        for review in self.reviews.values():
            review["cancelled"] = True
            if (task := review.get("task")) and not task.done():
                task.cancel()

    async def close(self):
        self.cancel_all()
        await asyncio.gather(*(r["task"] for r in self.reviews.values() if r.get("task")), return_exceptions=True)
        self.reviews.clear()

    def prune(self):
        for key, review in list(self.reviews.items()):
            if (review.get("cancelled") or time.monotonic() - review["created"] > 300) and review["task"].done():
                self.reviews.pop(key, None)

    def pending(self):
        return next((r for r in self.reviews.values() if not r["task"].done()), None)

    @staticmethod
    def public_job(job):
        return {key: job[key] for key in ("active", "automatic", "status", "name", "provider", "kind",
                "confirmed", "seeding", "sourcePrivate", "managed", "until", "size") if key in job}

    def snapshot(self, row):
        if not isinstance(row, dict):
            return None
        key = row.get("hash")
        if HELPER in str(row.get("save_path", "")):
            return {"status": "helper", "available": False}
        job = self.jobs.get(key)
        if job and job["targetAdded"] == row.get("added_on") and not job.get("retryAllowed"):
            return {**self.public_job(job), "available": active(row), "excluded": not job.get("active")}
        review = self.pending()
        if review and review["hash"] == key and review["identity"][1] == row.get("added_on"):
            return {"status": review["phase"], "available": active(row), "automatic": review["automatic"]}
        observation = self.observations.get(key)
        if observation and observation["added"] == row.get("added_on") and active(row):
            return {"status": observation["status"], "available": True, "automatic": True,
                    "minutes": max(0, int((time.monotonic() - observation["since"]) / 60))}
        return None

    def excluded(self, key, added):
        job = self.jobs.get(key)
        return bool(job and job["targetAdded"] == added and not job["active"] and not job.get("retryAllowed"))

    async def set_automatic(self, key, added, enabled):
        # This exemption never opts a private site or public sharing in. A new
        # import does not inherit the previous torrent's local preference.
        async with self.guard:
            await self.ready()
            row = (await self.inventory(key)).get(key)
            if not active(row) or row["added_on"] != added:
                blocked("The original was paused, changed or finished.")
            job = self.jobs.get(key)
            if job and job["targetAdded"] == added and job["active"]:
                blocked("Stop the extra source before changing help for this download.")
            if self.auto_review and self.auto_review["hash"] == key:
                self.auto_review["cancelled"] = True
            self.observations.pop(key, None)
            if not job or job["targetAdded"] != added:
                job = {"target": key, "targetAdded": added, "active": False, "status": "excluded"}
            self.save(job, retryAllowed=enabled)
            return {"excluded": not enabled}

    def review(self, row, automatic):
        return {"hash": row["hash"], "identity": fingerprint(row), "protected": self.protected(row),
                "ownerKey": self.owner_key(row), "policy": self.policy(), "automatic": automatic, "issues": set(), "choices": {},
                "created": time.monotonic(), "phase": "pieces"}

    async def begin(self, key, added, owner):
        self.prune()
        if ((previous := self.pending()) and previous.get("owner") == owner and previous["hash"] == key
                and previous["identity"][1] == added):
            self.verify_review(previous)
            return self.present(previous)
        await self.ready()
        row = (await self.inventory(key)).get(key)
        if not active(row) or row["added_on"] != added:
            blocked("Keep the original running with all files selected and v1 metadata available.")
        if self.running or self.pending() or self.auto_review:
            blocked("Another extra source is active.")
        for token, old in list(self.reviews.items()):
            if old["owner"] == owner or len(self.reviews) >= 4:
                self.reviews.pop(token, None)
        review = {**self.review(row, False), "owner": owner, "token": secrets.token_hex(16)}
        self.reviews[review["token"]] = review
        review["task"] = asyncio.create_task(self.lookup(review), name="mediaseed-source-review")
        return self.present(review)

    async def lookup(self, review):
        try:
            async with asyncio.timeout(105):
                with self.app.state.update_gate.admission():
                    options = await self.discover(review)
                    self.verify_review(review)
                    review["choices"] = {secrets.token_hex(16): option for option in options}
                    review["phase"] = "ready"
        except HTTPException as error:
            review.update(phase="failed", message=str(error.detail))
        except Exception:
            review.update(phase="failed", message="The source search did not finish. Try again.")

    def owned(self, token, owner):
        review = self.reviews.get(token)
        if not review or review["owner"] != owner:
            raise HTTPException(404, "Source review not found.")
        self.verify_review(review)
        return review

    def present(self, review):
        choices = []
        for token, option in review["choices"].items():
            fields = ("kind", "gain", "name", "source", "covered", "seeders", "private", "free", "until", "double")
            public = {key: option[key] for key in fields if key in option}
            choices.append({**public, "choice": token, "files": option.get("files", [])})
        return {"token": review["token"], "phase": review["phase"], "issues": sorted(review["issues"]),
                "message": review.get("message"), "private": review["protected"], "size": review["identity"][2],
                "choices": choices}

    async def activate(self, body, owner):
        review = self.owned(body.token, owner)
        selected = review["choices"].get(body.choice)
        if not selected or review["phase"] != "ready":
            blocked("The source changed. Search again.")
        review["phase"] = "starting"
        try:
            return await self.start(review, selected)
        finally:
            self.reviews.pop(body.token, None)


    async def monitor(self):
        if not self.policy()["automatic"]:
            self.observations.clear()
            return
        now = time.monotonic()
        if now < self.next_scan or self.pending():
            return
        self.next_scan = now + 60
        try:
            await self.ready()
            rows = await self.inventory()
        except HTTPException:
            self.observations.clear()
            return
        policy = self.policy()
        candidates = []
        current = {}
        # Sample only new candidates and keep each pass bounded, even if an
        # entire queue has stalled. A byte count alone includes partial pieces.
        samples = 4
        for key, row in rows.items():
            if not active(row) or not self.permitted(row, policy):
                continue
            if self.excluded(key, row["added_on"]):
                # An explicit stop, pause or prior attempt is durable per import.
                continue
            marker = row.get("completed")
            if type(marker) is not int or marker < 0 or row.get("dlspeed") != 0:
                continue
            seen = self.observations.get(key)
            if (not seen or seen["added"] != row["added_on"] or seen["marker"] != marker
                    or now - seen["at"] > 180 or seen["identity"] != fingerprint(row)
                    or seen["ownerKey"] != self.owner_key(row)):
                if not samples:
                    continue
                samples -= 1
                try:
                    props = await self.request("torrents/properties", {"hash": key})
                except HTTPException:
                    continue
                have = props.get("pieces_have") if isinstance(props, dict) else None
                if type(have) is not int or not 0 <= have <= 131072:
                    continue
                seen = {"marker": marker, "verified": have, "identity": fingerprint(row), "ownerKey": self.owner_key(row),
                        "added": row["added_on"], "since": now,
                        "status": "observing", "next": now + 900}
            seen["at"] = now
            current[key] = seen
            if now >= seen["next"] and row.get("dlspeed") == 0:
                candidates.append((seen["next"], key))
        if policy != self.policy():
            return
        self.observations = current
        if not candidates or self.running or not policy["automatic"]:
            return
        _, key = min(candidates)
        seen = current[key]
        seen["next"] = now + 3600
        row = rows[key]
        if self.excluded(key, row["added_on"]):
            current.pop(key, None)
            return
        review = self.review(row, True)
        review.update(stalledAt=seen["marker"], verifiedAt=seen["verified"],
                      refreshFirst=not seen.get("triedPeers"))
        seen["status"] = "search"
        self.auto_review = review
        try:
            async with asyncio.timeout(135):
                # Before any external lookup make sure the observed download
                # really has stalled. A newly verified piece restarts the timer.
                latest = await self.current(review)
                if latest.get("completed") != seen["marker"] or latest.get("dlspeed") != 0:
                    seen["status"] = "observing"
                    return
                props = await self.request("torrents/properties", {"hash": key})
                if not isinstance(props, dict) or props.get("pieces_have") != seen["verified"]:
                    self.observations.pop(key, None)
                    return
                options = await self.discover(review)
                if review.get("peersOffered"):
                    seen.update(status="peers", triedPeers=True, next=time.monotonic() + 900)
                    return
                if self.pending():
                    seen["status"] = "observing"
                    return
                # After the first grace period, prefer a proven match to
                # repeatedly offering the same set of incomplete peers.
                for kind in ("local", "public", "tracker", "peers"):
                    choice = next((option for option in options if option["kind"] == kind), None)
                    if choice:
                        latest = await self.current(review)
                        if latest.get("completed") != seen["marker"] or latest.get("dlspeed") != 0:
                            seen["status"] = "observing"
                            return
                        outcome = await self.start(review, choice)
                        if kind != "peers" or outcome.get("offered"):
                            seen["status"] = outcome["status"]
                            return
                seen["status"] = "none"
        except (HTTPException, TimeoutError, ValueError, OSError):
            seen["status"] = "unavailable"
        finally:
            self.auto_review = None

    async def tick(self):
        self.prune()
        if self.guard.locked() or self.app.state.update_gate.held:
            return
        with self.app.state.update_gate.admission():
            if job := self.running:
                try:
                    await self.run_pair(job)
                except (HTTPException, OSError, ValueError):
                    if job.get("status") not in {"preparing", "starting", "stopping"}:
                        self.save(job, status="stopping", reason="unavailable")
                return
            await self.monitor()


def install_recovery(app, authorized, *args):
    recovery = app.state.recovery = Recovery(app, *args)

    def operator(session, admin=False):
        if session.get("role") not in ({"administrator"} if admin else {"user", "administrator"}):
            raise HTTPException(403, "Administrator access required" if admin else "Read-only app access")
        return session["digest"]

    @app.get("/api/recovery/settings")
    async def preferences(session=Depends(authorized)):
        operator(session, True)
        return recovery.settings()

    @app.put("/api/recovery/settings")
    async def configure(body: Preferences, session=Depends(authorized)):
        operator(session, True)
        return await recovery.configure(body)

    @app.put("/api/recovery/{key}/automatic")
    async def automatic(key: str, body: AutomaticChoice, added: int = Query(gt=0), session=Depends(authorized)):
        operator(session)
        if not HASH.fullmatch(key):
            raise HTTPException(422, "Invalid torrent hash")
        return await recovery.set_automatic(key, added, body.enabled)

    @app.post("/api/recovery/{key}/find")
    async def find(key: str, added: int = Query(gt=0), session=Depends(authorized)):
        owner = operator(session)
        if not HASH.fullmatch(key):
            raise HTTPException(422, "Invalid torrent hash")
        return await recovery.begin(key, added, owner)

    @app.get("/api/recovery/review/{token}")
    async def review(token: str, session=Depends(authorized)):
        return recovery.present(recovery.owned(token, operator(session)))

    @app.post("/api/recovery/review/{token}/cancel")
    async def cancel(token: str, session=Depends(authorized)):
        value = recovery.owned(token, operator(session))
        if value["phase"] == "starting":
            blocked("Another extra source is active.")
        value["cancelled"] = True
        value["task"].cancel()
        return {"cancelled": True}

    @app.post("/api/recovery/activate")
    async def activate(body: Selection, session=Depends(authorized)):
        return await recovery.activate(body, operator(session))

    @app.post("/api/recovery/{key}/stop")
    async def stop(key: str, added: int = Query(gt=0), session=Depends(authorized)):
        operator(session)
        if not HASH.fullmatch(key):
            raise HTTPException(422, "Invalid torrent hash")
        return await recovery.stop(key, added)

    return recovery
