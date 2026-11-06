"""Source connectors. Only public, keyless, terms-respecting endpoints; everything else is a CSV/JSONL import.

Connector types (chosen by ``config.type`` of a source row, so new feeds are configuration, not code):
  rss        any RSS/Atom feed list (Reddit public feeds, newsroom feeds, YouTube channel feeds)
  gnews      Google News RSS search, one query per language
  bing-news  Bing News RSS search, one query per language
  bluesky    Bluesky public AppView search
  mastodon   Mastodon public hashtag timelines
  telegram   Telegram public channel previews (t.me/s/<channel>)
  synthetic  the labelled demonstration set
  import     CSV / JSONL upload only (no fetch)
X/Twitter, Instagram, Facebook and YouTube *comments* need paid or app-reviewed API access that RMC must procure;
a credentialed connector drops in with the same item shape.
"""
from __future__ import annotations
import asyncio, csv, datetime as dt, hashlib, html, io, json, logging, re
from typing import Any
import httpx, feedparser
from . import config, db
from .nlp import normalize

log = logging.getLogger("civic.ingest")
TAG_RE = re.compile(r"<[^>]+>")
REDDIT_TRAILER_RE = re.compile(r"submitted by\s+/u/\S+|\[link\]|\[comments\]", re.I)
WS_RE = re.compile(r"\s+")
RAJKOT_RE = r"rajkot|રાજકોટ|राजकोट|\bRMC\b|મનપા|મહાનગરપાલિકા|नगर निगम"

def _hash(t: str) -> str: return hashlib.sha256(normalize(t).lower().encode()).hexdigest()[:32]
def _ts(x: Any) -> dt.datetime | None:
    if x is None: return None
    if isinstance(x, (int, float)): return dt.datetime.fromtimestamp(x, dt.timezone.utc)
    if hasattr(x, "tm_year"):
        import calendar; return dt.datetime.fromtimestamp(calendar.timegm(x), dt.timezone.utc)
    try:
        d = dt.datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None
def _clean(s: str) -> str:
    return WS_RE.sub(" ", html.unescape(TAG_RE.sub(" ", s or ""))).strip()

