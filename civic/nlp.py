"""Language detection, normalisation, gazetteer matching and the analysis pipeline.

Labels come from the decider (calibrated probabilities over typed questions); free text (gist, key phrases,
location mentions) from the Gemma 4 12B generator under a JSON schema; near-duplicates from pplx-embed vectors.
"""
from __future__ import annotations
import asyncio, json, logging, re, unicodedata, datetime as dt
from typing import Any
from . import config, db
from .models_client import decider, generator, embedder, Unavailable, versions

log = logging.getLogger("civic.nlp")
PROMPT_VERSION = "2026-11-07.3"   # bump when a question, instruction or rule below changes; `reanalyze stale` re-labels older rows

GUJ = re.compile(r"[઀-૿]"); DEV = re.compile(r"[ऀ-ॿ]"); LAT = re.compile(r"[A-Za-z]")
URL_RE = re.compile(r"https?://\S+|www\.\S+"); MENTION_RE = re.compile(r"(?<!\w)@[\w.]{2,}"); REPEAT_RE = re.compile(r"(.)\1{2,}")
WARD_RE = re.compile(r"(?:ward|વોર્ડ|वार्ड)\s*(?:no\.?|નં\.?|नं\.?)?\s*([0-9૦-૯०-९]{1,2})", re.I)
GUJ_DIGITS = str.maketrans("૦૧૨૩૪૫૬૭૮૯०१२३४५६७८९", "01234567890123456789")

def normalize(text: str) -> str:
    t = unicodedata.normalize("NFC", text or "")
    t = URL_RE.sub(" ", t); t = MENTION_RE.sub("@[user]", t)      # data minimisation: handles are not retained
    t = REPEAT_RE.sub(r"\1\1", t)
    return re.sub(r"\s+", " ", t).strip()

_ENG: set[str] | None = None
LAT_TOK = re.compile(r"[A-Za-z]+")
# Romanised Gujarati/Hindi tokens that are also English dictionary words (never count as English evidence)
ENG_COLLISIONS = {"band", "mast", "thai", "hati", "nathi", "kaam", "karo", "bhai", "haal", "bahu", "chal", "chalu", "jaldi", "raat", "mahina",
                  "divas", "paani", "pani", "gali", "galio", "fine", "mane", "mari", "maru", "tame", "tamara", "amar", "amari", "kare", "hoy", "chhe", "aave"}

def english_vocab() -> set[str]:
    global _ENG
    if _ENG is None:
        import gzip
        path = config.DATA_DIR / "english_words.txt.gz"
        _ENG = set(gzip.open(path, "rt", encoding="utf-8").read().split()) - ENG_COLLISIONS if path.exists() else set()
    return _ENG

def english_share(text: str) -> float:
    """Share of all Latin-script tokens that are English dictionary words of 4+ letters (short tokens such as
    'ma', 'na', 'che', 'nu' stay in the denominator). Code-mix evidence for romanised text."""
    toks = [t.lower() for t in LAT_TOK.findall(text)]
    if not toks: return 0.0
    voc = english_vocab()
    return sum(1 for t in toks if len(t) >= 4 and t in voc) / len(toks)

CODEMIX_SHARE = 0.35   # >= this share => code-mixed; a decider 'mixed' with share < 0.25 falls back to gu/hi (measured on the labelled set)

def refine_language(script: str, lang: str, lang_p: float, text: str, dist: dict) -> tuple[str, float, float | None]:
    """Deterministic post-rule for romanised text. Returns (language, probability, english_share or None)."""
    if script != "latin" or lang not in ("gu", "hi", "mixed"): return lang, lang_p, None
    share = english_share(text)
    if share >= CODEMIX_SHARE: return "mixed", max(lang_p, 0.6), share
    if lang == "mixed" and share < CODEMIX_SHARE - 0.10:
        best = max(("gu", "hi"), key=lambda k: float(dist.get(k, 0.0)))
        return best, float(dist.get(best, 0.5)), share
    return lang, lang_p, share

def script_of(text: str) -> tuple[str, dict[str, int]]:
    counts = {"gujarati": len(GUJ.findall(text)), "devanagari": len(DEV.findall(text)), "latin": len(LAT.findall(text))}
    total = sum(counts.values()) or 1
    present = [k for k, v in counts.items() if v / total >= 0.15]
    if len(present) > 1: return "mixed", counts
    return (max(counts, key=counts.get) if total > 1 else "unknown"), counts

