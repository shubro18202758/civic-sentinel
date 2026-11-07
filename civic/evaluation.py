"""Model evaluation: accuracy and macro-F1 per task, per language and per content type; PRD 14.1 gates; agreement with reviewers.

Label sets, all stored in `gold_labels` and never shown as model output:
  synthetic            240 posts authored with their labels. Validates the contract and the languages, not production accuracy.
  rajkot-silver-dev    real records labelled blind by an AI annotator (Claude), used while refining questions.
  rajkot-silver-test   real records labelled the same way and never used for refinement: the honest real-data estimate available today.
  <annotation sets>    labelled by RMC reviewers in the dashboard's Annotation page. The first such set is the evaluation of record.

Scoring rules (stated so the numbers can be reproduced):
  * category / intent / language: every record counts; macro-F1 over the labels that occur in gold or predictions.
  * sentiment: scored on civic records. Gold 'uncertain' means the annotator abstained, so those records are excluded (there is no right
    answer to match); the model's own 'uncertain' answers count as errors. The strict five-label figure is reported beside it.
  * location recall: a record with gold places counts as a hit when any resolved predicted entity is one of them. Location precision:
    resolved predicted sub-city entities that are gold places, over all resolved predicted sub-city entities.
Run: python -m civic eval  -> eval/latest.json, eval/REPORT.md
"""

from __future__ import annotations

import datetime as dt
import json
from collections import Counter, defaultdict

from . import config, db, taxonomy

SILVER_ANNOTATOR = "ai:claude-opus-5-5-blind-2026-11-07"
CIVIC_SENTIMENTS = {"positive", "negative", "neutral", "mixed"}


def macro_f1(pairs: list[tuple[str, str]], labels: set[str] | None = None) -> float:
    labels = labels or {g for g, _ in pairs} | {p for _, p in pairs}
    f1s = []
    for label in labels:
        tp = sum(1 for g, p in pairs if g == label and p == label)
        fp = sum(1 for g, p in pairs if g != label and p == label)
        fn = sum(1 for g, p in pairs if g == label and p != label)
        if tp + fp + fn == 0:
            continue
        pr = tp / (tp + fp) if tp + fp else 0
        rc = tp / (tp + fn) if tp + fn else 0
        f1s.append(2 * pr * rc / (pr + rc) if pr + rc else 0)
    return round(sum(f1s) / len(f1s), 4) if f1s else 0.0


def accuracy(pairs: list[tuple[str, str]]) -> float | None:
    return round(sum(1 for g, p in pairs if g == p) / len(pairs), 4) if pairs else None


def confusion(pairs: list[tuple[str, str]]) -> dict[str, dict[str, int]]:
    c: dict[str, Counter] = defaultdict(Counter)
    for g, p in pairs:
        c[g][p] += 1
    return {g: dict(v.most_common()) for g, v in c.items()}


def cohen_kappa(pairs: list[tuple[str, str]]) -> float | None:
    """Chance-corrected agreement between two annotators."""
    if not pairs:
        return None
    n = len(pairs)
    observed = sum(1 for a, b in pairs if a == b) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    expected = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return round((observed - expected) / (1 - expected), 4) if expected < 1 else 1.0


def _gold_relevant(g: dict) -> bool:
    return bool(g["relevant"]) if "relevant" in g else g.get("primary_category") != "not_civic"