DEFAULT_SOURCES = [
    {"id": "reddit-public", "name": "Reddit public feeds (r/rajkot, r/gujarat, site search)", "kind": "social",
     "config": {"type": "rss", "pause_s": 6, "feeds": [
         {"url": "https://www.reddit.com/r/rajkot/new.rss", "name": "r/rajkot"},
         {"url": "https://www.reddit.com/search.rss?q=Rajkot%20RMC%20OR%20%22Rajkot%20Municipal%22%20OR%20%22Rajkot%20road%22%20OR%20%22Rajkot%20water%22%20OR%20%22Rajkot%20garbage%22&sort=new&t=month", "name": "site search"},
         {"url": "https://www.reddit.com/r/gujarat/search.rss?q=Rajkot&restrict_sr=1&sort=new&t=month", "name": "r/gujarat search"}]},
     "note": "Reddit's public Atom feeds, fetched with a descriptive User-Agent and a pause between calls; no account, no private data; usernames are stripped."},
    {"id": "google-news-rss", "name": "Google News RSS (EN / GU / HI queries)", "kind": "news",
     "config": {"type": "gnews", "queries": [("Rajkot Municipal Corporation", "en"), ("Rajkot RMC road OR water OR garbage OR drainage", "en"),
                                             ("રાજકોટ મહાનગરપાલિકા", "gu"), ("રાજકોટ રસ્તા OR પાણી OR કચરો OR ગટર", "gu"), ("राजकोट नगर निगम", "hi")]},
     "note": "Headlines and snippets only (what the feed publishes); each item links to its publisher."},
    {"id": "bing-news-rss", "name": "Bing News RSS (EN / GU / HI queries)", "kind": "news",
     "config": {"type": "bing-news", "queries": [("Rajkot Municipal Corporation", "en"), ("Rajkot RMC", "en"), ("Rajkot civic", "en"),
                                                 ("રાજકોટ મહાનગરપાલિકા", "gu"), ("રાજકોટ મનપા", "gu"), ("राजकोट नगर निगम", "hi")]},
     "note": "A second news aggregator so that a single feed outage does not blind the news lane; cross-source duplicates are clustered once."},
    {"id": "local-news-rss", "name": "Rajkot newsroom feeds (TOI Rajkot, Indian Express Rajkot, DeshGujarat, TV9 Gujarati)", "kind": "news",
     "config": {"type": "rss", "feeds": [
         {"url": "https://timesofindia.indiatimes.com/rssfeeds/-2128838597.cms", "lang": "en", "name": "Times of India - Rajkot"},
         {"url": "https://indianexpress.com/section/cities/rajkot/feed/", "lang": "en", "name": "Indian Express - Rajkot"},
         {"url": "https://deshgujarat.com/feed/", "lang": "en", "name": "DeshGujarat", "must_match": RAJKOT_RE},
         {"url": "https://tv9gujarati.com/feed", "lang": "gu", "name": "TV9 Gujarati", "must_match": RAJKOT_RE}]},
     "note": "Publisher RSS feeds; state-wide feeds are filtered to Rajkot items before storage."},
    {"id": "youtube-rss", "name": "YouTube channel feeds (RMC official, Sandesh, GSTV, Zee 24 Kalak)", "kind": "video",
     "config": {"type": "rss", "feeds": [
         {"url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCa_uIV5RyCRFSafRupuGjOA", "name": "Rajkot Municipal Corporation (official)"},
         {"url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCdSo1hkqcvVeQlfJkmYAUIQ", "lang": "gu", "name": "Sandesh News", "must_match": RAJKOT_RE},
         {"url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCNOFetVSNSHpJJXg_B3YIjw", "lang": "gu", "name": "GSTV", "must_match": RAJKOT_RE},
         {"url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCu3YfoNMn5NXk7MJFAHzygQ", "lang": "gu", "name": "Zee 24 Kalak", "must_match": RAJKOT_RE}]},
     "note": "Video titles and descriptions from the channels' official Atom feeds (keyless). Comment collection needs YouTube Data API credentials."},
    {"id": "telegram-public", "name": "Telegram public channel previews", "kind": "social",
     "config": {"type": "telegram", "channels": ["divyabhaskar"], "must_match": RAJKOT_RE},
     "note": "t.me/s/<channel> public web previews only (no account, no groups); channel list is configuration."},
    {"id": "bluesky-public", "name": "Bluesky public search (AppView)", "kind": "social",
     "config": {"type": "bluesky", "queries": ["Rajkot", "રાજકોટ", "राजकोट"]}, "note": "public.api.bsky.app searchPosts; no login."},
    {"id": "mastodon-public", "name": "Mastodon public hashtag timelines", "kind": "social",
     "config": {"type": "mastodon", "instances": ["https://mastodon.social"], "tags": ["rajkot", "gujarat"]}, "note": "Public timelines only."},
    {"id": "csv-import", "name": "Approved dataset import (CSV / JSONL upload)", "kind": "forum",
     "config": {"type": "import"}, "note": "For RMC complaint exports or any dataset shared under an approved arrangement."},
    {"id": "synthetic-demo", "name": "Synthetic demonstration set (labelled)", "kind": "social",
     "config": {"type": "synthetic", "path": "data/demo_posts.jsonl"}, "note": "240 model-authored posts with gold labels. NOT citizen data; every record is flagged synthetic."},
]

async def ensure_sources() -> None:
    """Defaults are system-managed: name, note and config follow the code; `enabled` is the operator's."""
    for s in DEFAULT_SOURCES:
        await db.execute("""INSERT INTO sources(id,name,kind,config,note) VALUES ($1,$2,$3,$4,$5)
                            ON CONFLICT (id) DO UPDATE SET name=EXCLUDED.name, kind=EXCLUDED.kind, note=EXCLUDED.note, config=EXCLUDED.config""",
                         s["id"], s["name"], s["kind"], s["config"], s["note"])

async def add_source(sid: str, name: str, kind: str, cfg: dict, note: str = "") -> None:
    await db.execute("""INSERT INTO sources(id,name,kind,config,note) VALUES ($1,$2,$3,$4,$5)
                        ON CONFLICT (id) DO UPDATE SET name=EXCLUDED.name, kind=EXCLUDED.kind, config=EXCLUDED.config, note=EXCLUDED.note""", sid, name, kind, cfg, note)