# --- gazetteer ---------------------------------------------------------------------------------------------
_GAZ: list[dict] = []; _GAZ_AT = 0.0

async def gazetteer(force: bool = False) -> list[dict]:
    global _GAZ, _GAZ_AT
    import time
    if force or not _GAZ or time.time() - _GAZ_AT > 300:
        rows = await db.fetch("SELECT * FROM gazetteer")
        out = []
        for r in rows:
            e = dict(r); pats = []
            for a in [e["name"], *(e.get("aliases") or [])]:
                if a and len(a) >= 3:
                    pats.append(re.compile(r"(?<![A-Za-z])" + re.escape(a.lower()) + r"(?![A-Za-z])", re.I))
            for a in [e.get("name_gu"), e.get("name_hi")]:
                if a: pats.append(re.compile(re.escape(a)))
            e["_pats"] = pats; out.append(e)
        _GAZ, _GAZ_AT = out, time.time()
    return _GAZ

async def match_gazetteer(text: str) -> list[dict]:
    low = text.lower(); hits: dict[str, dict] = {}
    for e in await gazetteer():
        if e["kind"] == "ward": continue
        for p in e["_pats"]:
            m = p.search(low) if p.flags & re.I else p.search(text)
            if m:
                mention = text[m.start():m.end()]
                prev = hits.get(e["id"])
                if not prev or len(mention) > len(prev["mention"]):
                    hits[e["id"]] = {"mention": mention, "entity_id": e["id"], "name": e["name"], "kind": e["kind"],
                                     "method": "explicit", "confidence": 0.9 if e["kind"] != "city" else 0.6,
                                     "lat": e["lat"], "lon": e["lon"]}
                break
    for m in WARD_RE.finditer(text):
        n = int(m.group(1).translate(GUJ_DIGITS))
        if 1 <= n <= 18:
            wid = f"ward-{n:02d}"
            hits[wid] = {"mention": m.group(0), "entity_id": wid, "name": f"Ward {n}", "kind": "ward", "method": "explicit",
                         "confidence": 0.85, "lat": None, "lon": None}
    return list(hits.values())

# --- decider questions --------------------------------------------------------------------------------------
SCREEN_Q = {
    "relevant": {"type": "noul", "instructions": "Is this post about a civic/municipal service matter (roads, drains, garbage, water, traffic, street lights, sanitation, parks, or another municipal corporation function) in or around Rajkot, or addressed to Rajkot Municipal Corporation (RMC)? Answer yes also for praise, suggestions and questions about such services. Answer no for sport, films, personal matters, national politics or other cities only."},
    "language": {"type": "choice", "options": config.LANGUAGES, "instructions": "Which language is the post written in? Gujarati or Hindi written in Latin letters still count as Gujarati or Hindi; choose 'mixed' only for substantial code-mixing."},
}
LABEL_Q = {
    "primary_category": {"type": "choice", "options": config.CATEGORIES, "instructions": "The single civic-service category this post is mainly about."},
    "secondary_category": {"type": "choice", "options": {**{k: v for k, v in config.CATEGORIES.items() if k != "not_civic"}, "none": "No second service is concerned"}, "instructions": "A second, different civic service also concerned by the post, if any."},
    "intent": {"type": "choice", "options": config.INTENTS, "instructions": "The writer's communicative intent. A third-person news report is 'general'."},
    "sentiment": {"type": "choice", "options": config.SENTIMENTS, "instructions": "The writer's sentiment in context. Read sarcasm as what it really means ('thank you RMC for the romantic darkness' is negative). 'No problem today, finally' is positive. A constructive suggestion that does not complain about a present failure is neutral; a plain request for information is neutral unless it voices frustration; a third-person factual report is neutral."},
    "sentiment_target": {"type": "choice", "options": {"rmc": "The sentiment is directed at the municipal corporation / its services", "other": "Directed at someone or something else (residents, contractors, weather, another authority)", "none": "No clear target"}, "instructions": "Who or what the sentiment is about."},
    "severity": {"type": "score", "scale": config.SEVERITY_LEVELS, "instructions": "How serious is the service impact the post DESCRIBES (not how angry the writer is)."},
}
EXTRACT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "summary_en": {"type": "string", "maxLength": 220},
        "key_phrases": {"type": "array", "maxItems": 5, "items": {"type": "string", "maxLength": 40}},
        "locations": {"type": "array", "maxItems": 4, "items": {"type": "object", "additionalProperties": False,
            "properties": {"mention": {"type": "string", "maxLength": 60}, "english": {"type": "string", "maxLength": 60},
                           "kind": {"type": "string", "enum": ["locality", "road", "landmark", "ward", "city", "water_body", "vague"]},
                           "explicit": {"type": "boolean"}},
            "required": ["mention", "english", "kind", "explicit"]}},
        "sarcasm": {"type": "boolean"},
    },
    "required": ["summary_en", "key_phrases", "locations", "sarcasm"],
}
EXTRACT_SYS = ("You read citizen posts about Rajkot (Gujarat, India) in Gujarati, Hindi, English or a mix. Return JSON only. "
               "summary_en: one neutral English sentence (max 30 words) stating what is reported, where and about which service; never add facts. "
               "key_phrases: up to 5 short phrases in English. locations: every place mentioned (locality, road, landmark, ward, "
               "city, lake/dam) with its English spelling; kind 'vague' for 'our area' type mentions; explicit=true when the "
               "place is named. sarcasm: whether the post is sarcastic.")