def block(items: list[dict]) -> dict:
    """Metrics for one slice. Each item is {gold: {...}, pred: {...}}; a field missing from gold is simply not scored."""
    civic = [i for i in items if _gold_relevant(i["gold"])]
    cat = [(i["gold"].get("primary_category", "not_civic"), i["pred"]["primary_category"] or "none") for i in items]
    sen_all = [(i["gold"]["sentiment"], i["pred"]["sentiment"] or "uncertain") for i in civic if i["gold"].get("sentiment")]
    sen = [(g, p) for g, p in sen_all if g != "uncertain"]
    inn = [(i["gold"]["intent"], i["pred"]["intent"] or "other") for i in civic if i["gold"].get("intent")]
    lang = [(i["gold"]["language"], i["pred"]["language"] or "unknown") for i in items if i["gold"].get("language")]
    rel = [(str(_gold_relevant(i["gold"])), str(bool(i["pred"]["relevant"]))) for i in items]
    tp = sum(1 for g, p in rel if g == "True" and p == "True")
    fp = sum(1 for g, p in rel if g == "False" and p == "True")
    fn = sum(1 for g, p in rel if g == "True" and p == "False")
    ctype = [(i["gold"]["content_type"], i["pred"].get("content_type") or "none") for i in civic if i["gold"].get("content_type") and i["pred"]["relevant"]]
    issue = [
        (i["gold"]["issue_type"], i["pred"].get("issue_type") or "none")
        for i in civic
        if i["gold"].get("issue_type") and i["pred"]["relevant"] and i["pred"]["primary_category"] == i["gold"].get("primary_category")
    ]
    complaint = [(str(i["gold"]["intent"] == "complaint"), str(i["pred"]["intent"] == "complaint")) for i in civic if i["gold"].get("intent")]
    loc = [i for i in items if i["gold"].get("locations")]
    loc_hit = sum(1 for i in loc if {x["name"].lower() for x in i["pred"]["locations"] if x.get("entity_id")} & {n.lower() for n in i["gold"]["locations"]})
    predicted = correct = 0
    for i in items:
        if "locations" not in i["gold"]:
            continue
        gold_places = {n.lower() for n in i["gold"].get("locations") or []}
        for x in i["pred"]["locations"]:
            if x.get("entity_id") and x.get("kind") != "city":
                predicted += 1
                correct += x["name"].lower() in gold_places
    categories = set(taxonomy.categories())
    return {
        "n": len(items),
        "n_civic": len(civic),
        "category_macro_f1": macro_f1(cat, categories),
        "category_accuracy": accuracy(cat),
        "sentiment_macro_f1": macro_f1(sen, CIVIC_SENTIMENTS),
        "sentiment_accuracy": accuracy(sen),
        "sentiment_n": len(sen),
        "sentiment_macro_f1_strict": macro_f1(sen_all, set(config.SENTIMENTS)),
        "intent_macro_f1": macro_f1(inn, set(config.INTENTS)),
        "intent_accuracy": accuracy(inn),
        "complaint_vs_other_f1": macro_f1(complaint, {"True", "False"}) if complaint else None,
        "language_accuracy": accuracy(lang),
        "language_unknown": sum(1 for _, pred in lang if pred == "unknown"),
        "language_accuracy_when_answered": accuracy([x for x in lang if x[1] != "unknown"]),
        "relevance_f1": macro_f1(rel, {"True", "False"}),
        "relevance_precision": round(tp / (tp + fp), 4) if tp + fp else None,
        "relevance_recall": round(tp / (tp + fn), 4) if tp + fn else None,
        "content_type_accuracy": accuracy(ctype),
        "issue_type_accuracy": accuracy(issue),
        "issue_type_n": len(issue),
        "location_recall": round(loc_hit / len(loc), 4) if loc else None,
        "location_n": len(loc),
        "location_precision": round(correct / predicted, 4) if predicted else None,
        "location_predictions": predicted,
    }


async def load_silver() -> int:
    """Attach the AI-annotated real-record labels (data/rajkot_silver.jsonl, keyed by source id) to the records they describe."""
    path = config.DATA_DIR / "rajkot_silver.jsonl"
    if not path.exists():
        return 0
    n = 0
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        g = json.loads(line)
        rid = await db.fetchval("SELECT id FROM records WHERE source_id=$1 AND source_record_id=$2 AND deleted_at IS NULL", g["source_id"], g["source_record_id"])
        if rid:
            labels = {k: v for k, v in g.items() if k not in ("source_id", "source_record_id", "split")}
            await db.execute(
                "INSERT INTO gold_labels(record_id,set_name,annotator,labels) VALUES ($1,$2,$3,$4) ON CONFLICT (record_id,set_name,annotator) DO UPDATE SET labels=EXCLUDED.labels",
                rid,
                f"rajkot-silver-{g['split']}",
                SILVER_ANNOTATOR,
                labels,
            )
            n += 1
    return n


