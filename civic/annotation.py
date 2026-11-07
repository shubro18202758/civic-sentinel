"""The labelling workspace behind the PRD's evaluation of record (8.3, 18.7): reviewers label a stratified sample of real records blind to
the model's answers, optionally twice, and the evaluation scores the model against those labels and reports chance-corrected agreement."""

from __future__ import annotations

import re
from collections import defaultdict

from . import config, db, evaluation, taxonomy

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,48}$")
RESERVED = ("synthetic", "rajkot-silver-dev", "rajkot-silver-test")
FIELDS = ("primary_category", "sentiment", "intent", "language")


async def create_set(name: str, size: int, *, description: str = "", created_by: str = "", source: str | None = None) -> dict:
    if not NAME_RE.fullmatch(name) or name in RESERVED:
        raise ValueError("set name: lowercase letters, digits and dashes, 3 to 49 characters, and not a reserved name")
    if not 10 <= size <= 5000:
        raise ValueError("size must be between 10 and 5000")
    if await db.fetchval("SELECT 1 FROM annotation_sets WHERE name=$1", name):
        raise ValueError(f"a set named {name} already exists")
    # Proportional stratified sample over source and language, so small sources and languages are represented.
    rows = await db.fetch(
        """SELECT r.id, r.source_id, COALESCE(a.language,'unknown') AS language FROM records r JOIN analyses a ON a.record_id=r.id
           WHERE NOT r.synthetic AND r.deleted_at IS NULL AND ($1::text IS NULL OR r.source_id=$1) ORDER BY md5(r.id::text || $2)""",
        source,
        name,
    )
    strata: dict[tuple, list[int]] = defaultdict(list)
    for r in rows:
        strata[(r["source_id"], r["language"])].append(r["id"])
    total = len(rows)
    chosen: list[int] = []
    for ids in strata.values():
        take = max(1, round(size * len(ids) / total)) if total else 0
        chosen += ids[:take]
    chosen = chosen[:size]
    async with db.transaction() as c:
        await c.execute("INSERT INTO annotation_sets(name, description, created_by, params) VALUES ($1,$2,$3,$4)", name, description, created_by, {"size": size, "source": source})
        for pos, rid in enumerate(sorted(chosen, key=lambda i: hash((i, name)))):
            await c.execute("INSERT INTO annotation_tasks(set_name, record_id, position) VALUES ($1,$2,$3)", name, rid, pos)
    return {"name": name, "tasks": len(chosen), "available": total}


async def next_task(name: str, annotator: str) -> dict | None:
    """The next record this annotator has not labelled: text and provenance only, never a model answer."""
    r = await db.fetchrow(
        """SELECT t.record_id, t.position, r.content_text, r.source_id, r.source_url, r.published_at FROM annotation_tasks t JOIN records r ON r.id=t.record_id
           WHERE t.set_name=$1 AND r.deleted_at IS NULL AND NOT EXISTS (SELECT 1 FROM gold_labels g WHERE g.record_id=t.record_id AND g.set_name=$1 AND g.annotator=$2) ORDER BY t.position LIMIT 1""",
        name,
        annotator,
    )
    if not r:
        return None
    return {
        "record_id": r["record_id"],
        "position": r["position"],
        "content_text": r["content_text"],
        "source_id": r["source_id"],
        "source_url": r["source_url"],
        "published_at": r["published_at"].isoformat() if r["published_at"] else None,
    }


def clean_labels(labels: dict) -> dict:
    given = {k: v for k, v in labels.items() if v not in (None, "")}
    out: dict = {"relevant": bool(given.get("relevant"))}
    lang = given.get("language")
    if lang not in config.LANGUAGES:
        raise ValueError("language is required")
    out["language"] = lang
    if out["relevant"]:
        cat = given.get("primary_category")
        if cat not in taxonomy.civic_categories():
            raise ValueError("a relevant record needs a civic category")
        sent, intent = given.get("sentiment"), given.get("intent")
        if sent not in config.SENTIMENTS or intent not in config.INTENTS:
            raise ValueError("a relevant record needs a sentiment and an intent")
        out |= {"primary_category": cat, "sentiment": sent, "intent": intent}
        issue = given.get("issue_type")
        if issue:
            if issue not in taxonomy.issue_types().get(cat, {}):
                raise ValueError("that issue type does not belong to the chosen category")
            out["issue_type"] = issue
        ctype = given.get("content_type")
        if ctype:
            if ctype not in config.CONTENT_TYPES:
                raise ValueError("unknown kind of text")
            out["content_type"] = ctype
        locations = given.get("locations")
        if locations is not None:
            if not isinstance(locations, list) or not all(isinstance(x, str) for x in locations):
                raise ValueError("locations must be a list of place names")
            out["locations"] = locations[:8]
    else:
        out["primary_category"] = taxonomy.NOT_CIVIC
    return out


async def submit(name: str, record_id: int, annotator: str, labels: dict) -> None:
    if not await db.fetchval("SELECT 1 FROM annotation_tasks WHERE set_name=$1 AND record_id=$2", name, record_id):
        raise LookupError("that record is not in this set")
    await db.execute(
        "INSERT INTO gold_labels(record_id,set_name,annotator,labels) VALUES ($1,$2,$3,$4) ON CONFLICT (record_id,set_name,annotator) DO UPDATE SET labels=EXCLUDED.labels, created_at=now()",
        record_id,
        name,
        annotator,
        clean_labels(labels),
    )


async def overview() -> list[dict]:
    rows = await db.fetch(
        """SELECT s.name, s.description, s.created_by, s.created_at, (SELECT count(*) FROM annotation_tasks t WHERE t.set_name=s.name) AS tasks,
                  (SELECT count(DISTINCT g.record_id) FROM gold_labels g WHERE g.set_name=s.name) AS labelled FROM annotation_sets s ORDER BY s.created_at DESC"""
    )
    return [dict(r) | {"created_at": r["created_at"].isoformat()} for r in rows]


async def report(name: str) -> dict:
    rows = await db.fetch("SELECT record_id, annotator, labels FROM gold_labels WHERE set_name=$1", name)
    by_annotator: dict[str, int] = defaultdict(int)
    by_record: dict[int, dict[str, dict]] = defaultdict(dict)
    for r in rows:
        by_annotator[r["annotator"]] += 1
        by_record[r["record_id"]][r["annotator"]] = r["labels"]
    annotators = sorted(by_annotator)
    agreement: dict[str, dict] = {}
    for i, a in enumerate(annotators):
        for b in annotators[i + 1 :]:
            both = [(v[a], v[b]) for v in by_record.values() if a in v and b in v]
            agreement[f"{a} / {b}"] = {
                "records": len(both),
                "kappa": {f: evaluation.cohen_kappa([(x.get(f, "-"), y.get(f, "-")) for x, y in both]) for f in FIELDS},
                "relevance_kappa": evaluation.cohen_kappa([(str(x.get("relevant")), str(y.get("relevant"))) for x, y in both]),
            }
    return {
        "name": name,
        "annotators": dict(by_annotator),
        "double_labelled": sum(1 for v in by_record.values() if len(v) > 1),
        "agreement": agreement,
        "model_vs_gold": await evaluation.score_set(name),
    }
