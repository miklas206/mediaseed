"""User-requested observations on an owned plugin result. No queue writes."""

import asyncio
import base64
import math
import re
import time

import httpx
from fastapi import Depends, HTTPException, Query

from .cleanup import source_hashes

MAX_DURATION = 40


def topic(selected):
    if selected.get("publicPlugin") is not True:
        return None
    if selected.get("magnet"):
        from .app import Magnet

        identifiers = source_hashes(magnet=Magnet(url=selected["magnet"]).url)
    else:
        raw = base64.b64decode(selected["base64"], validate=True)
        if len(raw) > 4 * 1024**2:
            raise ValueError("Torrent metadata too large")
        meta = source_hashes(content=raw, include_metadata=True, include_private=True)
        if meta["private"]:
            return None
        identifiers = meta["hashes"]
    identifier = identifiers[0]
    if not re.fullmatch(
        r"[a-f0-9]{40}(?:[a-f0-9]{24})?", identifier
    ) or not identifier.strip("0"):
        raise ValueError("Unknown metadata")
    return identifier


def evidence(value):
    """Do not promote stale, incomplete or malformed values to a positive result."""
    if isinstance(value, dict):
        stamp = value.get("checkedAt")
        if (
            type(stamp) in (float, int)
            and math.isfinite(stamp)
            and -5 <= time.time() - stamp <= 60
        ):
            state, amount = value.get("status"), value.get("percent")
            seeds = value.get("seeds")
            if state == "seeder" and type(seeds) is int and seeds > 0 and amount == 100:
                return {
                    "status": state,
                    "percent": 100,
                    "seeds": seeds,
                    "checkedAt": stamp,
                }
            if state == "complete" and amount == 100:
                return {"status": state, "percent": 100, "checkedAt": stamp}
            if state == "partial" and type(amount) is int and 0 <= amount < 100:
                return {"status": state, "percent": amount, "checkedAt": stamp}
            if state == "unknown" and value.get("reason") in (
                "metadata",
                "private",
                "timeout",
                "busy",
                "unavailable",
            ):
                return {
                    "status": "unknown",
                    "reason": value["reason"],
                    "checkedAt": stamp,
                }
    return {"status": "unknown", "reason": "unavailable"}


def install_probe(app, authorized, ready, owned, call, lock):
    session_dependency = Depends(authorized)
    slot = asyncio.Lock()

    @app.post("/api/search/{token}/probe")
    async def probe(
        token: str, index: int = Query(ge=0, le=10000), session=session_dependency
    ):
        began = time.monotonic()

        def result(fields):
            return {
                "checkedAt": time.time(),
                **fields,
                "durationMs": round(1000 * (time.monotonic() - began)),
            }

        def unknown(reason):
            return result({"status": "unknown", "reason": reason})

        state = await ready(session)
        job = owned(token, session)
        if "search-probe" not in state.get("torrentCapabilities", []):
            return unknown("update")
        if slot.locked():
            return unknown("busy")
        async with slot:
            try:
                async with asyncio.timeout(MAX_DURATION):
                    async with lock:
                        job = owned(token, session)
                        row = job.get("displayed", {}).get(index)
                        if not row:
                            raise HTTPException(
                                409,
                                "Refresh the search results before checking availability.",
                            )
                        job.pop("review", None)
                        if row[3]:
                            from .search_checks import resolve
                            selected = await resolve(call, job, index, row)
                        else:
                            selected = await call(
                                "resolve", {"id": job["id"], "offset": index}, "POST"
                            )
                        if (
                            not isinstance(selected, dict)
                            or selected.get("name") != row[0]
                            or selected.get("siteUrl", "") != row[1]
                        ):
                            return unknown("changed")
                        identifier = topic(selected)
                        if not identifier:
                            return unknown("private")
                        # Bind the subsequent review to the same selection (one bounded entry).
                        job["review"] = (index, row, time.monotonic(), selected)
                    answer = await call("probe", {"hash": identifier}, "POST")
                    # A second search invalidates the first search and its observation.
                    if owned(token, session).get("displayed", {}).get(index) != row:
                        return unknown("changed")
                    return result(evidence(answer))
            except (TimeoutError, httpx.TimeoutException):
                return unknown("timeout")
            except HTTPException as error:
                if error.status_code in {401, 403, 404, 409, 410}:
                    raise
                return unknown("unavailable")
            except (
                ValueError,
                TypeError,
                KeyError,
                IndexError,
                OverflowError,
                httpx.HTTPError,
            ):
                return unknown("metadata")
