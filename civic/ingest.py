"""Source connectors. Only public, keyless, terms-respecting endpoints; everything else is a CSV/JSONL import.

X/Twitter, Instagram, Facebook and YouTube comments are NOT collected: they require paid or app-reviewed API access
that RMC must procure. The connector interface is the same, so an approved connector drops in without schema change.
"""
from __future__ import annotations
import asyncio, csv, datetime as dt, hashlib, html, io, json, logging, re
from typing import Any
import httpx, feedparser
from . import config, db
from .nlp import normalize

log = logging.getLogger("civic.ingest")
TAG_RE = re.compile(r"<[^>]+>")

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

DEFAULT_SOURCES = [
    {"id": "reddit-public", "name": "Reddit public JSON (r/rajkot, r/gujarat, search)", "kind": "social",
     "config": {"endpoints": ["https://www.reddit.com/r/rajkot/new.json?limit=100",
                               "https://www.reddit.com/search.json?q=Rajkot%20RMC%20OR%20%22Rajkot%20Municipal%22%20OR%20%22Rajkot%20road%22%20OR%20%22Rajkot%20water%22&sort=new&limit=100&t=month",
                               "https://www.reddit.com/r/gujarat/search.json?q=Rajkot&restrict_sr=1&sort=new&limit=100&t=month"]},
     "note": "Public listing endpoints with a descriptive User-Agent; no account, no private data."},
    {"id": "google-news-rss", "name": "Google News RSS (EN / GU / HI queries)", "kind": "news",
     "config": {"queries": [("Rajkot Municipal Corporation", "en"), ("Rajkot RMC road OR water OR garbage OR drainage", "en"),
                            ("રાજકોટ મહાનગરપાલિકા", "gu"), ("રાજકોટ રસ્તા OR પાણી OR કચરો OR ગટર", "gu"), ("राजकोट नगर निगम", "hi")]},
     "note": "Headlines and snippets only (what the feed publishes); each item links to its publisher."},
    {"id": "bluesky-public", "name": "Bluesky public search (AppView)", "kind": "social",
     "config": {"queries": ["Rajkot", "રાજકોટ", "राजकोट"]}, "note": "public.api.bsky.app searchPosts; no login."},
    {"id": "mastodon-public", "name": "Mastodon public hashtag timelines", "kind": "social",
     "config": {"instances": ["https://mastodon.social"], "tags": ["rajkot", "gujarat"]}, "note": "Public timelines only."},
    {"id": "csv-import", "name": "Approved dataset import (CSV / JSONL upload)", "kind": "forum",
     "config": {}, "note": "For RMC complaint exports or any dataset shared under an approved arrangement."},
    {"id": "synthetic-demo", "name": "Synthetic demonstration set (labelled)", "kind": "social",
     "config": {"path": "data/demo_posts.jsonl"}, "note": "240 model-authored posts with gold labels. NOT citizen data; every record is flagged synthetic."},
]

async def ensure_sources() -> None:
    for s in DEFAULT_SOURCES:
        await db.execute("INSERT INTO sources(id,name,kind,config,note) VALUES ($1,$2,$3,$4,$5) ON CONFLICT (id) DO UPDATE SET name=EXCLUDED.name, note=EXCLUDED.note",
                         s["id"], s["name"], s["kind"], s["config"], s["note"])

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

async def fetch_reddit(cfg: dict) -> list[dict]:
    out = []
    async with httpx.AsyncClient(timeout=30, headers=HDR, follow_redirects=True) as c:
        for url in cfg.get("endpoints", []):
            try:
                r = await c.get(url); r.raise_for_status()
                for ch in r.json().get("data", {}).get("children", []):
                    d = ch.get("data", {})
                    text = (d.get("title") or "") + ("\n" + d["selftext"] if d.get("selftext") else "")
                    out.append({"source_record_id": d.get("name"), "url": "https://www.reddit.com" + d.get("permalink", ""),
                                "published_at": d.get("created_utc"), "text": text, "lang_hint": None})
            except Exception as e:  # noqa: BLE001
                log.warning("reddit %s: %s", url, e)
            await asyncio.sleep(1.5)
    return out