async def insert_items(source_id: str, items: list[dict], *, synthetic: bool = False) -> tuple[int, int]:
    """Insert with stable-id and content-hash deduplication. Returns (inserted, duplicates)."""
    ins = dup = 0
    retention_days = int(await db.setting("retention_days", config.RETENTION_DAYS_DEFAULT))
    for it in items:
        text = normalize(it.get("text") or "")
        if len(text) < 12: continue
        h = _hash(text)
        existing = await db.fetchval("SELECT id FROM records WHERE content_hash=$1 AND source_id=$2 LIMIT 1", h, source_id)
        if existing: dup += 1; continue
        pub = _ts(it.get("published_at"))
        r = await db.execute("""INSERT INTO records(source_id, source_record_id, source_url, published_at, content_text, content_hash, lang_hint, synthetic, retention_expiry)
                                VALUES ($1,$2,$3,$4,$5,$6,$7,$8, now() + ($9 || ' days')::interval) ON CONFLICT (source_id, source_record_id) DO NOTHING""",
                             source_id, str(it.get("source_record_id") or h), it.get("url"), pub, text, h, it.get("lang_hint"), synthetic, str(retention_days))
        if r.endswith("1"): ins += 1
        else: dup += 1
    return ins, dup

# --- connectors ----------------------------------------------------------------------------------------------
HDR = {"User-Agent": config.USER_AGENT, "Accept": "application/json"}
FEED_HDR = {"User-Agent": config.USER_AGENT, "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.5"}

def parse_feed(content: bytes | str, *, lang: str | None = None, must_match: str | None = None, feed_name: str | None = None) -> list[dict]:
    """RSS/Atom bytes -> items. Pure, so it is unit-testable offline."""
    feed = feedparser.parse(content); must = re.compile(must_match, re.I) if must_match else None; out = []
    for e in feed.entries:
        title = _clean(e.get("title") or "")
        body = e.get("summary") or (e.get("content") or [{}])[0].get("value") or e.get("media_description") or ""
        body = REDDIT_TRAILER_RE.sub(" ", _clean(body))
        body = WS_RE.sub(" ", body).strip()
        text = title + ("\n" + body if body and body != title else "")
        if must and not must.search(text): continue
        out.append({"source_record_id": e.get("id") or e.get("link"), "url": e.get("link"), "published_at": e.get("published_parsed") or e.get("updated_parsed"),
                    "text": text[:4000], "lang_hint": lang, "feed": feed_name})
    return out

async def fetch_rss(cfg: dict) -> list[dict]:
    out = []; pause = float(cfg.get("pause_s", 0.5))
    async with httpx.AsyncClient(timeout=30, headers=FEED_HDR, follow_redirects=True) as c:
        for f in cfg.get("feeds", []):
            try:
                r = await c.get(f["url"])
                if r.status_code == 429:   # public rate limit (Reddit): honour Retry-After once, then give up until the next run
                    await asyncio.sleep(min(60, float(r.headers.get("Retry-After") or 20))); r = await c.get(f["url"])
                r.raise_for_status()
                out += parse_feed(r.content, lang=f.get("lang"), must_match=f.get("must_match") or cfg.get("must_match"), feed_name=f.get("name"))
            except Exception as e:  # noqa: BLE001
                log.warning("rss %s: %s", f.get("url"), e)
            await asyncio.sleep(pause)
    return out

async def fetch_google_news(cfg: dict) -> list[dict]:
    out = []
    async with httpx.AsyncClient(timeout=30, headers=FEED_HDR, follow_redirects=True) as c:
        for q, hl in cfg.get("queries", []):
            ceid = {"en": "IN:en", "gu": "IN:gu", "hi": "IN:hi"}[hl]
            url = f"https://news.google.com/rss/search?q={httpx.QueryParams({'q': q})['q']}&hl={hl}&gl=IN&ceid={ceid}"
            try:
                r = await c.get(url); r.raise_for_status(); out += parse_feed(r.content, lang=hl, feed_name=f"gnews:{q}")
            except Exception as e:  # noqa: BLE001
                log.warning("gnews %s: %s", q, e)
    return out

async def fetch_bing_news(cfg: dict) -> list[dict]:
    out = []
    async with httpx.AsyncClient(timeout=30, headers=FEED_HDR, follow_redirects=True) as c:
        for q, hl in cfg.get("queries", []):
            try:
                r = await c.get("https://www.bing.com/news/search", params={"q": q, "format": "rss", "setlang": hl, "cc": "IN"}); r.raise_for_status()
                out += parse_feed(r.content, lang=hl, feed_name=f"bing:{q}")
            except Exception as e:  # noqa: BLE001
                log.warning("bing %s: %s", q, e)
            await asyncio.sleep(1.0)
    return out