def _c(ans: dict, name: str) -> tuple[Any, float, dict]:
    a = ans.get(name) or {}
    return a.get("value"), float(a.get("probability") or 0.0), a.get("distribution") or {}

async def classify_text(text: str, *, source_kind: str = "social", force_full: bool = False) -> dict:
    """The full analysis of one text. Returns the analyses-row fields (no DB access)."""
    text = normalize(text)
    script, counts = script_of(text)
    state = f"SOURCE KIND: {source_kind}\nPOST:\n{text[:3000]}"
    out: dict[str, Any] = {"script": script, "romanized": False, "raw": {}}
    # 1. screen (flash): relevance + language (language only asked when the script does not settle it)
    q = dict(SCREEN_Q)
    if script == "gujarati": lang, lang_p = "gu", 0.98; q.pop("language")
    elif script == "devanagari": lang, lang_p = "hi", 0.95; q.pop("language")
    else: lang, lang_p = "unknown", 0.0
    ans = await decider.decide(state, q, tier=config.DECIDER_TIER_SCREEN, priority="bulk")
    out["raw"]["screen"] = ans
    rel_p = float((ans.get("relevant") or {}).get("probability") or 0.0)
    if "language" in q:
        lang, lang_p, _ = _c(ans, "language")
        out["romanized"] = lang in ("gu", "hi") and script == "latin"
    if script == "mixed" and lang in ("gu", "hi"):
        lp = counts["latin"] / max(1, sum(counts.values()))
        if lp > 0.45: lang, lang_p = "mixed", max(lang_p, 0.6)
    if script == "latin" and lang in ("gu", "hi", "mixed"):
        # Romanised text: the decider's language answer is refined by a transparent lexical rule (share of English words).
        lang, lang_p, share = refine_language(script, lang, lang_p, text, (ans.get("language") or {}).get("distribution") or {})
        out["raw"]["english_share"] = round(share or 0.0, 3); out["romanized"] = True
    out.update(language=lang, language_p=lang_p, relevance_p=rel_p)
    # 2. labels (full) for anything plausibly civic
    if rel_p >= 0.35 or force_full:
        ans2 = await decider.decide(state, LABEL_Q, tier=config.DECIDER_TIER_LABEL, priority="bulk")
        out["raw"]["labels"] = ans2
        cat, cat_p, dist = _c(ans2, "primary_category")
        sec, sec_p, _ = _c(ans2, "secondary_category")
        cats = [{"category": cat, "p": round(cat_p, 4)}]
        if sec and sec != "none" and sec != cat and sec_p >= 0.3: cats.append({"category": sec, "p": round(sec_p, 4)})
        intent, intent_p, _ = _c(ans2, "intent"); sent, sent_p, _ = _c(ans2, "sentiment"); tgt, _, _ = _c(ans2, "sentiment_target")
        sev, sev_p, _ = _c(ans2, "severity")
        relevant = rel_p >= 0.5 and cat != "not_civic"
        out.update(primary_category=cat, categories=cats, intent=intent, intent_p=intent_p, sentiment=sent, sentiment_p=sent_p,
                   sentiment_target=tgt, severity=float(sev or 0), severity_p=sev_p, relevant=relevant)
    else:
        out.update(primary_category="not_civic", categories=[{"category": "not_civic", "p": round(1 - rel_p, 4)}], intent=None, intent_p=None,
                   sentiment=None, sentiment_p=None, sentiment_target=None, severity=None, severity_p=None, relevant=False)
    # 3. free text + locations (generator) for relevant posts; gazetteer always
    gaz_hits = await match_gazetteer(text)
    locs = {h["entity_id"]: h for h in gaz_hits}
    out.update(summary_en=None, key_phrases=[], sarcasm=None)
    if out["relevant"]:
        try:
            ex = await generator.json(EXTRACT_SYS, text[:3000], EXTRACT_SCHEMA, name="civic_extract", max_tokens=400)
            out["raw"]["extract"] = ex
            out.update(summary_en=ex.get("summary_en"), key_phrases=ex.get("key_phrases") or [], sarcasm=ex.get("sarcasm"))
            gaz = await gazetteer(); by_name = {e["name"].lower(): e for e in gaz}
            for e in gaz:
                for a in e.get("aliases") or []: by_name.setdefault(str(a).lower(), e)
            for m in ex.get("locations") or []:
                if m.get("kind") == "vague": continue
                e = by_name.get((m.get("english") or "").lower().strip())
                if e and e["id"] not in locs:
                    locs[e["id"]] = {"mention": m.get("mention"), "entity_id": e["id"], "name": e["name"], "kind": e["kind"],
                                     "method": "explicit" if m.get("explicit") else "inferred", "confidence": 0.7 if m.get("explicit") else 0.45,
                                     "lat": e["lat"], "lon": e["lon"]}
                elif not e and m.get("english"):
                    key = "unresolved:" + m["english"].lower()
                    locs.setdefault(key, {"mention": m.get("mention"), "entity_id": None, "name": m["english"], "kind": m.get("kind"),
                                          "method": "inferred", "confidence": 0.3, "lat": None, "lon": None})
        except Unavailable as e:
            out["raw"]["extract_error"] = str(e)
    out["locations"] = list(locs.values())
    resolved = [l for l in out["locations"] if l.get("entity_id")]
    out["location_method"] = ("explicit" if any(l["method"] == "explicit" for l in resolved) else "inferred" if resolved else "unknown")
    return out