async def fetch_google_news(cfg: dict) -> list[dict]:
    out = []
    async with httpx.AsyncClient(timeout=30, headers={"User-Agent": config.USER_AGENT}, follow_redirects=True) as c:
        for q, hl in cfg.get("queries", []):
            ceid = {"en": "IN:en", "gu": "IN:gu", "hi": "IN:hi"}[hl]
            url = f"https://news.google.com/rss/search?q={httpx.QueryParams({'q': q})['q']}&hl={hl}&gl=IN&ceid={ceid}"
            try:
                r = await c.get(url); r.raise_for_status(); feed = feedparser.parse(r.text)
                for e in feed.entries:
                    summ = html.unescape(TAG_RE.sub(" ", e.get("summary", "")))
                    text = (e.get("title") or "") + ("\n" + summ if summ and summ.strip() != (e.get("title") or "").strip() else "")
                    out.append({"source_record_id": e.get("id") or e.get("link"), "url": e.get("link"),
                                "published_at": e.get("published_parsed"), "text": text, "lang_hint": hl})
            except Exception as e:  # noqa: BLE001
                log.warning("gnews %s: %s", q, e)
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
                        text = html.unescape(TAG_RE.sub(" ", s.get("content", "")))
                        out.append({"source_record_id": s.get("uri") or s.get("id"), "url": s.get("url"), "published_at": s.get("created_at"),
                                    "text": text, "lang_hint": s.get("language")})
                except Exception as e:  # noqa: BLE001
                    log.warning("mastodon %s/%s: %s", inst, tag, e)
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

CONNECTORS = {"reddit-public": fetch_reddit, "google-news-rss": fetch_google_news, "bluesky-public": fetch_bluesky,
              "mastodon-public": fetch_mastodon, "synthetic-demo": load_synthetic}

async def run_source(source_id: str) -> dict:
    s = await db.fetchrow("SELECT * FROM sources WHERE id=$1", source_id)
    if not s: return {"error": "unknown source"}
    fn = CONNECTORS.get(source_id)
    if fn is None: return {"skipped": "import-only source"}
    run_id = await db.fetchval("INSERT INTO source_runs(source_id) VALUES ($1) RETURNING id", source_id)
    try:
        items = await fn(s["config"] or {})
        ins, dup = await insert_items(source_id, items, synthetic=(source_id == "synthetic-demo"))
        if source_id == "synthetic-demo":   # keep the gold labels beside the records, for the evaluation
            for it in items:
                await db.execute("UPDATE records SET lang_hint=$1 WHERE source_id='synthetic-demo' AND source_record_id=$2", json.dumps(it["gold"]), it["source_record_id"])
        status = "ok"; err = None
    except Exception as e:  # noqa: BLE001
        items, ins, dup, status, err = [], 0, 0, "error", str(e)[:300]
        log.exception("source %s failed", source_id)
    await db.execute("UPDATE source_runs SET finished_at=now(), status=$2, fetched=$3, inserted=$4, duplicates=$5, error=$6 WHERE id=$1", run_id, status, len(items), ins, dup, err)
    await db.execute("UPDATE sources SET last_run=now(), last_status=$2, last_count=$3, last_error=$4 WHERE id=$1", source_id, status, ins, err)
    return {"source": source_id, "fetched": len(items), "inserted": ins, "duplicates": dup, "status": status, "error": err}

async def run_all(include_synthetic: bool = False) -> list[dict]:
    rows = await db.fetch("SELECT id FROM sources WHERE enabled")
    results = []
    for r in rows:
        if r["id"] == "synthetic-demo" and not include_synthetic: continue
        if r["id"] in CONNECTORS: results.append(await run_source(r["id"]))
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
    return len(rows)
