"""Lifecycle for one optional paired download. The original is never stopped or edited."""
import asyncio
import json
import secrets
import shutil
import time

from fastapi import HTTPException

from .recovery_proof import (
    DOWNLOADING, HELPER, SEEDING, STOPPED, account_key, active, blocked, eligible,
    fingerprint, private_ok, tracker_benefit,
)
from .recovery_search import RecoverySearch


QUEUED = {"queuedDL", "checkingDL", "checkingUP", "checkingResumeData"}


class RecoveryJobs(RecoverySearch):
    def save(self, record, **changes):
        record.update(changes)
        with self.database() as db:
            db.execute("INSERT OR REPLACE INTO recovery_pairs VALUES (?,?,?)",
                       (record["target"], record["targetAdded"], json.dumps(record)))
        self.jobs[record["target"]] = record

    @property
    def running(self):
        return next((job for job in self.jobs.values() if job.get("active")), None)

    def capacity(self, row, rows):
        destination = self.storage.describe(row.get("save_path"))
        if not destination:
            blocked("Choose an approved download folder")
        _, parent = self.storage.directory(destination["location"], destination["folder"], writable=True)
        left = 0
        for item in rows.values():
            if item.get("progress") != 1:
                if type(item.get("amount_left")) is not int or item["amount_left"] < 0:
                    blocked("The client could not verify the full queue.")
                left += item["amount_left"]
        reserve = (8 if destination["location"] == "local" else 2) * 1024**3
        if shutil.disk_usage(parent).free - left - row["total_size"] < reserve:
            blocked("Not enough unreserved storage for an extra copy.")
        name = HELPER + secrets.token_hex(12)
        destination = destination["path"] + "/" + name
        if not self.storage.describe(destination) or len(destination) > 1024:
            blocked("Choose an approved download folder")
        (parent / name).mkdir(mode=0o700)
        return destination

    def owns(self, job, row, *, new=False):
        if (not row or row.get("hash") != job["source"] or row.get("infohash_v1") != job["source"]
                or row.get("has_metadata") is not True or type(row.get("added_on")) is not int
                or row["added_on"] <= 0 or not new and row["added_on"] != job["sourceAdded"]
                or row.get("save_path") != job.get("folder")
                or row.get("total_size") != job["size"] or row.get("size") != job["size"]):
            return False
        if not job["managed"]:
            return (eligible(row) and self.protected(row) == job["sourcePrivate"]
                    and self.owner_key(row) == job["binding"])
        return (job["tag"] in [v.strip() for v in str(row.get("tags", "")).split(",")]
                and row.get("private") is job["sourcePrivate"]
                and row.get("auto_tmm") is False
                and row.get("download_path") in (job["folder"] + "/.incomplete", "")
                and job["folder"].split("/")[-1].startswith(HELPER))

    async def confirm_start(self, job, review):
        """qBittorrent acknowledges start before its torrent list catches up."""
        for delay in (0, .25, .5, .75, 1, 1.5):
            if delay:
                await asyncio.sleep(delay)
            await self.ready()
            rows = await self.inventory(job["target"], job["source"])
            target, source = rows.get(job["target"]), rows.get(job["source"])
            if not self.owns(job, source):
                blocked("The source changed. Search again.")
            if (not active(target) or fingerprint(target) != review["identity"]
                    or self.protected(target) != review["protected"]
                    or self.owner_key(target) != review["ownerKey"]):
                blocked("The original was paused, changed or finished.")
            self.verify_review(review)
            state = source.get("state")
            if state in DOWNLOADING | SEEDING:
                return "active"
            if state in QUEUED:
                return "queued"
            if state not in STOPPED:
                break
        blocked("The extra source could not be started.")

    async def start(self, review, choice):
        """Activate only the bound, still valid review. Never raise queue limits."""
        if self.running:
            blocked("Another extra source is active.")
        selected = await self.fresh(review, choice)
        if selected["kind"] == "peers":
            if review["protected"]:
                blocked("Private torrents cannot use public peer discovery.")
            await self.current(review)
            result = await self.request("search/refreshPeers",
                {"hash": review["hash"], "added": review["identity"][1]}, True)
            if result.get("reason") == "busy":
                blocked("The availability check is busy. Try again.")
            offered = result.get("offered", 0)
            return {"status": "peers" if offered else "none", "offered": offered}
        async with self.guard, self.cleanup.lock, self.credit.lock:
            if self.running:
                blocked("Another extra source is active.")
            target = await self.current(review)
            table, states = await self.pieces(target)
            if (table != review["layout"] or all(v == 2 for v in states)
                    or "verifiedAt" in review and states.count(2) != review["verifiedAt"]):
                blocked("The original was paused, changed or finished.")
            rows = await self.inventory()
            source = rows.get(selected["hash"])
            managed = selected["kind"] != "local"
            if managed and source is not None:
                blocked("The selected source is already in the queue. Search again.")
            if not managed:
                if (not eligible(source) or fingerprint(source) != selected["existing"]
                        or source["state"] not in DOWNLOADING | SEEDING
                        or self.owner_key(source) != selected["binding"]
                        or not self.permitted(source, review["policy"])):
                    blocked("The source changed. Search again.")
                match, available = await self.pieces(source)
                if match != table or not table.overlap(states, available):
                    blocked("The source changed. Search again.")
            folder = await asyncio.to_thread(self.capacity, target, rows) if managed else source["save_path"]
            job = {"source": selected["hash"], "target": target["hash"], "targetAdded": target["added_on"],
                   "sourceAdded": 0 if managed else source["added_on"], "folder": folder,
                   "targetFolder": target["save_path"], "targetPrivate": review["protected"],
                   "ownerKey": review["ownerKey"], "release": selected.get("id"), "benefitChecked": time.time(),
                   "sourcePrivate": selected["private"], "kind": selected["kind"],
                   "tag": "MediaSeed-Cleanup-" + secrets.token_hex(12) if managed else None,
                   "size": table.size, "proof": table.proof(), "managed": managed,
                   "automatic": review["automatic"], "account": selected.get("account"),
                   "binding": selected.get("binding"), "until": selected.get("until"), "free": selected.get("free"),
                   "name": selected["name"], "provider": selected["source"], "created": time.time(),
                   "active": True, "status": "preparing", "confirmed": 0, "last": time.time()}
            self.verify_review(review)
            self.save(job)
            try:
                if managed:
                    from .features import add_stopped
                    await add_stopped(self.credit._request, 1, content=selected["raw"],
                                      start=False, tag=job["tag"], savepath=folder)
                    for _ in range(25):
                        source = (await self.inventory(job["source"])).get(job["source"])
                        if self.owns(job, source, new=True) and source["state"] in STOPPED:
                            break
                        await asyncio.sleep(.2)
                    else:
                        blocked("The extra source could not be verified and remains paused.")
                    self.save(job, sourceAdded=source["added_on"])
                    match, _ = await self.pieces(source)
                    if match != table:
                        blocked("The source changed. Search again.")
                    if selected["kind"] == "tracker" and not private_ok(
                            selected, review["policy"]["onlyFree"], review["automatic"]):
                        blocked("The tracker benefit changed. Search again.")
                    await self.current(review)
                    source = (await self.inventory(job["source"])).get(job["source"])
                    if not self.owns(job, source) or source["state"] not in STOPPED:
                        blocked("The source changed. Search again.")
                    self.verify_review(review)
                    # Mark ownership before the call. If its reply is lost the
                    # worker may stop our source, but will never start it again.
                    self.save(job, status="starting", startPending=True)
                    result = await self.credit._request("/api/v2/torrents/start", "POST", {"hashes": job["source"]})
                    if not result.is_success:
                        blocked("The extra source could not be started.")
                    status = await self.confirm_start(job, review)
                    self.save(job, status=status, startPending=False)
                else:
                    self.save(job, status="active")
            except BaseException:
                if job["status"] == "starting":
                    self.save(job, status="stopping", reason="interrupted")
                else:
                    self.save(job, status="interrupted", active=False)
                raise
            return self.public_job(job)

    async def end(self, job, reason, source):
        """Stop only a helper we added. Never delete payload or pause a user's torrent."""
        if job["managed"] and source is not None:
            if not self.owns(job, source):
                self.save(job, active=False, status="changed")
                return
            if (source.get("progress") == 1 or source.get("state") in SEEDING) and job["sourcePrivate"]:
                self.save(job, active=False, status=reason, seeding=True)
                return
            # Even a STOPPED snapshot can predate an accepted start. If the
            # acknowledgement was lost, explicitly cancel the pending start
            # on our verified helper before releasing the slot.
            if (source.get("state") in DOWNLOADING | SEEDING | QUEUED
                    or job.get("startPending") and source.get("state") in STOPPED):
                self.save(job, status="stopping", reason=reason)
                result = await self.qbit("/api/v2/torrents/stop", "POST", {"hashes": job["source"]})
                if not result.is_success:
                    blocked("The extra source could not be stopped.")
                # qBittorrent can accept stop before the seeding state changes.
                # Never report success or admit another helper on that reply.
                # A pending start and stop can both be acknowledged while
                # the list still shows the state from before either command.
                if job.get("startPending"):
                    await asyncio.sleep(1.5)
                for delay in (.15, .35, .6, 1):
                    await asyncio.sleep(delay)
                    observed = (await self.inventory(job["source"])).get(job["source"])
                    if observed is None:
                        break
                    if not self.owns(job, observed):
                        self.save(job, active=False, status="changed")
                        return
                    if observed.get("state") in STOPPED | {"error", "missingFiles"}:
                        break
                else:
                    return
            elif source.get("state") not in STOPPED | {"error", "missingFiles"}:
                self.save(job, status="stopping", reason=reason)
                return
        self.save(job, active=False, status=reason)

    async def stop(self, key, added, reason="stopped"):
        async with self.guard, self.cleanup.lock:
            job = self.jobs.get(key)
            if not job or not job.get("active") or job["targetAdded"] != added:
                blocked("The source changed. Search again.")
            self.save(job, status="stopping", reason=reason)
            await self.ready()
            source = (await self.inventory(job["source"])).get(job["source"])
            await self.end(job, reason, source)
            return self.public_job(job)

    async def check_benefit(self, job):
        """Read fresh release metadata without requesting the .torrent again."""
        if time.time() - job["benefitChecked"] < 60:
            return True
        try:
            account, attrs = await self.tracker_attributes(job["account"], job["release"])
            if (account_key(account) != job["binding"] or not self.same_account(account)
                    or attrs.get("size") != job["size"] or str(attrs.get("info_hash", "")).lower() != job["source"]):
                return False
            summary = (await self.refresh_accounts([account]))[0]
            current = tracker_benefit(attrs, account, summary)
        except (HTTPException, OSError, ValueError, IndexError):
            return False
        if current["free"] != 100 or current["until"] is not None and current["until"] <= time.time() + 15:
            return False
        self.save(job, benefitChecked=time.time(), until=current["until"])
        return True

    async def run_pair(self, job):
        async with self.guard, self.cleanup.lock:
            if job is not self.running:
                return
            await self.ready()
            rows = await self.inventory(job["target"], job["source"])
            target, source = rows.get(job["target"]), rows.get(job["source"])
            if job["status"] in {"stopping", "preparing", "starting"}:
                return await self.end(job, job.get("reason", "interrupted"), source)
            if not self.owns(job, source):
                return await self.end(job, "changed", source)
            if (not eligible(target) or target["added_on"] != job["targetAdded"]
                    or target["total_size"] != job["size"] or target["save_path"] != job["targetFolder"]
                    or self.protected(target) != job["targetPrivate"] or self.owner_key(target) != job["ownerKey"]):
                return await self.end(job, "changed", source)
            if target["progress"] == 1:
                return await self.end(job, "complete", source)
            if not active(target) or source["state"] in STOPPED | {"missingFiles", "error"}:
                return await self.end(job, "paused", source)
            policy = self.policy()
            if (job["automatic"] and not policy["automatic"] or not self.permitted(target, policy)
                    or job["managed"] and job["targetPrivate"] and not job["sourcePrivate"] and not policy["sharePrivate"]
                    or job["kind"] == "tracker" and (policy["allowed"].get(job["account"]) != job["binding"]
                        or policy["onlyFree"] and (job["free"] != 100
                            or job["until"] is not None and job["until"] <= time.time() + 15))
                    or not job["managed"] and not self.permitted(source, policy)):
                return await self.end(job, "permission", source)
            if job["kind"] == "tracker" and policy["onlyFree"] and not await self.check_benefit(job):
                return await self.end(job, "permission", source)
            if time.time() - job["last"] > 1800:
                return await self.end(job, "idle", source)
            if source["state"] not in DOWNLOADING | SEEDING:
                if job["status"] != "queued":
                    self.save(job, status="queued")
                self.idle_pair = None
                return
            # Rechecking two unchanged maps can read hundreds of thousands
            # of digests. Only defer empty exchanges. Keep the identity, VPN,
            # benefit, pause and stop checks above on every single pass.
            marker = tuple((item.get("completed"), item["progress"], item["state"]) for item in (target, source))
            if self.idle_pair:
                previous, previous_marker, until = self.idle_pair
                if previous is job and previous_marker == marker and time.monotonic() < until:
                    return
            self.idle_pair = None
            params = {k: job[k] for k in ("source", "target", "sourceAdded", "targetAdded")}
            result = await self.request("torrents/exchange", params, True)
            if result.get("status") == "transport":
                # A freshly started client or a reconnecting peer can briefly
                # refuse a handshake. Keep retries bounded across restarts.
                if job.get("attempts", 0) >= 2:
                    return await self.end(job, "transport", source)
                self.save(job, status="waiting", attempts=job.get("attempts", 0) + 1)
                return
            if job.get("attempts"):
                self.save(job, attempts=0)
            if result.get("status") == "inactive":
                self.save(job, status="waiting")
                return
            gained = result.get("confirmed")
            if type(gained) is not int or not 0 <= gained <= 128 * 1024**2:
                blocked("The client could not verify the piece map.")
            if gained:
                self.save(job, status="verified", confirmed=min(job["size"], job["confirmed"] + gained), last=time.time())
            elif job["status"] != "waiting":
                self.save(job, status="waiting")
            # Offer the other half to our own helper too. Never upload into
            # another user-managed torrent without a separate explicit choice.
            exchanges = [result]
            if job["managed"] and source["state"] in DOWNLOADING and source["progress"] < 1:
                exchanges.append(await self.request("torrents/exchange", {
                    "source": job["target"], "target": job["source"],
                    "sourceAdded": job["targetAdded"], "targetAdded": job["sourceAdded"]}, True))
            if all(item.get("status") == "waiting" and item.get("offered") == 0
                   and item.get("confirmed") == 0 for item in exchanges):
                self.idle_pair = job, marker, time.monotonic() + 30