async def analyze_pending(limit: int = 200) -> int:
    """Analyse records that have no analysis yet. Returns the number analysed."""
    rows = await db.fetch("""SELECT r.id, r.content_text, r.published_at, r.lang_hint, s.kind AS source_kind FROM records r
                             JOIN sources s ON s.id=r.source_id LEFT JOIN analyses a ON a.record_id=r.id
                             WHERE a.record_id IS NULL AND r.deleted_at IS NULL ORDER BY random() LIMIT $1""", limit)
    if not rows: return 0
    ver = await versions() | {"prompt": PROMPT_VERSION}; done = 0
    sem = asyncio.Semaphore(config.ANALYZE_CONCURRENCY)
    async def one(r):
        nonlocal done
        async with sem:
            try:
                a = await classify_text(r["content_text"], source_kind=r["source_kind"])
            except Unavailable as e:
                log.warning("record %s: models unavailable (%s)", r["id"], e); return
            emb = await embedder.embed([r["content_text"]])
            vec = emb[0] if emb else None
            await store_analysis(r["id"], a, vec, ver, r["published_at"])
            done += 1
    await asyncio.gather(*(one(r) for r in rows))
    return done

async def store_analysis(rid: int, a: dict, vec: list[float] | None, ver: dict, published_at) -> None:
    status = "needs_verification" if review_reasons(a) else "pending"   # computed first so the reasons are stored in raw
    dup, cluster = False, rid
    if vec is not None:
        near = await db.fetchrow("""SELECT a.record_id, a.dedupe_cluster, 1 - (a.embedding <=> $1::vector) AS cos FROM analyses a JOIN records r ON r.id=a.record_id
                                    WHERE a.embedding IS NOT NULL AND a.record_id <> $2 AND r.deleted_at IS NULL
                                      AND ($3::timestamptz IS NULL OR r.published_at IS NULL OR abs(extract(epoch from (r.published_at - $3::timestamptz))) < 7*86400)
                                    ORDER BY a.embedding <=> $1::vector LIMIT 1""", db.vec(vec), rid, published_at)
        if near and near["cos"] is not None and float(near["cos"]) >= config.NEAR_DUP_COSINE:
            dup, cluster = True, int(near["dedupe_cluster"] or near["record_id"])
    await db.execute("""INSERT INTO analyses(record_id, language, language_p, script, romanized, relevant, relevance_p, primary_category, categories,
                        intent, intent_p, sentiment, sentiment_p, sentiment_target, severity, severity_p, summary_en, key_phrases, locations,
                        location_method, is_duplicate, dedupe_cluster, model_versions, raw, embedding)
                        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21,$22,$23,$24,$25::vector)
                        ON CONFLICT (record_id) DO UPDATE SET analyzed_at=now(), language=EXCLUDED.language, language_p=EXCLUDED.language_p,
                        script=EXCLUDED.script, romanized=EXCLUDED.romanized, relevant=EXCLUDED.relevant, relevance_p=EXCLUDED.relevance_p,
                        primary_category=EXCLUDED.primary_category, categories=EXCLUDED.categories, intent=EXCLUDED.intent, intent_p=EXCLUDED.intent_p,
                        sentiment=EXCLUDED.sentiment, sentiment_p=EXCLUDED.sentiment_p, sentiment_target=EXCLUDED.sentiment_target, severity=EXCLUDED.severity,
                        severity_p=EXCLUDED.severity_p, summary_en=EXCLUDED.summary_en, key_phrases=EXCLUDED.key_phrases, locations=EXCLUDED.locations,
                        location_method=EXCLUDED.location_method, is_duplicate=EXCLUDED.is_duplicate, dedupe_cluster=EXCLUDED.dedupe_cluster,
                        model_versions=EXCLUDED.model_versions, raw=EXCLUDED.raw, embedding=EXCLUDED.embedding""",
                     rid, a["language"], a["language_p"], a["script"], a["romanized"], a["relevant"], a["relevance_p"], a["primary_category"],
                     a["categories"], a["intent"], a["intent_p"], a["sentiment"], a["sentiment_p"], a["sentiment_target"], a["severity"], a["severity_p"],
                     a["summary_en"], a["key_phrases"], a["locations"], a["location_method"], dup, cluster, ver, a["raw"], db.vec(vec))
    await db.execute("DELETE FROM record_locations WHERE record_id=$1", rid)
    for l in a["locations"]:
        if l.get("entity_id"):
            await db.execute("INSERT INTO record_locations(record_id, entity_id, method, confidence) VALUES ($1,$2,$3,$4) ON CONFLICT DO NOTHING",
                             rid, l["entity_id"], l["method"], float(l.get("confidence") or 0))
    # Uncertainty queue: low-confidence or borderline records are routed to human verification (never overriding a human decision).
    await db.execute("""INSERT INTO record_review_state(record_id, review_status) VALUES ($1,$2) ON CONFLICT (record_id) DO UPDATE
                        SET review_status = CASE WHEN record_review_state.review_status IN ('pending','needs_verification') THEN EXCLUDED.review_status
                                                 ELSE record_review_state.review_status END""", rid, status)

