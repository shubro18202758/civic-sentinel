"""Source connectors. Public, keyless, terms-respecting endpoints by default; credentialed connectors activate when the operator
supplies credentials through the environment; everything else is a CSV/JSONL import.

Connector types (chosen by ``config.type`` of a source row, so new feeds are configuration, not code):
  rss               any RSS/Atom feed list (Reddit public feeds, newsroom feeds, YouTube channel feeds)
  gnews             Google News RSS search, one query per language
  bing-news         Bing News RSS search, one query per language
  bluesky           Bluesky search; public AppView, or an authenticated session when CIVIC_BSKY_HANDLE / CIVIC_BSKY_APP_PASSWORD are set
  mastodon          Mastodon public hashtag timelines
  telegram          Telegram public channel previews (t.me/s/<channel>)
  youtube-comments  YouTube Data API comment threads on a channel's videos (CIVIC_YOUTUBE_API_KEY)
  x-recent          X API v2 recent search (CIVIC_X_BEARER_TOKEN); needs a plan RMC must procure
  folder-import     scheduled pick-up of CSV/JSONL exports dropped in a directory (e.g. an RMC complaint-system export)
  synthetic         the labelled demonstration set
  import            CSV / JSONL upload only (no fetch)

Every fetch goes through FetchContext: conditional GET where the server supports it, retries with back-off on transient failures,
Retry-After on 429, a per-feed cooldown so a refusing endpoint is not hammered, and an outcome per feed that becomes the source's
health status. Instagram and Facebook need Meta's app review and an RMC-owned page; they are outside this list on purpose.
"""

from __future__ import annotations

import asyncio
import calendar
import csv
import datetime as dt
import hashlib
import html
import io
import ipaddress
import json
import logging
import re
import socket
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import asyncpg
import feedparser
import httpx

from . import config, db
from .nlp import normalize, redact

log = logging.getLogger("civic.ingest")
TAG_RE = re.compile(r"<[^>]+>")
REDDIT_TRAILER_RE = re.compile(r"submitted by\s+/u/\S+|\[link\]|\[comments\]", re.I)
WS_RE = re.compile(r"\s+")
TOKEN_RE = re.compile(r"\w+")
# State-wide feeds keep an item only when it names the city or its corporation. Generic words such as "municipal corporation"
# are not enough: they also match every other city in the state.
RAJKOT_RE = r"rajkot|રાજકોટ|राजकोट|\bRMC\b"
TRANSPORT: httpx.AsyncBaseTransport | None = None  # tests inject a mock transport here


def _hash(t: str) -> str:
    return hashlib.sha256(normalize(t).lower().encode()).hexdigest()[:32]


