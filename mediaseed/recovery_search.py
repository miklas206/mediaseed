"""Short-lived reviews. Neither a search token nor a .torrent leaves the worker."""
import asyncio
import base64
import time

from fastapi import HTTPException

from .recovery_proof import (
    DOWNLOADING, SEEDING, account_key, active, blocked, eligible, fingerprint,
    helper_file, layout, private_ok, query_name, tracker_benefit,
)
from .search_probe import evidence
from .tracker_sites import matching_accounts


class RecoverySearch:
    async def request(self, path, values=None, write=False):
        result = await self.qbit("/api/v2/" + path, "POST" if write else "GET", values or {})
        if not result.is_success:
            blocked("The client could not verify the source.")
        try:
            return result.json() if result.content else {}
        except ValueError:
            if write and result.text.strip() == "Ok.":
                return {}
            blocked("The client could not verify the source.")

    async def ready(self):
        state = await self.vpn_status()
        if not state.get("downloadsEnabled") or state.get("vpn") != "verified":
            blocked("Connect a verified MediaVPN profile first.")
        if not {"verified-exchange", "partial-exchange"}.issubset(state.get("torrentCapabilities") or []):
            blocked("Update MediaVPN to use extra sources.")

    async def inventory(self, *hashes):
        params = {"filter": "all"}
        if hashes:
            params["hashes"] = "|".join(hashes)
        else:
            params["limit"] = 501
        rows = await self.request("torrents/info", params)
        if (not isinstance(rows, list) or len(rows) > 500 or any(not isinstance(x, dict) for x in rows)
                or len({x.get("hash") for x in rows}) != len(rows)
                or hashes and any(x.get("hash") not in hashes for x in rows)):
            blocked("The client could not verify the full queue.")
        return {r["hash"]: r for r in rows}

    async def pieces(self, row):
        key = {"hash": row["hash"]}
        props = await self.request("torrents/properties", key)
        if (not isinstance(props, dict) or props.get("is_private", props.get("private")) is not row.get("private")
                or type(props.get("pieces_num")) is not int or not 1 <= props["pieces_num"] <= 131072):
            blocked("This torrent needs a supported v1 piece map and all files selected.")
        table = layout(row["total_size"], props.get("piece_size"), await self.request("torrents/pieceHashes", key))
        if props["pieces_num"] != len(table.digests):
            blocked("The client could not verify the piece map.")
        states = table.verify(await self.request("torrents/pieceStates", key))
        return table, states

    def protected(self, row):
        tracker = row.get("tracker")
        return (row.get("private") is not False
                or bool(tracker and matching_accounts(self.accounts(), tracker)))

    async def dht_enabled(self):
        prefs = await self.request("app/preferences")
        return isinstance(prefs, dict) and prefs.get("dht") is True

    def owner_key(self, row):
        if not self.protected(row):
            return None
        sites = matching_accounts(self.accounts(), row.get("tracker")) if row.get("tracker") else []
        return account_key(sites[0]) if len(sites) == 1 else ""

    def permitted(self, row, policy):
        if not self.protected(row):
            return True
        # A local copy can be used only for the approved private site. A
        # private torrent with no unambiguous owner stays out of automation.
        if not row.get("tracker"):
            return False
        accounts = matching_accounts(self.accounts(), row["tracker"])
        return len(accounts) == 1 and self.allowed(accounts[0], policy)

    def verify_review(self, review):
        if (review["policy"] != self.policy() or review.get("cancelled")
                or review["automatic"] and (not review["policy"]["automatic"]
                    or self.excluded(review["hash"], review["identity"][1]))
                or time.monotonic() - review["created"] > 300):
            blocked("Settings changed or this review expired. Search again.")

    async def current(self, review):
        self.verify_review(review)
        await self.ready()
        row = (await self.inventory(review["hash"])).get(review["hash"])
        if (not active(row) or fingerprint(row) != review["identity"] or self.protected(row) != review["protected"]
                or self.owner_key(row) != review["ownerKey"] or not self.permitted(row, review["policy"])
                or "stalledAt" in review and (row.get("completed") != review["stalledAt"] or row.get("dlspeed") != 0)):
            blocked("The original was paused, changed or finished.")
        self.verify_review(review)
        return row

    async def local_choices(self, review, rows, states):
        choices = []
        target = review["hash"]
        checked = 0
        for row in rows.values():
            if (not eligible(row) or row["hash"] == target or row.get("state") not in DOWNLOADING | SEEDING
                    or row["total_size"] != review["layout"].size or row["progress"] <= 0
                    or not self.permitted(row, review["policy"])):
                continue
            checked += 1
            if checked > 8:
                break
            self.verify_review(review)
            try:
                layout, available = await self.pieces(row)
            except HTTPException:
                continue
            if layout != review["layout"]:
                continue
            gain = layout.overlap(states, available)
            remaining = rows[target].get("amount_left")
            if type(remaining) is int and remaining >= 0:
                gain = min(gain, remaining)
            if gain > 0:
                choices.append({"kind": "local", "hash": row["hash"], "name": row["name"][:300],
                                "gain": gain, "existing": fingerprint(row), "source": "local",
                                "binding": self.owner_key(row),
                                "seeders": row.get("num_seeds"), "private": self.protected(row)})
        return sorted(choices, key=lambda x: -x["gain"])

    async def public_choices(self, review, rows, title):
        if review["protected"] and not review["policy"]["sharePrivate"]:
            return []
        await self.current(review)
        matches = await self.app.state.public_candidates(title, review["layout"].size)
        found, checked = [], 0
        for item in matches:
            if item["hash"] in rows or checked >= 3:
                continue
            await self.current(review)
            checked += 1
            sample = await self.request("search/assist", {"hash": item["hash"]}, True)
            score = evidence(sample)
            if score.get("reason") == "busy":
                review["issues"].add("busy")
                break
            # A count in a search listing cannot stand in for observed coverage.
            if score.get("percent") != 100 or not sample.get("base64"):
                continue
            try:
                raw = base64.b64decode(sample["base64"], validate=True)
                files = helper_file(raw, item["hash"], review["layout"])
            except (TypeError, ValueError, HTTPException):
                continue
            found.append({**item, "kind": "public", "raw": raw, "files": files, "private": False,
                          "checked": score["checkedAt"], "covered": 100, "seeders": score.get("seeds")})
            if len(found) >= (1 if review["automatic"] else 2):
                break
        return found

    async def private_choice(self, review, account, item, rows):
        self.verify_review(review)
        key = account["id"]
        await self.current(review)
        if not self.same_account(account) or not self.allowed(account, review["policy"]):
            blocked("Tracker permission changed. Review extra sources.")
        raw, attrs = await self.tracker_file(key, item["id"], item["proof"])
        torrent = str(attrs.get("info_hash", "")).lower()
        if (torrent in rows or not torrent or attrs.get("size") != review["layout"].size
                or not self.same_account(account)):
            return None
        files = helper_file(raw, torrent, review["layout"], account)
        benefit = tracker_benefit(attrs, account, (await self.refresh_accounts([account]))[0])
        if not private_ok(benefit, review["policy"]["onlyFree"], review["automatic"]):
            return None
        return {**benefit, "kind": "tracker", "hash": torrent, "raw": raw, "files": files,
                "account": key, "checked": time.time(), "source": account["name"], "private": True,
                "id": item["id"], "proof": item["proof"], "binding": account_key(account)}

    async def tracker_choices(self, review, rows, title):
        choices = []
        for account in self.accounts():
            if not self.allowed(account, review["policy"]):
                continue
            try:
                await self.current(review)
                result = await self.tracker_search(account["id"], title, None, False, False, "alive", {})
                checked = 0
                for item in sorted(result["results"], key=lambda x: -(x["seeders"] or 0)):
                    if item["size"] != review["layout"].size or not item["seeders"]:
                        continue
                    checked += 1
                    if checked > 3:
                        break
                    try:
                        match = await self.private_choice(review, account, item, rows)
                    except HTTPException:
                        continue
                    if match:
                        choices.append(match)
                        break
            except HTTPException:
                review["issues"].add("tracker")
            if len(choices) >= (1 if review["automatic"] else 3):
                break
        return choices

    async def discover(self, review):
        rows = await self.inventory()
        target = rows.get(review["hash"])
        if (not active(target) or fingerprint(target) != review["identity"]
                or self.protected(target) != review["protected"] or self.owner_key(target) != review["ownerKey"]):
            blocked("The original was paused, changed or finished.")
        if not self.permitted(target, review["policy"]):
            review["issues"].add("private")
            return []
        review["phase"] = "pieces"
        proof, states = await self.pieces(target)
        review["layout"] = proof
        if "verifiedAt" in review and states.count(2) != review["verifiedAt"]:
            blocked("The original was paused, changed or finished.")
        if all(v == 2 for v in states):
            return []
        local = await self.local_choices(review, rows, states)
        if local and review["automatic"]:
            return local[:1]
        title = query_name(target.get("name", ""))
        options = local[:3]
        can_public = not review["protected"] or review["policy"]["sharePrivate"]
        if can_public and not await self.dht_enabled():
            can_public = False
            review["issues"].add("dht")
        if can_public and not review["protected"]:
            options.append({"kind": "peers", "hash": target["hash"], "name": target["name"][:300],
                            "source": "peers", "private": False})
            if review.get("refreshFirst"):
                try:
                    outcome = await self.start(review, options[-1])
                except HTTPException:
                    # An occupied public measurement slot must not prevent a
                    # permitted tracker from supplying a verified source.
                    await self.current(review)
                    outcome = {}
                    review["issues"].add("busy")
                options.pop()
                if outcome.get("offered"):
                    review["peersOffered"] = True
                    return []
        if len(title) < 2:
            return options
        review["phase"] = "search"
        # Separate failures. Do not lose a usable local match when a provider
        # is offline. A private title is never shared without express consent.
        lookups = {"tracker": self.tracker_choices(review, rows, title)}
        if can_public:
            lookups["public"] = self.public_choices(review, rows, title)
        for label, result in zip(lookups, await asyncio.gather(*lookups.values(), return_exceptions=True)):
            if isinstance(result, BaseException):
                if isinstance(result, asyncio.CancelledError):
                    raise result
                review["issues"].add(label)
            else:
                options.extend(result)
        await self.current(review)
        return options

    async def fresh(self, review, choice):
        """Revalidate a provider reference, identity and discount at admission."""
        await self.current(review)
        if choice["kind"] in {"peers", "public"} and not await self.dht_enabled():
            blocked("Enable DHT to find extra public sources.")
        if choice["kind"] == "tracker":
            account = next((a for a in self.accounts() if a["id"] == choice["account"]), None)
            if account is None or account_key(account) != choice["binding"]:
                blocked("Tracker permission changed. Review extra sources.")
            updated = await self.private_choice(review, account, choice, await self.inventory())
            if (not updated or updated["hash"] != choice["hash"] or updated["free"] != choice["free"]
                    or updated["until"] != choice["until"] or updated["double"] != choice["double"]):
                blocked("The tracker benefit changed. Search again.")
            choice = updated
            if review["automatic"]:
                data = (await self.refresh_accounts([account]))[0]
                stats = data.get("stats") or {}
                up, down = stats.get("uploaded"), stats.get("downloaded")
                if (data.get("status") != "ok" or type(up) not in (int, float) or type(down) not in (int, float)
                        or up < 0 or down < 0 or up / max(1, down + review["layout"].size * 2) < .5):
                    blocked("Not enough verified tracker buffer for automatic help.")
        elif choice["kind"] == "public":
            if time.time() - choice["checked"] > 60:
                value = await self.request("search/assist", {"hash": choice["hash"]}, True)
                if evidence(value).get("percent") != 100 or value.get("base64") != base64.b64encode(choice["raw"]).decode():
                    blocked("Availability changed. Search again.")
            helper_file(choice["raw"], choice["hash"], review["layout"])
        return choice