async def fetch_bluesky(cfg: dict) -> list[dict]:
    out = []
    async with httpx.AsyncClient(timeout=30, headers=HDR) as c:
        for q in cfg.get("queries", []):
            try:
                r = await c.get("https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts", params={"q": q, "limit": 100, "sort": "latest"})
                r.raise_for_status()
                for p in r.json().get("posts", []):
                    rec = p.get("record", {}); uri = p.get("uri", "")
                    parts = uri.split("/"); handle = (p.get("author") or {}).get("handle", "")
                    url = f"https://bsky.app/profile/{handle}/post/{parts[-1]}" if handle and parts else None
                    out.append({"source_record_id": uri, "url": url, "published_at": rec.get("createdAt"), "text": rec.get("text", ""), "lang_hint": None})
            except Exception as e:  # noqa: BLE001
                log.warning("bluesky %s: %s", q, e)
    return out

async def fetch_mastodon(cfg: dict) -> list[dict]:
    out = []
    async with httpx.AsyncClient(timeout=30, headers=HDR) as c:
        for inst in cfg.get("instances", []):
            for tag in cfg.get("tags", []):
                try:
                    r = await c.get(f"{inst}/api/v1/timelines/tag/{tag}", params={"limit": 40}); r.raise_for_status()
                    for s in r.json():
                        out.append({"source_record_id": s.get("uri") or s.get("id"), "url": s.get("url"), "published_at": s.get("created_at"),
                                    "text": _clean(s.get("content", "")), "lang_hint": s.get("language")})
                except Exception as e:  # noqa: BLE001
                    log.warning("mastodon %s/%s: %s", inst, tag, e)
    return out