def review_reasons(a: dict) -> list[str]:
    """Why a record should be checked by a person. Thresholds are deliberately simple and visible."""
    why = []
    rp = float(a.get("relevance_p") or 0)
    if 0.35 <= rp < 0.65: why.append(f"borderline relevance ({rp:.2f})")
    if a.get("relevant"):
        cp = max((c.get("p", 0) for c in a.get("categories") or []), default=0)
        if cp < 0.5: why.append(f"low category confidence ({cp:.2f})")
        if a.get("sentiment_p") is not None and a["sentiment_p"] < 0.45: why.append(f"low sentiment confidence ({a['sentiment_p']:.2f})")
        if a.get("language_p") is not None and a["language_p"] < 0.55: why.append("uncertain language")
        if a.get("sarcasm") and a.get("sentiment") == "positive": why.append("sarcasm flagged on a positive label")
    a.setdefault("raw", {})["review_reasons"] = why
    return why

async def reapply_rules(limit: int = 2000) -> int:
    """Cheap re-analysis for changes that touch only the deterministic post-rules: re-derives language for Latin-script
    rows from the stored decider answers, recomputes the verification queue, and stamps the current prompt version.
    Model answers are not re-requested (nothing in the questions changed)."""
    rows = await db.fetch("""SELECT a.record_id, a.script, a.language, a.language_p, a.raw, a.relevance_p, a.relevant, a.categories, a.sentiment, a.sentiment_p, a.model_versions, r.content_text
                             FROM analyses a JOIN records r ON r.id=a.record_id WHERE r.deleted_at IS NULL AND a.model_versions->>'prompt' IS DISTINCT FROM $1 ORDER BY a.record_id LIMIT $2""", PROMPT_VERSION, limit)
    n = 0
    for r in rows:
        raw = dict(r["raw"] or {}); lang, lang_p = r["language"], r["language_p"]; rom = r["script"] == "latin" and lang in ("gu", "hi", "mixed")
        screen = (raw.get("screen") or {}).get("language") or {}
        if r["script"] == "latin" and screen.get("value") in ("gu", "hi", "mixed"):
            lang, lang_p, share = refine_language("latin", screen["value"], float(screen.get("probability") or 0), normalize(r["content_text"]), screen.get("distribution") or {})
            raw["english_share"] = round(share or 0.0, 3); rom = True
        a = {"relevance_p": r["relevance_p"], "relevant": r["relevant"], "categories": r["categories"], "sentiment": r["sentiment"], "sentiment_p": r["sentiment_p"],
             "language_p": lang_p, "sarcasm": (raw.get("extract") or {}).get("sarcasm"), "raw": raw}
        status = "needs_verification" if review_reasons(a) else "pending"
        await db.execute("UPDATE analyses SET language=$2, language_p=$3, romanized=$4, raw=$5, model_versions=$6 WHERE record_id=$1",
                         r["record_id"], lang, lang_p, rom, raw, dict(r["model_versions"] or {}) | {"prompt": PROMPT_VERSION})
        await db.execute("""INSERT INTO record_review_state(record_id, review_status) VALUES ($1,$2) ON CONFLICT (record_id) DO UPDATE
                            SET review_status = CASE WHEN record_review_state.review_status IN ('pending','needs_verification') THEN EXCLUDED.review_status
                                                     ELSE record_review_state.review_status END""", r["record_id"], status)
        n += 1
    return n