async def _items(set_name: str) -> list[dict]:
    rows = await db.fetch(
        """SELECT DISTINCT ON (g.record_id) g.record_id, g.labels, a.language, a.relevant, a.primary_category, a.sentiment, a.intent, a.locations, a.issue_type, a.content_type, a.is_duplicate, a.dedupe_cluster, a.model_versions
           FROM gold_labels g JOIN analyses a ON a.record_id=g.record_id WHERE g.set_name=$1 ORDER BY g.record_id, g.created_at DESC""",
        set_name,
    )
    return [
        {
            "id": r["record_id"],
            "gold": r["labels"],
            "cluster": r["dedupe_cluster"],
            "is_duplicate": r["is_duplicate"],
            "models": r["model_versions"],
            "pred": {k: r[k] for k in ("language", "relevant", "primary_category", "sentiment", "intent", "issue_type", "content_type")} | {"locations": r["locations"] or []},
        }
        for r in rows
    ]


async def reviewer_agreement(days: int = 90) -> dict:
    """Model vs human: of the records people reviewed, how often did they keep each model label? (the production metric)"""
    rows = await db.fetch(
        "SELECT v.review_status, v.changes, a.primary_category, a.sentiment, a.intent FROM reviews v JOIN analyses a ON a.record_id=v.record_id WHERE v.created_at > now() - ($1 || ' days')::interval",
        str(days),
    )
    if not rows:
        return {"reviews": 0, "days": days}
    fields = {"primary_category": [0, 0], "sentiment": [0, 0], "intent": [0, 0]}
    statuses = Counter(r["review_status"] for r in rows)
    for r in rows:
        if r["review_status"] in ("irrelevant", "excluded"):
            continue
        ch = r["changes"] or {}
        for f, c in fields.items():
            if f in ch and ch[f] != r[f]:
                c[1] += 1
            else:
                c[0] += 1
    return {
        "reviews": len(rows),
        "days": days,
        "status_counts": dict(statuses),
        "agreement": {f: {"kept": c[0], "changed": c[1], "rate": round(c[0] / (c[0] + c[1]), 4) if c[0] + c[1] else None} for f, c in fields.items()},
    }


def _gates(b: dict) -> dict:
    return {"category_gate_0_80": b["category_macro_f1"] >= 0.80, "sentiment_gate_0_75": b["sentiment_macro_f1"] >= 0.75}


async def score_set(set_name: str) -> dict:
    items = await _items(set_name)
    if not items:
        return {"n": 0}
    by_lang: dict[str, list] = defaultdict(list)
    for i in items:
        by_lang[i["gold"].get("language") or "unknown"].append(i)
    overall = block(items)
    return {"n": len(items), "overall": overall, "by_language": {k: block(v) for k, v in sorted(by_lang.items())}, "gates": _gates(overall), "models": dict(items[0]["models"] or {})}


