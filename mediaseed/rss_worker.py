import asyncio
import hashlib
import json
import re
import time
import unicodedata
from contextlib import nullcontext
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from fastapi import HTTPException

from mediaseed.cleanup import source_hashes, CleanupPolicy
from mediaseed.activity import Activity
from mediaseed import feed_uploads
from mediaseed.rss_budget import RssBudget


def title_matches(title, feed):
    def normalize(value):
        return ' '.join(re.sub(r'[^\w]+', ' ', unicodedata.normalize('NFKC', value).casefold().replace('_', ' ')).split())
    title = normalize(title)
    include, exclude = feed.get('include', []), feed.get('exclude', [])
    return (not include or any(normalize(value) in title for value in include)) and not any(normalize(value) in title for value in exclude)


def date_matches(article, start):
    if not start:
        return True
    try:
        value = article.get("date", "")
        try:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            stamp = parsedate_to_datetime(value)
        threshold = datetime.fromisoformat(start.replace("Z", "+00:00"))
        return stamp.tzinfo is not None and stamp <= datetime.now(timezone.utc) and stamp >= threshold
    except (TypeError, ValueError, AttributeError):
        return False


class RssWorker:
    def __init__(self, database, rows, qbit, vpn_status, storage=None):
        self.database, self.rows, self.qbit, self.vpn_status = database, rows, qbit, vpn_status
        self.gate = None
        self.storage = storage
        self.budget = RssBudget(database, qbit, storage, vpn_status)
        self.lock = asyncio.Lock()
        self.reports = {}
        self.benefits_lookup = None
        self.cleanup = None
        self.metadata_budget = 6
        self.activity = Activity(database)
        with database() as connection:
            connection.execute("CREATE TABLE IF NOT EXISTS rss_history (token TEXT PRIMARY KEY, feed TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL, torrent_hash TEXT)")
            connection.execute("CREATE TABLE IF NOT EXISTS rss_observations (feed TEXT NOT NULL, token TEXT NOT NULL, title TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY(feed,token))")

        with database() as connection:
            connection.execute("CREATE TABLE IF NOT EXISTS rss_pending_starts (torrent_hash TEXT PRIMARY KEY, feed TEXT NOT NULL, revision TEXT NOT NULL)")
            feed_uploads.migrate(connection)
            connection.execute(
                "CREATE TABLE IF NOT EXISTS rss_checks (feed TEXT PRIMARY KEY, "
                "revision TEXT NOT NULL, finished REAL NOT NULL, added INTEGER NOT NULL, "
                "outcome TEXT NOT NULL)"
            )

    @classmethod
    def check_revision(cls, feed):
        # Pausing a feed should not hide its receipt. Editing the sources should.
        return cls.revision({k: v for k, v in feed.items() if k != "enabled"})

    def last_checks(self, feeds):
        with self.database() as connection:
            receipts = {
                key: (revision, {"at": stamp, "added": count, "outcome": outcome})
                for key, revision, stamp, count, outcome in connection.execute(
                    "SELECT feed, revision, finished, added, outcome FROM rss_checks"
                )
            }
        return {
            feed["id"]: receipts[feed["id"]][1] for feed in feeds
            if feed["id"] in receipts
            and self.check_revision(feed) == receipts[feed["id"]][0]
        }

    def check_cursor(self):
        # Claims store whole seconds and one torrent has both article and file
        # tokens. A row cursor avoids both rounding errors and adjacent repeats.
        with self.database() as connection:
            return connection.execute("SELECT COALESCE(MAX(rowid), 0) FROM rss_history").fetchone()[0]

    def save_check(self, feed, start, outcome):
        # Only counters and a bounded state are kept. Never persist URLs or exception text.
        with self.database() as connection:
            count = connection.execute(
                "SELECT COUNT(DISTINCT torrent_hash) FROM rss_history WHERE feed=? AND status='added' AND rowid>?",
                (feed["id"], start),
            ).fetchone()[0]
            connection.execute(
                "INSERT OR REPLACE INTO rss_checks VALUES (?,?,?,?,?)",
                (feed["id"], self.check_revision(feed), time.time(), count, outcome),
            )
            connection.execute(
                "DELETE FROM rss_checks WHERE feed NOT IN "
                "(SELECT feed FROM rss_checks ORDER BY finished DESC LIMIT 100)"
            )

    def observe(self, feed, token, article, status):
        if status in {'added', 'import_unconfirmed', 'metadata_unknown', 'badges_unverified', 'too_large', 'size_unknown'}:
            self.activity.record('rss', token, article.get('title', ''), status, feed=feed['id'])
        with self.database() as connection:
            connection.execute("INSERT INTO rss_observations VALUES (?,?,?,?,?) ON CONFLICT(feed,token) DO UPDATE SET status=excluded.status,created=excluded.created WHERE NOT (rss_observations.status='added' AND excluded.status='already_processed')", (feed['id'], token, str(article.get('title', ''))[:300], status, time.time()))
            connection.execute("DELETE FROM rss_observations WHERE rowid NOT IN (SELECT rowid FROM rss_observations ORDER BY created DESC LIMIT 1000)")

    def history(self, identifier):
        with self.database() as connection:
            rows = connection.execute("SELECT title,status,created FROM rss_observations WHERE feed=? ORDER BY created DESC LIMIT 100", (identifier,)).fetchall()
        return [dict(zip(('title','status','created'), row)) for row in rows]

    def destination(self, feed):
        folder = feed.get("folder", "")
        if feed.get("location") is not None:
            if self.storage is None:
                raise HTTPException(409, "Download folder is unavailable or read-only")
            return self.storage.destination(feed["location"], folder)
        # Preserve legacy local feed paths without silently moving old downloads.
        if folder and (not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*", folder) or folder.split("/")[0] == "media"):
            raise HTTPException(422, "Choose an approved download folder")
        return "/downloads" + ("/" + folder if folder else "")

    @staticmethod
    def revision(feed):
        return hashlib.sha256(json.dumps(feed, sort_keys=True).encode()).hexdigest()

    async def start_pending(self):
        with self.database() as connection:
            pending = connection.execute("SELECT torrent_hash,feed,revision FROM rss_pending_starts").fetchall()
        for identifier, feed_id, revision in pending:
            feed = next((row for row in self.rows("feeds") if row["id"] == feed_id), None)
            if not feed or not feed.get("enabled") or self.revision(feed) != revision:
                with self.database() as connection:
                    connection.execute("DELETE FROM rss_pending_starts WHERE torrent_hash=?", (identifier,))
                continue
            if self.cleanup:
                policy = self.cleanup.public(identifier)
                if policy.get("status") not in {"active", "disabled"}:
                    self.reports[feed_id] = "Cleanup preparation pending; torrent added paused"
                    continue
            if not (await self.vpn_status()).get("downloadsEnabled"):
                return
            destination = self.destination(feed)
            if not await self.budget.may_start(identifier, destination):
                self.reports[feed_id] = "Waiting for verified RSS space"
                continue
            if feed not in self.rows("feeds"):
                continue
            await self.qbit("/api/v2/torrents/topPrio", "POST", {"hashes": identifier})
            if feed not in self.rows("feeds") or not (await self.vpn_status()).get("downloadsEnabled"):
                continue
            await self.qbit("/api/v2/torrents/start", "POST", {"hashes": identifier})
            with self.database() as connection:
                connection.execute("DELETE FROM rss_pending_starts WHERE torrent_hash=?", (identifier,))
            self.reports[feed_id] = "Torrent tilføjet til VPN-downloadkø"

    async def tick(self):
        async with self.lock:
            if self.gate and self.gate.held:
                return
            # Reserve intake for the complete check -> import -> start sequence.
            with self.gate.admission() if self.gate else nullcontext():
                await self.run_feeds()

    async def run_feeds(self):
        self.metadata_budget = 6
        if not (await self.vpn_status()).get("downloadsEnabled"):
            return
        await self.budget.reconcile()
        await self.start_pending()
        feeds = [row for row in self.rows("feeds") if row.get("enabled")][:20]
        if not feeds:
            return
        requested = self.check_cursor()
        try:
            response = await self.qbit("/api/v2/rss/items", payload={"withData": "true"})
            items = response.json()
            if not isinstance(items, dict):
                raise ValueError("Invalid RSS response")
        except Exception:
            for feed in feeds:
                self.save_check(feed, requested, "unavailable")
                self.reports[feed["id"]] = "Feed kunne ikke hentes"
            return
        for feed in self.budget.order(feeds):
            started = self.check_cursor()
            outcome = "checked"
            try:
                await self.process(feed, items)
            except HTTPException as error:
                self.reports[feed["id"]] = str(error.detail)
                outcome = "failed"
            except Exception:
                self.reports[feed["id"]] = "Afventer VPN eller gyldige feedposter"
                outcome = "failed"
            report = self.reports.get(feed["id"], "")
            if any(reason in report for reason in (
                "Feed kunne ikke hentes", "Tilføjelse ikke bekræftet",
                "Afventer VPN eller gyldige feedposter", "Kun NordicBytes-feeds",
            )):
                outcome = "failed"
            self.save_check(feed, started, outcome)

    async def process(self, feed, items):
        second_id = self.second_id(feed)
        sources = [(feed["id"], feed["url"])]
        if feed.get("second_url"):
            sources.append((second_id, feed["second_url"]))
        elif "MediaSeed-RSS-" + second_id in items:
            await self.qbit("/api/v2/rss/removeItem", "POST", {"path": "MediaSeed-RSS-" + second_id})
        reports = []
        for source_id, url in sources:
            try:
                await self.process_source(feed, items, source_id, url)
            except Exception:
                if len(sources) == 1:
                    raise
                self.reports[feed["id"]] = "Afventer VPN eller gyldige feedposter"
            reports.append(self.reports.get(feed["id"], ""))
        self.reports[feed["id"]] = " · ".join(dict.fromkeys(reports))

    @staticmethod
    def second_id(feed):
        return feed.get("second_id") or hashlib.sha256(("rss-2:" + feed["id"]).encode()).hexdigest()[:24]

    async def process_source(self, feed, items, source_id, url):
        if urlsplit(url).netloc != "nordicbytes.org":
            self.reports[feed["id"]] = "Kun NordicBytes-feeds er aktiveret endnu"
            return
        destination = self.destination(feed)
        item_path = "MediaSeed-RSS-" + source_id
        item = items.get(item_path)
        if not isinstance(item, dict):
            configured = {"MediaSeed-RSS-" + row["id"] for row in self.rows("feeds")}
            configured.update("MediaSeed-RSS-" + self.second_id(row) for row in self.rows("feeds") if row.get("second_url"))
            stale = [path for path, row in items.items()
                     if isinstance(row, dict) and row.get("url") == url
                     and re.fullmatch(r"MediaSeed-RSS-[a-f0-9]{24}", path)
                     and path not in configured]
            if stale:
                for path in stale:
                    await self.qbit("/api/v2/rss/removeItem", "POST", {"path": path})
                self.reports[feed["id"]] = "Gammel feedregistrering ryddet; synkroniserer"
                return
            categories = (await self.qbit("/api/v2/torrents/categories")).json()
            if not isinstance(categories, dict):
                raise ValueError("Invalid client categories")
            if item_path not in categories:
                await self.qbit("/api/v2/torrents/createCategory", "POST", {"category": item_path, "savePath": destination})
            await self.qbit("/api/v2/rss/addFeed", "POST", {"url": url, "path": item_path})
            self.reports[feed["id"]] = "Feed oprettet i VPN-klienten; afventer poster"
            return
        if item.get("url") != url:
            await self.qbit("/api/v2/rss/removeItem", "POST", {"path": item_path})
            self.reports[feed["id"]] = "Feedadresse ændret; synkroniserer"
            return
        articles = item.get("articles", [])
        if item.get("hasError") or not isinstance(articles, list):
            self.activity.record('rss', feed['id'], feed['name'], 'feed_error', feed=feed['id'])
            self.reports[feed["id"]] = "Feed kunne ikke hentes"
            return
        # A large entry must not monopolize all six metadata checks every cycle.
        # Rotate waiting entries behind new ones independently of feed order.
        waiting = self.budget.priorities(feed["id"])
        def article_token(article):
            return hashlib.sha256((source_id+"\n"+str(article.get("id",""))+"\n"+str(article.get("torrentURL") or article.get("link"))).encode()).hexdigest()
        candidates = [row for row in articles[:500] if isinstance(row, dict)]
        if waiting:
            candidates.sort(key=lambda row: waiting.get(article_token(row), 0))
        delayed = False
        for article in candidates:
            if not isinstance(article, dict) or article.get("isRead"):
                continue
            observation = hashlib.sha256((str(article.get('id', '')) + str(article.get('title', ''))).encode()).hexdigest()
            if not date_matches(article, feed.get('start_at')):
                self.observe(feed, observation, article, 'before_start_date')
                continue
            if not title_matches(str(article.get('title', '')), feed):
                self.observe(feed, observation, article, 'title_filtered')
                continue
            link = article.get("torrentURL") or article.get("link")
            if not isinstance(link, str) or len(link) > 4096:
                continue
            address = urlsplit(link)
            if address.scheme != "https" or address.netloc != "nordicbytes.org" or not re.match(r"^/torrents?/download/[^/]+", address.path) or address.fragment:
                continue
            token = article_token(article)
            with self.database() as connection:
                if connection.execute("SELECT 1 FROM rss_history WHERE token=?", (token,)).fetchone():
                    self.observe(feed, observation, article, 'already_processed')
                    continue
            if self.metadata_budget <= 0:
                self.reports[feed['id']] = 'Waiting for the next bounded metadata check'
                return
            self.metadata_budget -= 1
            response = await self.qbit("/api/v2/rss/torrent", payload={"url": link})
            content = response.content
            file_token = hashlib.sha256(content).hexdigest()
            with self.database() as connection:
                previous = connection.execute("SELECT status,torrent_hash FROM rss_history WHERE token=?", (file_token,)).fetchone()
                if previous:
                    connection.execute("DELETE FROM rss_waiting WHERE token=?", (token,))
                    # Remember this article too, so another feed's duplicate cannot
                    # consume the metadata budget on every future cycle.
                    connection.execute("INSERT OR IGNORE INTO rss_history VALUES (?,?,?,?,?)", (token, feed["id"], "duplicate", time.time(), previous[1]))
            if previous:
                self.observe(feed, observation, article, 'already_processed')
                continue
            metadata = None
            if feed.get('max_bytes') or feed.get('badges') or self.budget.config()[0] is not None:
                try:
                    metadata = source_hashes(content=content, include_metadata=True)
                except HTTPException:
                    if feed.get('max_bytes') or feed.get('badges'):
                        self.observe(feed, observation, article, 'metadata_unknown')
                        continue
                if feed.get('max_bytes') and (metadata['size'] is None or metadata['size'] > feed['max_bytes']):
                    self.observe(feed, observation, article, 'size_unknown' if metadata['size'] is None else 'too_large')
                    continue
                if feed.get('badges'):
                    try:
                        evidence = await self.benefits_lookup(metadata['hashes'][0], str(article.get('title', ''))) if self.benefits_lookup else {}
                        flags = {'freeleech': evidence.get('freeleech') == 100, 'double_upload': evidence.get('doubleUpload') is True,
                                 'featured': evidence.get('featured') is True, 'internal': evidence.get('internal') is True, 'refundable': evidence.get('refundable') is True}
                        valid = evidence.get('status') == 'matched' and evidence.get('infoHash') in metadata['hashes'] and 0 <= time.time() - evidence.get('checkedAt', 0) < 300
                        if not valid or not all(flags.get(flag) for flag in feed['badges']):
                            self.observe(feed, observation, article, 'badges_unverified')
                            continue
                    except Exception:
                        self.observe(feed, observation, article, 'badges_unverified')
                        continue
            destination = self.destination(feed)
            if next((row for row in self.rows("feeds") if row["id"] == feed["id"]), None) != feed:
                self.reports[feed["id"]] = "Feed changed; waiting for the next refresh"
                return
            policy = CleanupPolicy(**(feed.get('cleanup') or {}))
            if policy.mode != 'never':
                if not self.cleanup:
                    raise HTTPException(409, "Automatic cleanup unavailable; import blocked")
                # Local admission failures must not create an uncertain import.
                # Old intents remain blocked; only new articles reach this gate.
                self.cleanup.require_capacity()
            decision = await self.budget.claim(
                token=token, file_token=file_token, feed=feed["id"], revision=self.revision(feed),
                title=article.get("title",""), destination=destination, metadata=metadata,
                unchanged=lambda: feed in self.rows("feeds"),
            )
            if decision == "changed":
                self.reports[feed["id"]] = "Feed changed; waiting for the next refresh"
                return
            if decision == "duplicate":
                self.observe(feed, observation, article, "already_processed")
                continue
            if decision != "reserved":
                delayed = True
                self.observe(feed, observation, article, "budget_" + decision)
                continue
            async def import_stopped(qbit, ratio, **args):
                payload = {"stopped": "true", "paused": "true", "savepath": destination, "autoTMM": "false", "ratioLimit": str(ratio), "seedingTimeLimit": "2940", "category": item_path}
                if args.get('tag'):
                    payload['tags'] = args['tag']
                response = await qbit("/api/v2/torrents/add", "POST", payload, files={"torrents": ("rss.torrent", content, "application/x-bittorrent")})
                return response.json()
            if policy.mode != 'never':
                if not self.cleanup:
                    raise HTTPException(409, "Automatic cleanup unavailable; import blocked")
                outcome = await self.cleanup.add(import_stopped, policy, feed.get('ratio', 1), content=content, start=False)
            else:
                outcome = await import_stopped(self.qbit, feed.get('ratio', 1))
            if not isinstance(outcome, dict):
                outcome = {}
            identifiers = outcome.get("added_torrent_ids", [])
            if (not identifiers and outcome.get("success_count") == 0
                    and outcome.get("pending_count") == 0 and outcome.get("failure_count") == 1):
                self.budget.rejected(token)
            if outcome.get("success_count") != 1 or outcome.get("failure_count") != 0 or not isinstance(identifiers, list) or len(identifiers) != 1 or not re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", str(identifiers[0])):
                self.observe(feed, observation, article, 'import_unconfirmed')
                self.reports[feed["id"]] = "Tilføjelse ikke bekræftet; automatisk genforsøg blokeret"
                return
            identifier = identifiers[0].lower()
            self.observe(feed, observation, article, 'added')
            with self.database() as connection:
                self.budget.confirm(connection, token, identifier)
                feed_uploads.record(connection, feed["id"], identifier, article.get("title", ""), time.time())
                connection.execute("UPDATE rss_history SET status='added',torrent_hash=? WHERE token IN (?,?)", (identifier, token, file_token))
                connection.execute("INSERT OR REPLACE INTO rss_pending_starts VALUES (?,?,?)", (identifier, feed["id"], self.revision(feed)))
            await self.start_pending()
            # Continue through the received batch, still bounded by metadata_budget.
            # Existing client queue limits decide how many actually download.
        self.reports[feed["id"]] = "Waiting for verified RSS space" if delayed else "Afventer nye poster efter startdato"