async def reanalyze(scope: str = "stale", limit: int = 500, after_id: int = 0) -> tuple[int, int]:
    """Re-run the analysis on existing records: 'stale' (older prompt version), 'synthetic', a source id, or 'all'.
    Returns (records re-analysed, last record id) so callers can page through large scopes."""
    cond = {"stale": "a.model_versions->>'prompt' IS DISTINCT FROM $3", "all": "$3::text IS NOT NULL",
            "synthetic": "r.source_id='synthetic-demo' AND $3::text IS NOT NULL"}.get(scope, "r.source_id=$3")
    param = PROMPT_VERSION if scope in ("stale", "all", "synthetic") else scope
    rows = await db.fetch(f"""SELECT r.id, r.content_text, r.published_at, s.kind AS source_kind FROM records r JOIN sources s ON s.id=r.source_id
                              JOIN analyses a ON a.record_id=r.id WHERE r.deleted_at IS NULL AND r.id > $2 AND {cond} ORDER BY r.id LIMIT $1""", limit, after_id, param)
    if not rows: return 0, after_id
    ver = await versions() | {"prompt": PROMPT_VERSION}; done = 0
    sem = asyncio.Semaphore(config.ANALYZE_CONCURRENCY)
    async def one(r):
        nonlocal done
        async with sem:
            try: a = await classify_text(r["content_text"], source_kind=r["source_kind"])
            except Unavailable as e: log.warning("record %s: models unavailable (%s)", r["id"], e); return
            emb = await embedder.embed([r["content_text"]])
            await store_analysis(r["id"], a, emb[0] if emb else None, ver, r["published_at"]); done += 1
    await asyncio.gather(*(one(r) for r in rows))
    return done, int(rows[-1]["id"])

async def search(query: str, k: int = 20) -> list[dict]:
    emb = await embedder.embed([query], priority="interactive")
    if not emb: return []
    rows = await db.fetch("""SELECT r.id, r.content_text, a.primary_category, a.sentiment, 1 - (a.embedding <=> $1::vector) AS score
                             FROM analyses a JOIN records r ON r.id=a.record_id WHERE a.embedding IS NOT NULL AND r.deleted_at IS NULL
                             ORDER BY a.embedding <=> $1::vector LIMIT $2""", db.vec(emb[0]), k)
    return [dict(r) | {"score": round(float(r["score"]), 4)} for r in rows]
