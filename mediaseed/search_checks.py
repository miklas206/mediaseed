"""Read metadata for results of an owned search, never a caller-provided URL."""

import asyncio
import base64
import time
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from .cleanup import source_hashes
from .search_files import manifest, safe_entry
from .search_probe import evidence, topic


class Group(BaseModel):
    model_config = ConfigDict(extra="forbid")
    indexes: list[StrictInt] = Field(min_length=1, max_length=6)

    @field_validator("indexes")
    @classmethod
    def exact_results(cls, indexes):
        if len(set(indexes)) != len(indexes) or not all(0 <= i < 10000 for i in indexes):
            raise ValueError("Invalid search indexes")
        return indexes


def remember(job, index, proof, selected):
    cache = job.setdefault("reviewed", {})
    now = time.monotonic()
    cache[index] = (proof, now, selected)
    # Large .torrent files live only in this short-lived job. Expiration never
    # weakens identity checks because the provider checks the proof again.
    size = 0
    for key in reversed(list(cache)):
        item, stamp, data = cache[key]
        size += len(data.get("base64", "")) + len(data.get("magnet", ""))
        if size > 6 * 1024**2 or now - stamp > 90 or job["displayed"].get(key) != item:
            del cache[key]


async def resolve(call, job, index, proof):
    # The VPN client serializes plugin lookups. A name/preview request for an
    # in-flight result should reuse that lookup, not enqueue the same work.
    async with job.setdefault("lookup_lock", asyncio.Lock()):
        return await resolve_once(call, job, index, proof)


async def resolve_once(call, job, index, proof):
    cached = job.get("reviewed", {}).get(index)
    if cached and cached[0] == proof and time.monotonic() - cached[1] <= 90:
        return cached[2]
    selected = await call("resolveChecked", {"id": job["id"], "offset": index, "key": proof[3]}, "POST")
    if (not isinstance(selected, dict) or selected.get("key") != proof[3]
            or selected.get("name") != proof[0] or selected.get("siteUrl", "") != proof[1]):
        raise HTTPException(409, "This result changed. Search again to check it.")
    return selected


def display_name(name):
    if isinstance(name, str) and len(name) <= 500 and "/" not in name and safe_entry(name, 0):
        return {"fullName": name}
    return {}


def public_metadata(selected):
    if selected.get("publicPlugin") is not True:
        return None, {}
    if selected.get("magnet"):
        identifier = topic(selected)
        query = parse_qs(urlsplit(selected["magnet"]).query, max_num_fields=100)
        return identifier, display_name(query.get("dn", [None])[0])
    raw = base64.b64decode(selected["base64"], validate=True)
    if len(raw) > 4 * 1024**2:
        raise ValueError("Invalid metadata size")
    info = source_hashes(content=raw, include_metadata=True, include_private=True, include_files=True)
    if info["private"]:
        return None, {}
    return info["hashes"][0], {k: info[k] for k in ("files", "fileCount", "truncated")} | display_name(info.get("name"))