async def run_eval() -> dict:
    await taxonomy.refresh()
    await load_silver()
    items = await _items("synthetic")
    by_lang: dict[str, list] = defaultdict(list)
    by_note: dict[str, list] = defaultdict(list)
    for i in items:
        by_lang[i["gold"]["language"]].append(i)
        note = i["gold"].get("notes")
        for tag in note if isinstance(note, list) else [note]:
            if tag and tag != "none":
                by_note[tag].append(i)
    rom = [i for i in items if i["gold"].get("romanized")]
    overall = block(items)
    civic = [i for i in items if i["gold"]["primary_category"] != "not_civic"]
    multi = [i for i in by_note.get("multi_issue", []) if len(i["gold"].get("categories") or []) > 1]
    multi_hit = 0
    for i in multi:
        predicted = {c["category"] for c in await _pred_categories(i["id"])}
        if set(i["gold"]["categories"]) & predicted - {i["gold"]["primary_category"]}:
            multi_hit += 1
    dups = by_note.get("near_duplicate", [])
    cluster_sizes = Counter(i["cluster"] for i in items)
    dup_clusters = Counter(i["cluster"] for i in dups)
    wrong_merges = sum(n for c, n in cluster_sizes.items() if n > 1 and dup_clusters.get(c, 0) != n)
    sets = {name: await score_set(name) for name in ("rajkot-silver-dev", "rajkot-silver-test")}
    annotated = [r["set_name"] for r in await db.fetch("SELECT DISTINCT set_name FROM gold_labels WHERE set_name NOT IN ('synthetic','rajkot-silver-dev','rajkot-silver-test')")]
    for name in annotated:
        sets[name] = await score_set(name)
    has_record_set = any(sets[n].get("n", 0) >= 200 for n in annotated)
    test = sets.get("rajkot-silver-test") or {}
    out = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "n": len(items),
        "overall": overall,
        "by_language": {k: block(v) for k, v in sorted(by_lang.items())},
        "romanized": block(rom) if rom else None,
        "by_content_type": {k: block(v) for k, v in sorted(by_note.items())},
        "multi_label": {"n": len(multi), "secondary_found": multi_hit, "recall": round(multi_hit / len(multi), 4) if multi else None},
        "near_duplicates": {
            "n": len(dups),
            "clustered": sum(n for n in dup_clusters.values() if n > 1),
            "posts_merged_wrongly": wrong_merges,
            "note": "Posts of the labelled translated pairs that share a cluster with their partner, and other posts of the set that were merged into a cluster they do not belong to.",
        },
        "gates": _gates(overall),
        "sets": sets,
        "confusion_category": confusion([(i["gold"]["primary_category"], i["pred"]["primary_category"] or "none") for i in items]),
        "confusion_sentiment": confusion([(i["gold"]["sentiment"], i["pred"]["sentiment"] or "uncertain") for i in civic]),
        "confusion_intent": confusion([(i["gold"]["intent"], i["pred"]["intent"] or "other") for i in civic]),
        "confusion_language": confusion([(i["gold"]["language"] + ("-rom" if i["gold"].get("romanized") else ""), i["pred"]["language"] or "unknown") for i in items]),
        "reviewer_agreement": await reviewer_agreement(),
        "models": dict(items[0]["models"]) if items else {},
        "scoring": "sentiment scored on civic records with a definite gold label (gold 'uncertain' excluded); strict figure keeps all five labels",
        "note": "Synthetic labelled set authored with the demo posts. Real-data figures use records labelled blind by an AI annotator, not by qualified reviewers.",
        "deployment_status": (
            "reviewer-labelled evaluation set available"
            if has_record_set
            else "Restricted to a human-reviewed pilot (PRD 14.1): no reviewer-labelled, representative Rajkot set exists yet. Create one in the Annotation page."
        ),
        "real_data_gates": test.get("gates"),
    }
    await db.execute("INSERT INTO evaluations(data) VALUES ($1)", out)
    config.EVAL_DIR.mkdir(exist_ok=True)
    (config.EVAL_DIR / "latest.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    (config.EVAL_DIR / "REPORT.md").write_text(render_report(out))
    return out


async def _pred_categories(rid: int) -> list[dict]:
    return await db.fetchval("SELECT categories FROM analyses WHERE record_id=$1", rid) or []


def _row(name: str, b: dict) -> str:
    return (
        f"| {name} | {b['n']} | {b['category_macro_f1']} / {b['category_accuracy']} | {b['sentiment_macro_f1']} / {b['sentiment_accuracy']} ({b['sentiment_n']}) | "
        f"{b['intent_macro_f1']} / {b['intent_accuracy']} | {b['language_accuracy']} | {b['relevance_f1']} | {b['location_recall']} ({b['location_n']}) |"
    )


HEADER = ["| Slice | n | Category F1 / acc | Sentiment F1 / acc (n) | Intent F1 / acc | Language acc | Relevance F1 | Location recall |", "|---|---|---|---|---|---|---|---|"]


def render_report(out: dict) -> str:
    g = out["gates"]
    ov = out["overall"]
    md = [
        f"# Model evaluation, {out['generated_at'][:16]} UTC",
        "",
        f"**Deployment status:** {out['deployment_status']}",
        "",
        out["note"],
        "",
        f"Models: `{json.dumps(out['models'])}`",
        "",
        f"Scoring: {out['scoring']}.",
        "",
    ]
    test, dev = out["sets"].get("rajkot-silver-test") or {}, out["sets"].get("rajkot-silver-dev") or {}
    if test.get("n"):
        t = test["overall"]
        md += [
            "## Real Rajkot records (AI-annotated, blind)",
            "",
            f"Labels were written by an AI annotator without seeing model output. The test half ({test['n']} records) was never used to refine the questions; the dev half ({dev.get('n', 0)} records) was. They come from the sources running today, so they are mostly news headlines: {t['n_civic']} of the {t['n']} test records are civic.",
            "",
            f"Test half: relevance precision {t['relevance_precision']}, recall {t['relevance_recall']}, F1 {t['relevance_f1']}.",
            "",
            *HEADER,
            _row("test overall", t),
            *[_row(f"test {k}", v) for k, v in test["by_language"].items()],
            _row("dev overall", dev["overall"]) if dev.get("n") else "",
            "",
            f"Issue type accuracy {t['issue_type_accuracy']} ({t['issue_type_n']} records whose category also matched); kind-of-text accuracy {t['content_type_accuracy']}. Gates on the test half: category macro-F1 {'PASS' if test['gates']['category_gate_0_80'] else 'FAIL'} ({t['category_macro_f1']}), sentiment macro-F1 {'PASS' if test['gates']['sentiment_gate_0_75'] else 'FAIL'} ({t['sentiment_macro_f1']}). Macro-F1 here runs over the labels present, several with very few examples, so accuracy is the steadier number.",
            "",
        ]
    md += [
        "## Labelled synthetic set",
        "",
        f"{out['n']} posts authored with their labels: every language, category, intent and sentiment.",
        "",
        *HEADER,
        _row("overall", ov),
        *[_row(k, v) for k, v in out["by_language"].items()],
    ]
    if out["romanized"]:
        md.append(_row("romanized gu/hi", out["romanized"]))
    md += [
        "",
        f"Language: {ov['language_unknown']} of {out['n']} posts were left 'unknown' because the model's confidence was under 0.40, which is the intended behaviour for romanised text it cannot place. Accuracy on the rest: {ov['language_accuracy_when_answered']}.",
        "",
        f"Gate category macro-F1 >= 0.80: **{'PASS' if g['category_gate_0_80'] else 'FAIL'}** ({ov['category_macro_f1']}); sentiment macro-F1 >= 0.75: **{'PASS' if g['sentiment_gate_0_75'] else 'FAIL'}** ({ov['sentiment_macro_f1']}; strict five-label figure {ov['sentiment_macro_f1_strict']}).",
        "",
    ]
    if out.get("by_content_type"):
        md += ["### By content type (PRD 8.3)", "", *HEADER, *[_row(k.replace("_", " "), v) for k, v in out["by_content_type"].items()], ""]
    ml, nd = out.get("multi_label") or {}, out.get("near_duplicates") or {}
    md += [
        f"Multi-issue posts: a second gold service was found in {ml.get('secondary_found')} of {ml.get('n')} (recall {ml.get('recall')}). Translated pairs: {nd.get('clustered')} of {nd.get('n')} posts share a cluster with their partner; {nd.get('posts_merged_wrongly')} other posts were merged wrongly. Location precision {ov['location_precision']} over {ov['location_predictions']} sub-city assignments. Complaint-versus-other macro-F1 {ov['complaint_vs_other_f1']}. Issue type and kind of text have no gold labels in this set.",
        "",
    ]
    for title, key in (
        ("Category confusion (gold -> predicted)", "confusion_category"),
        ("Sentiment confusion (civic records)", "confusion_sentiment"),
        ("Intent confusion (civic records)", "confusion_intent"),
        ("Language confusion (gold, -rom = romanised)", "confusion_language"),
    ):
        md += [f"## {title}", ""] + [f"- {gold}: " + ", ".join(f"{p} {n}" for p, n in d.items()) for gold, d in out[key].items()] + [""]
    for name, s in out["sets"].items():
        if name.startswith("rajkot-silver") or not s.get("n"):
            continue
        md += [f"## Reviewer-labelled set: {name}", "", *HEADER, _row("overall", s["overall"]), *[_row(k, v) for k, v in s["by_language"].items()], ""]
    ra = out.get("reviewer_agreement") or {}
    md += ["## Reviewer agreement (live workflow)", ""]
    if ra.get("reviews"):
        md.append(f"{ra['reviews']} reviews in the last {ra['days']} days; statuses {ra.get('status_counts')}.")
        md += [f"- {f}: kept {v['kept']}, changed {v['changed']}, agreement {v['rate']}" for f, v in ra["agreement"].items()]
    else:
        md.append("No reviews recorded yet; agreement is reported once analysts verify records in the dashboard.")
    return "\n".join(md) + "\n"