TG_POST_RE = re.compile(r'data-post="([^"]+)"(.*?)(?=data-post="|$)', re.S)
TG_TEXT_RE = re.compile(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', re.S)
TG_TIME_RE = re.compile(r'<time[^>]*datetime="([^"]+)"')

def parse_telegram(page: str, channel: str, *, must_match: str | None = None) -> list[dict]:
    must = re.compile(must_match, re.I) if must_match else None; out = []
    for m in TG_POST_RE.finditer(page):
        post, chunk = m.group(1), m.group(2)
        t = TG_TEXT_RE.search(chunk)
        if not t: continue
        text = _clean(t.group(1).replace("<br/>", "\n").replace("<br>", "\n"))
        if must and not must.search(text): continue
        when = TG_TIME_RE.search(chunk)
        out.append({"source_record_id": f"tg:{post}", "url": f"https://t.me/{post}", "published_at": when.group(1) if when else None, "text": text[:4000], "lang_hint": None})
    return out

async def fetch_telegram(cfg: dict) -> list[dict]:
    out = []
    async with httpx.AsyncClient(timeout=30, headers={"User-Agent": config.USER_AGENT}, follow_redirects=True) as c:
        for ch in cfg.get("channels", []):
            try:
                r = await c.get(f"https://t.me/s/{ch}"); r.raise_for_status()
                items = parse_telegram(r.text, ch, must_match=cfg.get("must_match"))
                if not items and "tgme_widget_message" not in r.text: log.warning("telegram %s: no public preview", ch)
                out += items
            except Exception as e:  # noqa: BLE001
                log.warning("telegram %s: %s", ch, e)
            await asyncio.sleep(1.0)
    return out

async def load_synthetic(cfg: dict) -> list[dict]:
    path = config.ROOT / cfg.get("path", "data/demo_posts.jsonl")
    if not path.exists(): return []
    out = []; now = dt.datetime.now(dt.timezone.utc)
    for i, line in enumerate(path.read_text().splitlines()):
        if not line.strip(): continue
        d = json.loads(line)
        out.append({"source_record_id": f"demo-{i:04d}", "url": None, "published_at": now - dt.timedelta(days=int(d.get("days_ago", 0)), hours=(i * 7) % 24),
                    "text": d["text"], "lang_hint": d.get("language"), "gold": d})
    return out

def parse_upload(filename: str, data: bytes) -> list[dict]:
    txt = data.decode("utf-8", "replace"); out = []
    if filename.lower().endswith(".jsonl"):
        for line in txt.splitlines():
            if line.strip():
                d = json.loads(line); out.append({"source_record_id": d.get("id"), "url": d.get("url"), "published_at": d.get("published_at"), "text": d.get("text") or d.get("content") or "", "lang_hint": d.get("language")})
    else:
        for row in csv.DictReader(io.StringIO(txt)):
            out.append({"source_record_id": row.get("id") or row.get("record_id"), "url": row.get("url") or row.get("source_url"),
                        "published_at": row.get("published_at") or row.get("date"), "text": row.get("text") or row.get("content") or row.get("complaint") or "", "lang_hint": row.get("language")})
    return out

CONNECTORS = {"rss": fetch_rss, "gnews": fetch_google_news, "bing-news": fetch_bing_news, "bluesky": fetch_bluesky, "mastodon": fetch_mastodon,
              "telegram": fetch_telegram, "synthetic": load_synthetic}
LEGACY_TYPES = {"reddit-public": "rss", "google-news-rss": "gnews", "bluesky-public": "bluesky", "mastodon-public": "mastodon", "synthetic-demo": "synthetic"}

def connector_for(source_id: str, cfg: dict | None):
    return CONNECTORS.get((cfg or {}).get("type") or LEGACY_TYPES.get(source_id, ""))

async def run_source(source_id: str) -> dict:
    s = await db.fetchrow("SELECT * FROM sources WHERE id=$1", source_id)
    if not s: return {"error": "unknown source"}
    fn = connector_for(source_id, s["config"])
    if fn is None: return {"skipped": "import-only source"}
    run_id = await db.fetchval("INSERT INTO source_runs(source_id) VALUES ($1) RETURNING id", source_id)
    try:
        items = await fn(s["config"] or {})
        ins, dup = await insert_items(source_id, items, synthetic=(source_id == "synthetic-demo"))
        if source_id == "synthetic-demo":   # keep the gold labels beside the records, for the evaluation
            for it in items:
                await db.execute("UPDATE records SET lang_hint=$1 WHERE source_id='synthetic-demo' AND source_record_id=$2", json.dumps(it["gold"]), it["source_record_id"])
        status = "ok" if items or source_id in ("csv-import",) else "empty"; err = None
    except Exception as e:  # noqa: BLE001
        items, ins, dup, status, err = [], 0, 0, "error", str(e)[:300]
        log.exception("source %s failed", source_id)
    await db.execute("UPDATE source_runs SET finished_at=now(), status=$2, fetched=$3, inserted=$4, duplicates=$5, error=$6 WHERE id=$1", run_id, status, len(items), ins, dup, err)
    await db.execute("UPDATE sources SET last_run=now(), last_status=$2, last_count=$3, last_error=$4 WHERE id=$1", source_id, status, ins, err)
    return {"source": source_id, "fetched": len(items), "inserted": ins, "duplicates": dup, "status": status, "error": err}

async def run_all(include_synthetic: bool = False) -> list[dict]:
    rows = await db.fetch("SELECT id, config FROM sources WHERE enabled ORDER BY id")
    results = []
    for r in rows:
        if r["id"] == "synthetic-demo" and not include_synthetic: continue
        if connector_for(r["id"], r["config"]): results.append(await run_source(r["id"]))
    return results

async def load_gazetteer() -> int:
    path = config.DATA_DIR / "gazetteer_rajkot.json"
    if not path.exists(): return 0
    n = 0
    for e in json.loads(path.read_text()):
        await db.execute("""INSERT INTO gazetteer(id,name,name_gu,name_hi,aliases,kind,lat,lon,approx,ward,notes) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
                            ON CONFLICT (id) DO UPDATE SET name=EXCLUDED.name,name_gu=EXCLUDED.name_gu,name_hi=EXCLUDED.name_hi,aliases=EXCLUDED.aliases,kind=EXCLUDED.kind,lat=EXCLUDED.lat,lon=EXCLUDED.lon,notes=EXCLUDED.notes""",
                         e["id"], e["name"], e.get("name_gu"), e.get("name_hi"), e.get("aliases") or [], e["kind"], e.get("lat"), e.get("lon"), bool(e.get("approx", True)), (None if e.get("ward") is None else str(e.get("ward"))), e.get("notes"))
        n += 1
    return n

async def purge_expired() -> int:
    """Retention: soft-delete expired records and drop their text, keeping only the audit stub."""
    rows = await db.fetch("UPDATE records SET deleted_at=now(), content_text='[purged: retention]' WHERE retention_expiry < now() AND deleted_at IS NULL RETURNING id")
    for r in rows: await db.execute("DELETE FROM analyses WHERE record_id=$1", r["id"])
    if rows: await db.set_setting("last_purge", dt.datetime.now(dt.timezone.utc).isoformat())
    return len(rows)