def install_checks(app, authorized, ready, owned, call):
    dependency = Depends(authorized)
    slot = asyncio.Lock()

    @app.post("/api/search/{token}/preview")
    async def preview(token: str, index: int, key: str, session=dependency):
        state = await ready(session)
        job = owned(token, session)
        proof = job.get("displayed", {}).get(index)
        if not proof or not key or proof[3] != key or not job["sources"][index]["publicPlugin"]:
            raise HTTPException(409, "This result changed. Search again to check it.")
        if "search-files" not in state.get("torrentCapabilities", []):
            raise HTTPException(409, "Update MediaVPN to check availability.")
        try:
            async with asyncio.timeout(23):
                selected = await resolve(call, job, index, proof)
            identifier, details = public_metadata(selected)
        except (ValueError, KeyError, TypeError, IndexError, OverflowError, httpx.HTTPError, TimeoutError):
            raise HTTPException(503, "The source did not return verifiable metadata.") from None
        if not identifier or owned(token, session).get("displayed", {}).get(index) != proof:
            raise HTTPException(409, "This result changed. Search again to check it.")
        remember(job, index, proof, selected)
        return {"index": index, "key": key, **details}

    @app.post("/api/search/{token}/measure")
    async def measurements(token: str, body: Group, session=dependency):
        state = await ready(session)
        job = owned(token, session)
        requested = {i: job.get("displayed", {}).get(i) for i in body.indexes}
        if not all(requested.values()):
            raise HTTPException(409, "Refresh the search results before checking availability.")
        began = time.monotonic()
        observed, groups, manifests = {}, {}, {}
        lookups = 0

        def unknown(reason):
            return {"status": "unknown", "reason": reason}

        def reply(reason):
            # Never render an observation beside a different item if the
            # active result page changed while the tunnel was responding.
            current = owned(token, session).get("displayed", {})
            rows = []
            for index, proof in requested.items():
                fields = observed.get(index, unknown(reason))
                preview = manifests.get(index, {})
                if current.get(index) != proof:
                    fields, preview = unknown("changed"), {}
                rows.append({"index": index, "key": proof[3], "checkedAt": time.time(),
                             "durationMs": round((time.monotonic() - began) * 1000), **fields, **preview})
            return {"observations": rows}

        if "search-files" not in state.get("torrentCapabilities", []) or not all(p[3] for p in requested.values()):
            return reply("update")
        if slot.locked():
            return reply("busy")
        async with slot:
            # Resolve known direct magnets first. Each slow provider has to
            # share the same budget, leaving time for a single peer sample.
            sources = job["sources"]
            for index, proof in sorted(requested.items(), key=lambda pair: not sources[pair[0]].get("topicMagnet")):
                if owned(token, session).get("displayed", {}).get(index) != proof:
                    observed[index] = unknown("changed")
                    continue
                source = sources[index]
                if not source["publicPlugin"]:
                    observed[index] = unknown("private")
                    continue
                direct = source.get("topicMagnet")
                try:
                    if direct:
                        selected = {"publicPlugin": True, "magnet": direct}
                    else:
                        # Never label a skipped plugin lookup as a peer timeout.
                        remaining = (21 if len(requested) == 1 else 13) - (time.monotonic() - began)
                        if remaining < 2 and lookups:
                            observed[index] = unknown("deferred")
                            continue
                        lookups += 1
                        async with asyncio.timeout(max(2, remaining)):
                            selected = await resolve(call, job, index, proof)
                    identifier, preview = public_metadata(selected)
                    if not identifier:
                        observed[index] = unknown("private")
                        continue
                    if not direct:
                        remember(job, index, proof, selected)
                    manifests[index] = preview
                    groups.setdefault(identifier, []).append(index)
                except (TimeoutError, httpx.TimeoutException):
                    observed[index] = unknown("lookupTimeout")
                except HTTPException as error:
                    if error.status_code in {401, 403, 404, 410}:
                        raise
                    observed[index] = unknown("changed" if error.status_code == 409 else "metadata")
                except (ValueError, KeyError, TypeError, IndexError, OverflowError, httpx.HTTPError):
                    observed[index] = unknown("metadata")
            if not groups:
                return reply("metadata")
            # No native search lock is held for the duration of a measurement.
            # A user can still add a result, stop, change filters or search again.
            current = owned(token, session).get("displayed", {})
            groups = {k: ids for k, ids in groups.items() if any(current.get(i) == requested[i] for i in ids)}
            if not groups:
                return reply("changed")
            try:
                async with asyncio.timeout(27):
                    answers = await call("probes", {"hashes": list(groups)}, "POST")
                values = answers.get("observations") if isinstance(answers, dict) else None
                if not isinstance(values, list) or len(values) != len(groups):
                    return reply("unavailable")
                for indexes, value in zip(groups.values(), values, strict=True):
                    result = evidence(value)
                    for index in indexes:
                        observed[index] = result
                        if result.get("reason") == "private":
                            manifests.pop(index, None)
                        elif not manifests.get(index, {}).get("files") and result.get("checkedAt") and isinstance(value.get("files"), list):
                            entries = ((f.get("path"), f.get("size")) for f in value["files"][:512] if isinstance(f, dict))
                            files = manifest(entries, value.get("fileCount"))
                            preview = manifests.setdefault(index, {})
                            preview.update(files)
                            roots = {f["path"].split("/")[0] for f in files["files"]}
                            if len(roots) == 1 and not files["truncated"]:
                                preview.update(display_name(roots.pop()))
            except (TimeoutError, httpx.TimeoutException):
                return reply("timeout")
            except HTTPException as error:
                if error.status_code in {401, 403, 404, 410}:
                    raise
                return reply("unavailable")
            except (TypeError, ValueError, httpx.HTTPError):
                return reply("unavailable")
            return reply("unavailable")


async def legacy_results(call, query):
    """Keep earlier VPN releases usable while their companion app upgrades."""
    raw, total = [], 0
    original = query["sort"] == "original" and not query["minSeeders"] and query["direction"] == "asc"
    start = query["offset"] if original else 0
    for _ in range(10):
        page = await call("results", {"id": query["id"], "offset": start + len(raw), "limit": 50})
        if not isinstance(page, dict) or not isinstance(page.get("results"), list):
            raise HTTPException(503, "Søgningen er ikke tilgængelig. Søg igen.")
        items = page["results"][:50]
        for item in items:
            row = {**item, "index": start + len(raw)}
            for key in ("fileSize", "nbSeeders", "nbLeechers"):
                value = row.get(key)
                if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) < 19:
                    value = int(value)
                row[key] = value if type(value) is int and value >= 0 else None
            raw.append(row)
        total = page.get("total", len(raw))
        if original:
            return {**page, "results": raw}
        if not items or len(raw) >= total:
            break
    fields = {"name": "fileName", "source": "siteUrl", "size": "fileSize", "seeders": "nbSeeders",
              "leechers": "nbLeechers", "original": "index"}
    field = fields[query["sort"]]
    selected = [r for r in raw if not query["minSeeders"] or (r["nbSeeders"] or 0) >= query["minSeeders"]]
    known = [r for r in selected if r.get(field) is not None]
    known.sort(key=lambda r: str(r[field]).casefold() if field in {"fileName", "siteUrl"} else r[field],
               reverse=query["direction"] == "desc")
    known.extend(r for r in selected if r.get(field) is None)
    offset = query["offset"]
    return {"results": known[offset:offset + 50], "total": len(known), "unfiltered": total,
            "status": page.get("status"), "truncated": len(raw) < total}