def _ts(x: Any) -> dt.datetime | None:
    if x is None or x == "":
        return None
    if isinstance(x, dt.datetime):
        return x if x.tzinfo else x.replace(tzinfo=dt.timezone.utc)
    if isinstance(x, (int, float)):
        try:
            return dt.datetime.fromtimestamp(x, dt.timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if hasattr(x, "tm_year"):
        return dt.datetime.fromtimestamp(calendar.timegm(x), dt.timezone.utc)
    try:
        d = dt.datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def _clean(s: str) -> str:
    return WS_RE.sub(" ", html.unescape(TAG_RE.sub(" ", s or ""))).strip()


def _text(v: Any) -> str:
    """Plain text from an outside value: PostgreSQL refuses NUL characters, and a feed or upload may contain anything."""
    return v.replace("\x00", "") if isinstance(v, str) else ""


def _safe_url(u: Any) -> str | None:
    """Only web links are kept as evidence references; a javascript: or data: URL from a feed must never reach a browser."""
    u = str(u or "").strip()
    return u if u.lower().startswith(("http://", "https://")) else None


async def is_public_url(url: str) -> bool:
    """SSRF guard for feeds an administrator adds: http(s) only, and the host must not resolve to a private address."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    if config.ALLOW_PRIVATE_FEEDS:
        return True
    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, p.hostname, p.port or 443)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    return True


DEFAULT_SOURCES = [
    {
        "id": "reddit-public",
        "name": "Reddit public feeds (r/rajkot, r/gujarat, site search)",
        "kind": "social",
        "config": {
            "type": "rss",
            "pause_s": 25,
            "feeds": [
                {"url": "https://www.reddit.com/r/rajkot/new.rss", "name": "r/rajkot"},
                {
                    "url": "https://www.reddit.com/search.rss?q=Rajkot%20RMC%20OR%20%22Rajkot%20Municipal%22%20OR%20%22Rajkot%20road%22%20OR%20%22Rajkot%20water%22%20OR%20%22Rajkot%20garbage%22&sort=new&t=month",
                    "name": "site search",
                },
                {"url": "https://www.reddit.com/r/gujarat/search.rss?q=Rajkot&restrict_sr=1&sort=new&t=month", "name": "r/gujarat search"},
            ],
        },
        "note": "Reddit's public Atom feeds, fetched with a descriptive User-Agent and a pause between calls; no account, no private data; usernames are stripped.",
    },
    {
        "id": "google-news-rss",
        "name": "Google News RSS (EN / GU / HI queries)",
        "kind": "news",
        "config": {
            "type": "gnews",
            "queries": [
                ("Rajkot Municipal Corporation", "en"),
                ("Rajkot RMC road OR water OR garbage OR drainage", "en"),
                ("રાજકોટ મહાનગરપાલિકા", "gu"),
                ("રાજકોટ રસ્તા OR પાણી OR કચરો OR ગટર", "gu"),
                ("राजकोट नगर निगम", "hi"),
            ],
        },
        "note": "Headlines and snippets only (what the feed publishes); each item links to its publisher.",
    },
    {
        "id": "bing-news-rss",
        "name": "Bing News RSS (EN / GU / HI queries)",
        "kind": "news",
        "config": {
            "type": "bing-news",
            "queries": [("Rajkot Municipal Corporation", "en"), ("Rajkot RMC", "en"), ("Rajkot civic", "en"), ("રાજકોટ મહાનગરપાલિકા", "gu"), ("રાજકોટ મનપા", "gu"), ("राजकोट नगर निगम", "hi")],
        },
        "note": "A second news aggregator so that a single feed outage does not blind the news lane; cross-source duplicates are clustered once.",
    },
    {
        "id": "local-news-rss",
        "name": "Rajkot newsroom feeds (TOI Rajkot, Indian Express Rajkot, DeshGujarat, TV9 Gujarati)",
        "kind": "news",
        "config": {
            "type": "rss",
            "feeds": [
                {"url": "https://timesofindia.indiatimes.com/rssfeeds/-2128838597.cms", "lang": "en", "name": "Times of India - Rajkot"},
                {"url": "https://indianexpress.com/section/cities/rajkot/feed/", "lang": "en", "name": "Indian Express - Rajkot"},
                {"url": "https://deshgujarat.com/feed/", "lang": "en", "name": "DeshGujarat", "must_match": RAJKOT_RE},
                {"url": "https://tv9gujarati.com/feed", "lang": "gu", "name": "TV9 Gujarati", "must_match": RAJKOT_RE},
            ],
        },
        "note": "Publisher RSS feeds; state-wide feeds are filtered to Rajkot items before storage.",
    },
    {
        "id": "youtube-rss",
        "name": "YouTube channel feeds (RMC official, Sandesh, GSTV, Zee 24 Kalak)",
        "kind": "video",
        "config": {
            "type": "rss",
            "feeds": [
                {"url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCa_uIV5RyCRFSafRupuGjOA", "name": "Rajkot Municipal Corporation (official)"},
                {"url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCdSo1hkqcvVeQlfJkmYAUIQ", "lang": "gu", "name": "Sandesh News", "must_match": RAJKOT_RE},
                {"url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCNOFetVSNSHpJJXg_B3YIjw", "lang": "gu", "name": "GSTV", "must_match": RAJKOT_RE},
                {"url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCu3YfoNMn5NXk7MJFAHzygQ", "lang": "gu", "name": "Zee 24 Kalak", "must_match": RAJKOT_RE},
            ],
        },
        "note": "Video titles and descriptions from the channels' official Atom feeds (keyless).",
    },
    {
        "id": "telegram-public",
        "name": "Telegram public channel previews",
        "kind": "social",
        "config": {"type": "telegram", "channels": ["divyabhaskar"], "must_match": RAJKOT_RE},
        "note": "t.me/s/<channel> public web previews only (no account, no groups); channel list is configuration.",
    },
    {
        "id": "bluesky-public",
        "name": "Bluesky search",
        "kind": "social",
        "config": {"type": "bluesky", "queries": ["Rajkot", "રાજકોટ", "राजकोट"]},
        "note": "Public AppView search; set CIVIC_BSKY_HANDLE and CIVIC_BSKY_APP_PASSWORD to use an authenticated session where the public endpoint refuses.",
    },
    {
        "id": "mastodon-public",
        "name": "Mastodon public hashtag timelines",
        "kind": "social",
        "config": {"type": "mastodon", "instances": ["https://mastodon.social"], "tags": ["rajkot", "gujarat"]},
        "note": "Public timelines only.",
    },
    {
        "id": "youtube-comments",
        "name": "YouTube comments on RMC's official channel",
        "kind": "social",
        "enabled": False,
        "config": {"type": "youtube-comments", "channels": ["UCa_uIV5RyCRFSafRupuGjOA"]},
        "note": "Needs CIVIC_YOUTUBE_API_KEY (YouTube Data API v3). Comment text and time only; author names are never requested for storage.",
    },
    {
        "id": "x-recent",
        "name": "X recent search",
        "kind": "social",
        "enabled": False,
        "config": {"type": "x-recent", "queries": ["Rajkot (RMC OR road OR water OR garbage OR drainage) -is:retweet"]},
        "note": "Needs CIVIC_X_BEARER_TOKEN from an X API plan procured by RMC. Text and time only; handles are redacted.",
    },
    {
        "id": "rmc-export",
        "name": "RMC complaint-system export (scheduled folder pick-up)",
        "kind": "forum",
        "enabled": False,
        "config": {"type": "folder-import", "dir": "var/imports"},
        "note": "CSV/JSONL files dropped in the folder are ingested and moved to a processed/ sub-folder. For exports shared under an approved arrangement.",
    },
    {
        "id": "csv-import",
        "name": "Approved dataset import (CSV / JSONL upload)",
        "kind": "forum",
        "config": {"type": "import"},
        "note": "For RMC complaint exports or any dataset shared under an approved arrangement.",
    },
    {
        "id": "synthetic-demo",
        "name": "Synthetic demonstration set (labelled)",
        "kind": "social",
        "config": {"type": "synthetic", "path": "data/demo_posts.jsonl"},
        "note": "240 model-authored posts with gold labels. NOT citizen data; every record is flagged synthetic and left out of live analytics.",
    },
]
MANAGED_KEYS = ("type", "feeds", "queries", "channels", "instances", "tags", "must_match", "pause_s", "path", "dir")


async def ensure_sources() -> None:
    """Defaults are system-managed: name, note and connector settings follow the code; `enabled` and retention are the operator's."""
    for s in DEFAULT_SOURCES:
        existing = await db.fetchrow("SELECT config FROM sources WHERE id=$1", s["id"])
        if existing:
            cfg = {k: v for k, v in (existing["config"] or {}).items() if k not in MANAGED_KEYS} | s["config"]
            await db.execute("UPDATE sources SET name=$2, kind=$3, config=$4, note=$5 WHERE id=$1", s["id"], s["name"], s["kind"], cfg, s["note"])
        else:
            await db.execute("INSERT INTO sources(id,name,kind,config,note,enabled) VALUES ($1,$2,$3,$4,$5,$6)", s["id"], s["name"], s["kind"], s["config"], s["note"], s.get("enabled", True))


async def add_source(sid: str, name: str, kind: str, cfg: dict, note: str = "") -> None:
    await db.execute(
        "INSERT INTO sources(id,name,kind,config,note) VALUES ($1,$2,$3,$4,$5) ON CONFLICT (id) DO UPDATE SET name=EXCLUDED.name, kind=EXCLUDED.kind, config=EXCLUDED.config, note=EXCLUDED.note",
        sid,
        name,
        kind,
        cfg,
        note,
    )


async def retention_days_for(source_id: str) -> int:
    cfg = await db.fetchval("SELECT config FROM sources WHERE id=$1", source_id)
    return int((cfg or {}).get("retention_days") or await db.setting("retention_days", config.RETENTION_DAYS_DEFAULT))


async def insert_items(source_id: str, items: list[dict], *, synthetic: bool = False) -> tuple[int, int]:
    """Insert with stable-id and content-hash deduplication. Returns (inserted, duplicates)."""
    inserted = dup = 0
    retention = await retention_days_for(source_id)
    # Identical text under a new id is a repost. On a news source that is noise and is dropped. On a social source it is kept, because
    # many accounts posting the same words is the coordination signal: the near-duplicate cluster still counts it once in every metric.
    keep_reposts = await db.fetchval("SELECT kind='social' FROM sources WHERE id=$1", source_id)
    tombstones = {r["hash"] for r in await db.fetch("SELECT hash FROM erasure_tombstones")}
    for it in items:
        original = _text(it.get("text"))
        text = redact(original)
        if len(normalize(text)) < 12:
            continue
        h = _hash(original)
        sid = str(it.get("source_record_id") or h).replace("\x00", "")
        if h in tombstones or _key_hash(source_id, sid) in tombstones:  # erased on request: never ingested again
            dup += 1
            continue
        if not keep_reposts and await db.fetchval("SELECT 1 FROM records WHERE content_hash=$1 AND source_id=$2 LIMIT 1", h, source_id):
            dup += 1
            continue
        meta = {k: (_text(it[k]) if isinstance(it[k], str) else it[k]) for k in ("feed", "location", "ward", "backfill") if it.get(k)}
        try:
            r = await db.execute(
                """INSERT INTO records(source_id, source_record_id, source_url, published_at, content_text, content_hash, lang_hint, synthetic, retention_expiry, metadata)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8, now() + ($9 || ' days')::interval, $10) ON CONFLICT (source_id, source_record_id) DO NOTHING""",
                source_id,
                sid,
                _safe_url(_text(it.get("url"))),
                _ts(it.get("published_at")),
                text,
                h,
                _text(it.get("lang_hint")) or None,
                synthetic,
                str(retention),
                meta,
            )
        except asyncpg.PostgresError as e:  # one bad item must not lose the rest of the batch
            log.warning("source %s: item skipped (%s)", source_id, type(e).__name__)
            dup += 1
            continue
        if r.endswith("1"):
            inserted += 1
        else:
            dup += 1
    return inserted, dup


def _key_hash(source_id: str, source_record_id: str) -> str:
    return hashlib.sha256(f"{source_id}|{source_record_id}".encode()).hexdigest()[:32]


# --- fetching --------------------------------------------------------------------------------------------------------
JSON_HDR = {"User-Agent": config.USER_AGENT, "Accept": "application/json"}
FEED_HDR = {"User-Agent": config.USER_AGENT, "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.5"}
MAX_COOLDOWN_S = 6 * 3600


SECRET_PARAM_RE = re.compile(r"([?&](?:key|token|access_token|api_key|apikey)=)[^&\s'\"]+", re.I)


def scrub_secrets(text: str) -> str:
    """API keys travel in query strings; neither feed state, nor run history, nor an error message may keep them."""
    return SECRET_PARAM_RE.sub(r"\1[redacted]", text)


@dataclass
class FetchContext:
    """One connector run: the HTTP client, feed state and the per-feed outcomes that become the source's health."""

    source_id: str
    feeds: list[dict] = field(default_factory=list)
    guard_private: bool = False
    needs_credentials: str | None = None
    validators: list[tuple] = field(default_factory=list)  # saved only after the items are stored, or a failed insert would lose them to a 304
    on_stored: list = field(default_factory=list)  # work that must wait until the items are safely in the database

    async def _guard(self, request: httpx.Request) -> None:
        """Checks every hop, because a public feed may redirect to a private address."""
        if not await is_public_url(str(request.url)):
            raise httpx.UnsupportedProtocol("refused: not a public http(s) address")

    def client(self, headers: dict | None = None) -> httpx.AsyncClient:
        hooks = {"request": [self._guard]} if self.guard_private else None
        return httpx.AsyncClient(timeout=30, headers=headers or FEED_HDR, follow_redirects=True, transport=TRANSPORT, event_hooks=hooks)

    def record(self, name: str, url: str, outcome: str, items: int = 0, http: int | None = None, error: str | None = None) -> None:
        self.feeds.append({"name": name, "url": scrub_secrets(url), "outcome": outcome, "items": items, "http": http, "error": scrub_secrets(error) if error else error})

    async def get(self, c: httpx.AsyncClient, url: str, *, name: str | None = None, params: dict | None = None, headers: dict | None = None, conditional: bool = True) -> httpx.Response | None:
        """GET with conditional validators, retry, cooldown and an outcome record. Returns the response only when there is new content."""
        name = name or url
        key = scrub_secrets(str(httpx.URL(url, params=params)) if params else url)
        st = await db.fetchrow("SELECT * FROM source_feed_state WHERE source_id=$1 AND url=$2", self.source_id, key)
        now = dt.datetime.now(dt.timezone.utc)
        if st and st["next_allowed_at"] and st["next_allowed_at"] > now:
            self.record(name, key, "cooldown", error=(st["last_error"] or "")[:200])
            return None
        if self.guard_private and not await is_public_url(url):
            self.record(name, key, "failed", error="URL refused: not a public http(s) address")
            await self._state(key, ok=False, status="refused", error="not a public address", cooldown=MAX_COOLDOWN_S)
            return None
        hdr = dict(headers or {})
        if conditional and st:
            if st["etag"]:
                hdr["If-None-Match"] = st["etag"]
            if st["last_modified"]:
                hdr["If-Modified-Since"] = st["last_modified"]
        failures = (st["consecutive_failures"] if st else 0) or 0
        error, status = None, None
        for attempt in range(3):
            try:
                r = await c.get(url, params=params, headers=hdr)
            except httpx.HTTPError as e:  # timeouts, connection and TLS errors are transient
                error, status = scrub_secrets(f"{type(e).__name__}: {e}")[:200], None
                if attempt < 2:
                    await asyncio.sleep(2**attempt)
                    continue
                break
            status = r.status_code
            if status == 304:
                self.record(name, key, "not_modified", http=304)
                await self._state(key, ok=True, status="not_modified")
                return None
            if status == 429:
                retry_after = _retry_after(r)
                if attempt == 0 and retry_after <= 30:
                    await asyncio.sleep(retry_after)
                    continue
                error = "rate limited (HTTP 429)"
                await self._state(key, ok=False, status="rate_limited", error=error, cooldown=max(retry_after, 900))
                self.record(name, key, "failed", http=429, error=error)
                return None
            if status in (401, 403):
                error = f"refused (HTTP {status}); credentials or an allow-listed network may be needed"
                await self._state(key, ok=False, status="refused", error=error, cooldown=MAX_COOLDOWN_S)
                self.record(name, key, "failed", http=status, error=error)
                return None
            if status in (404, 410):
                error = f"not found (HTTP {status}); the feed may have moved"
                await self._state(key, ok=False, status="gone", error=error, cooldown=MAX_COOLDOWN_S)
                self.record(name, key, "failed", http=status, error=error)
                return None
            if status >= 500:
                error = f"server error (HTTP {status})"
                if attempt < 2:
                    await asyncio.sleep(2**attempt)
                    continue
                break
            if status >= 400:
                error = f"HTTP {status}"
                break
            await self._state(key, ok=True, status="ok")
            if r.headers.get("etag") or r.headers.get("last-modified"):
                self.validators.append((key, r.headers.get("etag"), r.headers.get("last-modified")))
            return r
        await self._state(key, ok=False, status="error", error=error, cooldown=min(MAX_COOLDOWN_S, 300 * 2 ** min(failures, 6)))
        self.record(name, key, "failed", http=status, error=error)
        return None

    async def _state(self, key: str, *, ok: bool, status: str, error: str | None = None, cooldown: float = 0) -> None:
        await db.execute(
            """INSERT INTO source_feed_state(source_id, url, last_ok, last_status, last_error, consecutive_failures, next_allowed_at)
               VALUES ($1,$2, CASE WHEN $3 THEN now() END, $4, $5, CASE WHEN $3 THEN 0 ELSE 1 END, CASE WHEN $6::float8 > 0 THEN now() + make_interval(secs => $6) END)
               ON CONFLICT (source_id, url) DO UPDATE SET
                 last_ok=COALESCE(EXCLUDED.last_ok, source_feed_state.last_ok), last_status=EXCLUDED.last_status, last_error=EXCLUDED.last_error,
                 consecutive_failures=CASE WHEN $3 THEN 0 ELSE source_feed_state.consecutive_failures + 1 END, next_allowed_at=EXCLUDED.next_allowed_at""",
            self.source_id,
            key,
            ok,
            status,
            error,
            float(cooldown),
        )

    async def stored(self) -> None:
        """The items are safe: now it is right to remember the validators and finish the work that depended on it."""
        for key, etag, modified in self.validators:
            await db.execute("UPDATE source_feed_state SET etag=COALESCE($3, etag), last_modified=COALESCE($4, last_modified) WHERE source_id=$1 AND url=$2", self.source_id, key, etag, modified)
        for action in self.on_stored:
            try:
                action()
            except OSError as e:  # the records are stored; a file left behind is read again and its rows are recognised as duplicates
                log.warning("source %s: %s", self.source_id, e)


def _retry_after(r: httpx.Response) -> float:
    try:
        return max(1.0, float(r.headers.get("Retry-After") or 60))
    except ValueError:
        return 60.0


def is_feed(content: bytes | str) -> bool:
    """A login page or an error page answering HTTP 200 is a failure, not an empty feed."""
    parsed = feedparser.parse(content)
    return bool(parsed.get("version") or parsed.entries)


def parse_feed(content: bytes | str, *, lang: str | None = None, must_match: str | None = None, feed_name: str | None = None) -> list[dict]:
    """RSS/Atom bytes -> items. Pure, so it is unit-testable offline."""
    feed = feedparser.parse(content)
    must = re.compile(must_match, re.I) if must_match else None
    out = []
    for e in feed.entries:
        title = _clean(e.get("title") or "")
        body = e.get("summary") or (e.get("content") or [{}])[0].get("value") or e.get("media_description") or ""
        body = REDDIT_TRAILER_RE.sub(" ", _clean(body))
        body = WS_RE.sub(" ", body).strip()
        # Google News repeats the headline as its description: a body with no word the title lacks adds nothing.
        if body and set(TOKEN_RE.findall(body.lower())) <= set(TOKEN_RE.findall(title.lower())):
            body = ""
        text = title + ("\n" + body if body else "")
        if must and not must.search(text):
            continue
        out.append(
            {
                "source_record_id": e.get("id") or e.get("link"),
                "url": e.get("link"),
                "published_at": e.get("published_parsed") or e.get("updated_parsed"),
                "text": text[:4000],
                "lang_hint": lang,
                "feed": feed_name,
            }
        )
    return out


async def fetch_rss(cfg: dict, ctx: FetchContext) -> list[dict]:
    out = []
    pause = float(cfg.get("pause_s", 0.5))
    async with ctx.client() as c:
        for i, f in enumerate(cfg.get("feeds", [])):
            if i:
                await asyncio.sleep(pause)
            name = f.get("name") or f["url"]
            r = await ctx.get(c, f["url"], name=name)
            if r is None:
                continue
            if not is_feed(r.content):
                ctx.record(name, f["url"], "failed", http=r.status_code, error="the response is not a feed")
                continue
            items = parse_feed(r.content, lang=f.get("lang"), must_match=f.get("must_match") or cfg.get("must_match"), feed_name=name)
            ctx.record(name, f["url"], "ok", items=len(items), http=r.status_code)
            out += items
    return out


async def fetch_google_news(cfg: dict, ctx: FetchContext) -> list[dict]:
    out = []
    async with ctx.client() as c:
        for q, hl in cfg.get("queries", []):
            ceid = {"en": "IN:en", "gu": "IN:gu", "hi": "IN:hi"}[hl]
            r = await ctx.get(c, "https://news.google.com/rss/search", name=f"gnews:{q}", params={"q": q, "hl": hl, "gl": "IN", "ceid": ceid}, conditional=False)
            if r is None:
                continue
            if not is_feed(r.content):
                ctx.record(f"gnews:{q}", q, "failed", http=r.status_code, error="the response is not a feed")
                continue
            items = parse_feed(r.content, lang=hl, feed_name=f"gnews:{q}")
            ctx.record(f"gnews:{q}", q, "ok", items=len(items), http=r.status_code)
            out += items
    return out


async def fetch_bing_news(cfg: dict, ctx: FetchContext) -> list[dict]:
    out = []
    async with ctx.client() as c:
        for q, hl in cfg.get("queries", []):
            r = await ctx.get(c, "https://www.bing.com/news/search", name=f"bing:{q}", params={"q": q, "format": "rss", "setlang": hl, "cc": "IN"}, conditional=False)
            if r is not None:
                items = parse_feed(r.content, lang=hl, feed_name=f"bing:{q}")
                ctx.record(f"bing:{q}", q, "ok", items=len(items), http=r.status_code)
                out += items
            await asyncio.sleep(1.0)
    return out


async def _bluesky_session(c: httpx.AsyncClient) -> str | None:
    handle, password = config.env("CIVIC_BSKY_HANDLE", ""), config.env("CIVIC_BSKY_APP_PASSWORD", "")
    if not handle or not password:
        return None
    r = await c.post("https://bsky.social/xrpc/com.atproto.server.createSession", json={"identifier": handle, "password": password})
    r.raise_for_status()
    return r.json().get("accessJwt")


async def fetch_bluesky(cfg: dict, ctx: FetchContext) -> list[dict]:
    out = []
    async with ctx.client(JSON_HDR) as c:
        try:
            token = await _bluesky_session(c)
        except (httpx.HTTPError, ValueError) as e:  # expired or wrong credentials are a reported state, not a crash
            ctx.record("session", "bsky.social", "failed", error=f"Bluesky sign-in failed: {e}"[:200])
            return out
        base = "https://bsky.social/xrpc" if token else "https://public.api.bsky.app/xrpc"
        headers = {"Authorization": f"Bearer {token}"} if token else None
        for q in cfg.get("queries", []):
            r = await ctx.get(c, f"{base}/app.bsky.feed.searchPosts", name=f"bluesky:{q}", params={"q": q, "limit": 100, "sort": "latest"}, headers=headers, conditional=False)
            if r is None:
                if not token and ctx.feeds and (ctx.feeds[-1].get("http") in (401, 403) or ctx.feeds[-1]["outcome"] == "cooldown"):
                    ctx.needs_credentials = "The public Bluesky endpoint refuses this network; set CIVIC_BSKY_HANDLE and CIVIC_BSKY_APP_PASSWORD."
                continue
            posts = r.json().get("posts", [])
            for p in posts:
                rec = p.get("record", {})
                uri = p.get("uri", "")
                out.append({"source_record_id": db.anon_id(uri), "url": None, "published_at": rec.get("createdAt"), "text": rec.get("text", ""), "lang_hint": None})
            ctx.record(f"bluesky:{q}", q, "ok", items=len(posts), http=r.status_code)
    return out


async def fetch_mastodon(cfg: dict, ctx: FetchContext) -> list[dict]:
    out = []
    async with ctx.client(JSON_HDR) as c:
        for inst in cfg.get("instances", []):
            for tag in cfg.get("tags", []):
                name = f"{inst}#{tag}"
                r = await ctx.get(c, f"{inst}/api/v1/timelines/tag/{tag}", name=name, params={"limit": 40}, conditional=False)
                if r is None:
                    continue
                statuses = r.json()
                for s in statuses:
                    out.append(
                        {
                            "source_record_id": db.anon_id(s.get("uri") or s.get("id")),
                            "url": s.get("url"),
                            "published_at": s.get("created_at"),
                            "text": _clean(s.get("content", "")),
                            "lang_hint": s.get("language"),
                        }
                    )
                ctx.record(name, name, "ok", items=len(statuses), http=r.status_code)
    return out


TG_POST_RE = re.compile(r'data-post="([^"]+)"(.*?)(?=data-post="|$)', re.S)
TG_TEXT_RE = re.compile(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', re.S)
TG_TIME_RE = re.compile(r'<time[^>]*datetime="([^"]+)"')


def parse_telegram(page: str, channel: str, *, must_match: str | None = None) -> list[dict]:
    must = re.compile(must_match, re.I) if must_match else None
    out = []
    for m in TG_POST_RE.finditer(page):
        post, chunk = m.group(1), m.group(2)
        t = TG_TEXT_RE.search(chunk)
        if not t:
            continue
        text = _clean(t.group(1).replace("<br/>", "\n").replace("<br>", "\n"))
        if must and not must.search(text):
            continue
        when = TG_TIME_RE.search(chunk)
        out.append({"source_record_id": f"tg:{post}", "url": f"https://t.me/{post}", "published_at": when.group(1) if when else None, "text": text[:4000], "lang_hint": None})
    return out


async def fetch_telegram(cfg: dict, ctx: FetchContext) -> list[dict]:
    out = []
    async with ctx.client({"User-Agent": config.USER_AGENT}) as c:
        for ch in cfg.get("channels", []):
            r = await ctx.get(c, f"https://t.me/s/{ch}", name=f"telegram:{ch}", conditional=False)
            if r is not None:
                items = parse_telegram(r.text, ch, must_match=cfg.get("must_match"))
                if "tgme_widget_message" not in r.text:
                    ctx.record(f"telegram:{ch}", ch, "failed", http=r.status_code, error="no public preview for this channel")
                else:
                    ctx.record(f"telegram:{ch}", ch, "ok", items=len(items), http=r.status_code)
                out += items
            await asyncio.sleep(1.0)
    return out


async def fetch_youtube_comments(cfg: dict, ctx: FetchContext) -> list[dict]:
    key = config.env("CIVIC_YOUTUBE_API_KEY", "")
    if not key:
        ctx.needs_credentials = "Set CIVIC_YOUTUBE_API_KEY (YouTube Data API v3) to collect comments."
        return []
    out = []
    async with ctx.client(JSON_HDR) as c:
        for channel in cfg.get("channels", []):
            r = await ctx.get(
                c,
                "https://www.googleapis.com/youtube/v3/commentThreads",
                name=f"youtube:{channel}",
                params={"part": "snippet", "allThreadsRelatedToChannelId": channel, "maxResults": 100, "order": "time", "textFormat": "plainText", "key": key},
                conditional=False,
            )
            if r is None:
                continue
            threads = r.json().get("items", [])
            for th in threads:
                sn = th["snippet"]["topLevelComment"]["snippet"]
                out.append(
                    {
                        "source_record_id": th["id"],
                        "url": f"https://www.youtube.com/watch?v={sn.get('videoId')}&lc={th['id']}",
                        "published_at": sn.get("publishedAt"),
                        "text": sn.get("textOriginal") or sn.get("textDisplay") or "",
                        "lang_hint": None,
                    }
                )
            ctx.record(f"youtube:{channel}", channel, "ok", items=len(threads), http=r.status_code)
    return out


async def fetch_x_recent(cfg: dict, ctx: FetchContext) -> list[dict]:
    token = config.env("CIVIC_X_BEARER_TOKEN", "")
    if not token:
        ctx.needs_credentials = "Set CIVIC_X_BEARER_TOKEN from an X API plan procured by RMC."
        return []
    out = []
    async with ctx.client(JSON_HDR) as c:
        for q in cfg.get("queries", []):
            r = await ctx.get(
                c,
                "https://api.x.com/2/tweets/search/recent",
                name=f"x:{q}",
                params={"query": q, "max_results": 100, "tweet.fields": "created_at,lang"},
                headers={"Authorization": f"Bearer {token}"},
                conditional=False,
            )
            if r is None:
                continue
            tweets = r.json().get("data") or []
            for t in tweets:
                out.append({"source_record_id": t["id"], "url": f"https://x.com/i/web/status/{t['id']}", "published_at": t.get("created_at"), "text": t.get("text", ""), "lang_hint": t.get("lang")})
            ctx.record(f"x:{q}", q, "ok", items=len(tweets), http=r.status_code)
    return out


async def load_synthetic(cfg: dict, ctx: FetchContext) -> list[dict]:
    path = config.ROOT / cfg.get("path", "data/demo_posts.jsonl")
    if not path.exists():
        ctx.record("demo set", str(path), "failed", error="file not found")
        return []
    out = []
    now = dt.datetime.now(dt.timezone.utc)
    for i, line in enumerate(path.read_text().splitlines()):
        if not line.strip():
            continue
        d = json.loads(line)
        out.append(
            {
                "source_record_id": f"demo-{i:04d}",
                "url": None,
                "published_at": now - dt.timedelta(days=int(d.get("days_ago", 0)), hours=(i * 7) % 24),
                "text": d["text"],
                "lang_hint": d.get("language"),
                "gold": d,
            }
        )
    ctx.record("demo set", str(path), "ok", items=len(out))
    return out


def parse_upload(filename: str, data: bytes) -> tuple[list[dict], int]:
    """CSV or JSONL of approved records -> (items, rows skipped). Location and ward columns become source metadata (PRD FR-05)."""
    txt = data.decode("utf-8-sig", "replace").replace("\x00", "")
    out: list[dict] = []
    skipped = 0

    def scalar(v: Any) -> str | None:
        return str(v) if isinstance(v, (str, int, float)) and not isinstance(v, bool) and str(v).strip() else None

    def item(d: dict) -> dict:
        return {
            "source_record_id": scalar(d.get("id")) or scalar(d.get("record_id")),
            "url": scalar(d.get("url")) or scalar(d.get("source_url")),
            "published_at": scalar(d.get("published_at")) or scalar(d.get("date")),
            "text": next((d[k] for k in ("text", "content", "complaint") if isinstance(d.get(k), str) and d[k].strip()), ""),
            "lang_hint": scalar(d.get("language")),
            "location": scalar(d.get("location")) or scalar(d.get("locality")) or scalar(d.get("area")),
            "ward": scalar(d.get("ward")),
        }

    if filename.lower().endswith(".jsonl"):
        for line in txt.splitlines():
            if not line.strip():
                continue
            try:
                out.append(item(json.loads(line)))
            except (json.JSONDecodeError, AttributeError):
                skipped += 1
    else:
        for row in csv.DictReader(io.StringIO(txt)):
            out.append(item(row))
    kept = [x for x in out if x["text"]]
    return kept, skipped + len(out) - len(kept)


async def fetch_folder(cfg: dict, ctx: FetchContext) -> list[dict]:
    folder = Path(cfg.get("dir", "var/imports"))
    folder = folder if folder.is_absolute() else config.ROOT / folder
    folder.mkdir(parents=True, exist_ok=True)
    done = folder / "processed"
    done.mkdir(exist_ok=True)
    out: list[dict] = []
    for f in sorted(folder.iterdir()):
        if f.is_file() and f.suffix.lower() in (".csv", ".jsonl"):
            try:
                items, skipped = parse_upload(f.name, f.read_bytes())
                out += items
                ctx.record(f.name, str(f), "ok", items=len(items), error=f"{skipped} rows skipped" if skipped else None)
                ctx.on_stored.append(lambda f=f: f.rename(done / f.name))  # moved only once its records are safely stored
            except (OSError, csv.Error) as e:
                ctx.record(f.name, str(f), "failed", error=str(e)[:200])
    return out


CONNECTORS = {
    "rss": fetch_rss,
    "gnews": fetch_google_news,
    "bing-news": fetch_bing_news,
    "bluesky": fetch_bluesky,
    "mastodon": fetch_mastodon,
    "telegram": fetch_telegram,
    "youtube-comments": fetch_youtube_comments,
    "x-recent": fetch_x_recent,
    "folder-import": fetch_folder,
    "synthetic": load_synthetic,
}


def connector_for(cfg: dict | None):
    return CONNECTORS.get((cfg or {}).get("type") or "")


def run_status(feeds: list[dict], items: int, needs_credentials: str | None) -> tuple[str, str | None]:
    """A source's health from its feeds' outcomes: ok | partial | error | cooldown | empty | needs_credentials."""
    failed = [f for f in feeds if f["outcome"] == "failed"]
    cooling = [f for f in feeds if f["outcome"] == "cooldown"]
    good = [f for f in feeds if f["outcome"] in ("ok", "not_modified")]
    error = "; ".join(f"{f['name']}: {f['error']}" for f in (failed or cooling)[:3] if f.get("error"))[:300] or None
    if needs_credentials:
        return "needs_credentials", needs_credentials
    if failed and not good:
        return "error", error
    if cooling and not good and not failed:
        return "cooldown", error
    if failed or cooling:
        return "partial", error
    if not items and not any(f["outcome"] == "not_modified" for f in feeds):
        return "empty", None
    return "ok", None


async def run_source(source_id: str) -> dict:
    s = await db.fetchrow("SELECT * FROM sources WHERE id=$1", source_id)
    if not s:
        return {"error": "unknown source"}
    cfg = s["config"] or {}
    fn = connector_for(cfg)
    if fn is None:
        return {"skipped": "import-only source"}
    run_id = await db.fetchval("INSERT INTO source_runs(source_id) VALUES ($1) RETURNING id", source_id)
    managed = any(d["id"] == source_id for d in DEFAULT_SOURCES)
    ctx = FetchContext(source_id=source_id, guard_private=not managed)
    items: list[dict] = []
    try:
        items = await fn(cfg, ctx)
        synthetic = cfg.get("type") == "synthetic"
        ins, dup = await insert_items(source_id, items, synthetic=synthetic)
        if synthetic:  # keep the gold labels beside the records, for the evaluation
            for it in items:
                rid = await db.fetchval("SELECT id FROM records WHERE source_id=$1 AND source_record_id=$2", source_id, it["source_record_id"])
                if rid:
                    await db.execute(
                        "INSERT INTO gold_labels(record_id,set_name,annotator,labels) VALUES ($1,'synthetic','authored',$2) ON CONFLICT (record_id,set_name,annotator) DO UPDATE SET labels=EXCLUDED.labels",
                        rid,
                        it["gold"],
                    )
        await ctx.stored()
        status, err = run_status(ctx.feeds, len(items), ctx.needs_credentials)
    except Exception as e:  # noqa: BLE001 - a connector bug must not stop the other sources
        ins, dup, status, err = 0, 0, "error", scrub_secrets(f"{type(e).__name__}: {e}")[:300]
        log.exception("source %s failed", source_id)
    await db.execute(
        "UPDATE source_runs SET finished_at=now(), status=$2, fetched=$3, inserted=$4, duplicates=$5, error=$6, detail=$7 WHERE id=$1", run_id, status, len(items), ins, dup, err, {"feeds": ctx.feeds}
    )
    await db.execute("UPDATE sources SET last_run=now(), last_status=$2, last_count=$3, last_error=$4 WHERE id=$1", source_id, status, ins, err)
    log.info("source %s: %s fetched=%d inserted=%d duplicates=%d", source_id, status, len(items), ins, dup)
    return {"source": source_id, "fetched": len(items), "inserted": ins, "duplicates": dup, "status": status, "error": err, "feeds": ctx.feeds}


async def run_all(include_synthetic: bool = False) -> list[dict]:
    rows = await db.fetch("SELECT id, config FROM sources WHERE enabled ORDER BY id")
    targets = [r["id"] for r in rows if connector_for(r["config"]) and ((r["config"] or {}).get("type") != "synthetic" or include_synthetic)]
    # Sources are independent: a slow or rate-limited one must not delay the others past the freshness target.
    return list(await asyncio.gather(*(run_source(sid) for sid in targets)))


BACKFILL_QUERIES = [
    ("Rajkot Municipal Corporation", "en"),
    ("Rajkot RMC", "en"),
    ("Rajkot road pothole", "en"),
    ("Rajkot water supply", "en"),
    ("Rajkot garbage", "en"),
    ("Rajkot drainage waterlogging", "en"),
    ("Rajkot traffic", "en"),
    ("Rajkot street light", "en"),
    ("Rajkot dengue", "en"),
    ("Rajkot garden lake", "en"),
    ("રાજકોટ મહાનગરપાલિકા", "gu"),
    ("રાજકોટ મનપા", "gu"),
    ("રાજકોટ રસ્તા ખાડા", "gu"),
    ("રાજકોટ પાણી", "gu"),
    ("રાજકોટ કચરો", "gu"),
    ("રાજકોટ ગટર", "gu"),
    ("રાજકોટ ટ્રાફિક", "gu"),
    ("રાજકોટ રોગચાળો", "gu"),
    ("राजकोट नगर निगम", "hi"),
    ("राजकोट पानी", "hi"),
]


async def backfill_news(months: int = 6, *, step_days: int = 15, pause_s: float = 2.0) -> dict:
    """One-off history for trend baselines: Google News search windows over the last months. Items are ordinary records from the same
    source, marked `backfill` so the freshness metric and the analysis queue treat them last."""
    today = dt.date.today()
    ctx = FetchContext(source_id="google-news-rss")
    total = inserted = queries = 0
    hl_map = {"en": "en-IN", "gu": "gu", "hi": "hi"}
    async with ctx.client() as c:
        for back in range(0, months * 30, step_days):
            end = today - dt.timedelta(days=back)
            start = end - dt.timedelta(days=step_days)
            for q, hl in BACKFILL_QUERIES:
                ceid = {"en": "IN:en", "gu": "IN:gu", "hi": "IN:hi"}[hl]
                queries += 1
                r = await ctx.get(
                    c,
                    "https://news.google.com/rss/search",
                    name=f"backfill:{q}",
                    params={"q": f"{q} after:{start.isoformat()} before:{end.isoformat()}", "hl": hl_map[hl], "gl": "IN", "ceid": ceid},
                    conditional=False,
                )
                if r is not None:
                    items = parse_feed(r.content, lang=hl, must_match=RAJKOT_RE, feed_name=f"gnews:{q}")
                    for it in items:
                        it["backfill"] = True
                    ins, _ = await insert_items("google-news-rss", items)
                    total += len(items)
                    inserted += ins
                await asyncio.sleep(pause_s)
    failed = [f for f in ctx.feeds if f["outcome"] == "failed"]
    return {"queries": queries, "fetched": total, "inserted": inserted, "failed_queries": len(failed), "errors": [f["error"] for f in failed[:3]]}


async def load_gazetteer() -> int:
    path = config.DATA_DIR / "gazetteer_rajkot.json"
    if not path.exists():
        return 0
    n = 0
    for e in json.loads(path.read_text()):
        await db.execute(
            """INSERT INTO gazetteer(id,name,name_gu,name_hi,aliases,kind,lat,lon,approx,ward,notes) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
               ON CONFLICT (id) DO UPDATE SET name=EXCLUDED.name,name_gu=EXCLUDED.name_gu,name_hi=EXCLUDED.name_hi,aliases=EXCLUDED.aliases,kind=EXCLUDED.kind,lat=EXCLUDED.lat,lon=EXCLUDED.lon,approx=EXCLUDED.approx,notes=EXCLUDED.notes""",
            e["id"],
            e["name"],
            e.get("name_gu"),
            e.get("name_hi"),
            e.get("aliases") or [],
            e["kind"],
            e.get("lat"),
            e.get("lon"),
            bool(e.get("approx", True)),
            (None if e.get("ward") is None else str(e.get("ward"))),
            e.get("notes"),
        )
        n += 1
    return n


# --- retention and deletion ---------------------------------------------------------------------------------------------
PURGE_BATCH = 1000


async def purge_expired() -> int:
    """Retention: expired records keep only an empty stub with no identifying id, and a hash stops a still-listed feed item coming back. Text, link and every
    derived row go. Each batch is one transaction, so a failure leaves the rest to the next run instead of a half-finished record."""
    rows = await db.fetch("SELECT id, source_id, source_record_id FROM records WHERE retention_expiry < now() AND deleted_at IS NULL")
    done = 0
    for i in range(0, len(rows), PURGE_BATCH):
        chunk = rows[i : i + PURGE_BATCH]
        ids = [r["id"] for r in chunk]
        async with db.transaction() as c:
            await _strip_references(c, ids)
            for r in chunk:
                key = _key_hash(r["source_id"], r["source_record_id"])
                await c.execute("INSERT INTO erasure_tombstones(hash) VALUES ($1) ON CONFLICT DO NOTHING", key)
                await c.execute(
                    "UPDATE records SET deleted_at=now(), content_text='[removed]', source_url=NULL, metadata='{}', lang_hint=NULL, source_record_id=$2 WHERE id=$1", r["id"], f"purged:{key}"
                )
            for table in ("analyses", "record_locations", "reviews", "record_review_state", "gold_labels", "annotation_tasks", "analysis_failures"):
                await c.execute(f"DELETE FROM {table} WHERE record_id = ANY($1::bigint[])", ids)  # noqa: S608 - fixed table names
        done += len(chunk)
    if done:
        await db.set_setting("last_purge", dt.datetime.now(dt.timezone.utc).isoformat())
        await db.execute("INSERT INTO deletion_requests(kind, reference, reason, requested_by, affected) VALUES ('retention','expired records','retention policy','system',$1)", done)
        await db.audit("system", "retention.purge", None, {"records": done})
    return done


async def _strip_references(c, ids: list[int]) -> None:
    """Removes what was derived from these records: evidence lists, and anything that may repeat their words. Compared in Python, so a large deletion cannot build an oversized query."""
    gone = set(ids)

    def hit(values) -> bool:
        return any(int(v) in gone for v in values or [])

    for row in await c.fetch("SELECT id, kind, evidence_ids FROM alerts WHERE jsonb_array_length(evidence_ids) > 0"):
        if hit(row["evidence_ids"]):
            await c.execute("UPDATE alerts SET evidence_ids=$2 WHERE id=$1", row["id"], [i for i in row["evidence_ids"] if int(i) not in gone])
            if row["kind"] == "emerging_topic":  # its title was written from the topic's posts
                await c.execute("UPDATE alerts SET title='Emerging topic (title withheld after a deletion)' WHERE id=$1", row["id"])
    # A topic's title and samples and a summary's text are written from their evidence, so they go entirely; the next run rebuilds them without the erased record.
    for row in await c.fetch("SELECT id, evidence_ids FROM emerging_topics"):
        if hit(row["evidence_ids"]):
            await c.execute("DELETE FROM emerging_topics WHERE id=$1", row["id"])
    for row in await c.fetch("SELECT id, citations, priorities FROM summaries"):
        if hit(row["citations"]) or any(hit(p.get("evidence_ids")) for p in row["priorities"] or []):
            await c.execute("DELETE FROM summaries WHERE id=$1", row["id"])
    for row in await c.fetch("SELECT id, markdown, data FROM reports"):
        lines = row["markdown"].split("\n")
        kept = [("- [line removed: it cited an erased record]" if any(int(n) in gone for n in re.findall(r"rec:(\d+)", line)) else line) for line in lines]
        if kept != lines:
            data = {k: v for k, v in (row["data"] or {}).items() if k not in ("department_sections", "department_evidence")}
            await c.execute("UPDATE reports SET markdown=$2, data=$3 WHERE id=$1", row["id"], "\n".join(kept), data)


async def erase_records(ids: list[int], *, kind: str, reference: str, reason: str, actor: str) -> int:
    """Data-subject or source-terms deletion. The rows are deleted outright and only hashes remain, so the item cannot be re-ingested. All of it lands together, or none of it."""
    rows = await db.fetch("SELECT id, source_id, source_record_id, content_hash FROM records WHERE id = ANY($1::bigint[])", ids)
    found = [r["id"] for r in rows]
    async with db.transaction() as c:
        if found:
            await _strip_references(c, found)
        for r in rows:
            for h in (r["content_hash"], _key_hash(r["source_id"], r["source_record_id"])):
                await c.execute("INSERT INTO erasure_tombstones(hash) VALUES ($1) ON CONFLICT DO NOTHING", h)
        await c.execute("DELETE FROM records WHERE id = ANY($1::bigint[])", found)
        await c.execute("INSERT INTO deletion_requests(kind, reference, reason, requested_by, affected) VALUES ($1,$2,$3,$4,$5)", kind, reference, reason, actor, len(found))
    await db.audit(actor, "records.erase", reference, {"kind": kind, "records": len(found), "reason": reason})
    return len(found)
