"""Model evaluation against the labelled synthetic set: accuracy and macro-F1 per task, per language; PRD 14.1 gates;
reviewer-agreement statistics from the live review workflow.

Scoring rules (stated so the numbers can be reproduced):
  * category / intent / language: every record counts; macro-F1 over the labels that occur in gold or predictions.
  * sentiment: scored on civic records only. Gold 'uncertain' means the annotator abstained, so those records are
    excluded from the sentiment score (there is no right answer to match); the model's own 'uncertain' answers count
    as errors against a definite gold label. The strict figure (all five labels, nothing excluded) is reported beside it.
  * location recall: a record with gold places counts as a hit when any resolved predicted entity is one of them.
The gold labels were authored with the synthetic posts (not Rajkot citizen data), so this measures the pipeline's
behaviour on the contract, not production accuracy. Run: python -m civic eval  -> eval/latest.json, eval/REPORT.md
"""
from __future__ import annotations
import asyncio, datetime as dt, json
from collections import defaultdict, Counter
from civic import config, db

def macro_f1(pairs: list[tuple[str, str]], labels: set[str] | None = None) -> float:
    labels = labels or {g for g, _ in pairs} | {p for _, p in pairs}
    f1s = []
    for l in labels:
        tp = sum(1 for g, p in pairs if g == l and p == l); fp = sum(1 for g, p in pairs if g != l and p == l); fn = sum(1 for g, p in pairs if g == l and p != l)
        if tp + fp + fn == 0: continue
        pr = tp / (tp + fp) if tp + fp else 0; rc = tp / (tp + fn) if tp + fn else 0
        f1s.append(2 * pr * rc / (pr + rc) if pr + rc else 0)
    return round(sum(f1s) / len(f1s), 4) if f1s else 0.0

def accuracy(pairs: list[tuple[str, str]]) -> float | None:
    return round(sum(1 for g, p in pairs if g == p) / len(pairs), 4) if pairs else None

def confusion(pairs: list[tuple[str, str]]) -> dict[str, dict[str, int]]:
    c: dict[str, Counter] = defaultdict(Counter)
    for g, p in pairs: c[g][p] += 1
    return {g: dict(v.most_common()) for g, v in c.items()}

def block(items: list[dict]) -> dict:
    civic = [i for i in items if i["gold"]["primary_category"] != "not_civic"]
    cat = [(i["gold"]["primary_category"], i["pred"]["primary_category"] or "none") for i in items]
    sen_all = [(i["gold"]["sentiment"], i["pred"]["sentiment"] or "uncertain") for i in civic]
    sen = [(g, p) for g, p in sen_all if g != "uncertain"]
    inn = [(i["gold"]["intent"], i["pred"]["intent"] or "other") for i in civic]
    lang = [(i["gold"]["language"], i["pred"]["language"] or "unknown") for i in items]
    rel = [(str(i["gold"]["primary_category"] != "not_civic"), str(bool(i["pred"]["relevant"]))) for i in items]
    loc = [i for i in items if i["gold"].get("locations")]
    loc_hit = sum(1 for i in loc if {l["name"].lower() for l in i["pred"]["locations"] if l.get("entity_id")} & {n.lower() for n in i["gold"]["locations"]})
    return {"n": len(items), "n_civic": len(civic),
            "category_macro_f1": macro_f1(cat, set(config.CATEGORIES)), "category_accuracy": accuracy(cat),
            "sentiment_macro_f1": macro_f1(sen, {"positive", "negative", "neutral", "mixed"}), "sentiment_accuracy": accuracy(sen), "sentiment_n": len(sen),
            "sentiment_macro_f1_strict": macro_f1(sen_all, set(config.SENTIMENTS)),
            "intent_macro_f1": macro_f1(inn, set(config.INTENTS)), "intent_accuracy": accuracy(inn),
            "language_accuracy": accuracy(lang), "relevance_f1": macro_f1(rel, {"True", "False"}),
            "location_recall": round(loc_hit / len(loc), 4) if loc else None, "location_n": len(loc)}

async def reviewer_agreement(days: int = 90) -> dict:
    """Model vs human: of the records people reviewed, how often did they keep each model label? (the production metric)"""
    rows = await db.fetch("""SELECT v.review_status, v.changes, a.primary_category, a.sentiment, a.intent FROM reviews v JOIN analyses a ON a.record_id=v.record_id
                             WHERE v.created_at > now() - ($1 || ' days')::interval""", str(days))
    if not rows: return {"reviews": 0, "days": days}
    fields = {"primary_category": [0, 0], "sentiment": [0, 0], "intent": [0, 0]}
    rel = Counter(r["review_status"] for r in rows)
    for r in rows:
        if r["review_status"] in ("irrelevant", "excluded"): continue
        ch = r["changes"] or {}
        for f, c in fields.items():
            if f in ch and ch[f] != r[f]: c[1] += 1
            else: c[0] += 1
    return {"reviews": len(rows), "days": days, "status_counts": dict(rel),
            "agreement": {f: {"kept": c[0], "changed": c[1], "rate": round(c[0] / (c[0] + c[1]), 4) if c[0] + c[1] else None} for f, c in fields.items()}}

async def run_eval() -> dict:
    rows = await db.fetch("""SELECT r.id, r.lang_hint AS gold, a.language, a.relevant, a.primary_category, a.sentiment, a.intent, a.locations, a.model_versions
                             FROM records r JOIN analyses a ON a.record_id=r.id WHERE r.source_id='synthetic-demo' AND r.lang_hint LIKE '{%'""")
    items = []
    for r in rows:
        g = json.loads(r["gold"]); items.append({"gold": g, "pred": {"language": r["language"], "relevant": r["relevant"], "primary_category": r["primary_category"],
                                                                "sentiment": r["sentiment"], "intent": r["intent"], "locations": r["locations"] or []}})
    by_lang = defaultdict(list)
    for i in items: by_lang[i["gold"]["language"]].append(i)
    rom = [i for i in items if i["gold"].get("romanized")]
    overall = block(items)
    civic = [i for i in items if i["gold"]["primary_category"] != "not_civic"]
    out = {"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(), "n": len(items), "overall": overall,
           "by_language": {k: block(v) for k, v in sorted(by_lang.items())}, "romanized": block(rom) if rom else None,
           "gates": {"category_gate_0_80": overall["category_macro_f1"] >= 0.80, "sentiment_gate_0_75": overall["sentiment_macro_f1"] >= 0.75},
           "confusion_category": confusion([(i["gold"]["primary_category"], i["pred"]["primary_category"] or "none") for i in items]),
           "confusion_sentiment": confusion([(i["gold"]["sentiment"], i["pred"]["sentiment"] or "uncertain") for i in civic]),
           "confusion_intent": confusion([(i["gold"]["intent"], i["pred"]["intent"] or "other") for i in civic]),
           "confusion_language": confusion([(i["gold"]["language"] + ("-rom" if i["gold"].get("romanized") else ""), i["pred"]["language"] or "unknown") for i in items]),
           "reviewer_agreement": await reviewer_agreement(),
           "models": dict(rows[0]["model_versions"]) if rows else {},
           "scoring": "sentiment scored on civic records with a definite gold label (gold 'uncertain' excluded); strict figure keeps all five labels",
           "note": "Synthetic labelled set authored with the demo posts; a Rajkot-sourced, reviewer-labelled set must replace it before any production claim."}
    await db.execute("INSERT INTO evaluations(data) VALUES ($1)", out)
    config.EVAL_DIR.mkdir(exist_ok=True); (config.EVAL_DIR / "latest.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    (config.EVAL_DIR / "REPORT.md").write_text(render_report(out))
    return out

def render_report(out: dict) -> str:
    g = out["gates"]; ov = out["overall"]
    md = [f"# Model evaluation - {out['generated_at'][:16]} UTC", "", out["note"], "", f"Records evaluated: {out['n']}. Models: `{json.dumps(out['models'])}`", "",
          f"Scoring: {out['scoring']}.", "",
          "| Slice | n | Category F1 / acc | Sentiment F1 / acc (n) | Intent F1 / acc | Language acc | Relevance F1 | Location recall |", "|---|---|---|---|---|---|---|---|"]
    def row(name, b):
        return (f"| {name} | {b['n']} | {b['category_macro_f1']} / {b['category_accuracy']} | {b['sentiment_macro_f1']} / {b['sentiment_accuracy']} ({b['sentiment_n']}) | "
                f"{b['intent_macro_f1']} / {b['intent_accuracy']} | {b['language_accuracy']} | {b['relevance_f1']} | {b['location_recall']} ({b['location_n']}) |")
    md.append(row("overall", ov)); md += [row(k, v) for k, v in out["by_language"].items()]
    if out["romanized"]: md.append(row("romanized gu/hi", out["romanized"]))
    md += ["", f"Gate category macro-F1 >= 0.80: **{'PASS' if g['category_gate_0_80'] else 'FAIL'}** ({ov['category_macro_f1']}); "
               f"sentiment macro-F1 >= 0.75: **{'PASS' if g['sentiment_gate_0_75'] else 'FAIL'}** ({ov['sentiment_macro_f1']}; strict five-label figure {ov['sentiment_macro_f1_strict']}).", ""]
    for title, key in (("Category confusion (gold -> predicted)", "confusion_category"), ("Sentiment confusion (civic records)", "confusion_sentiment"),
                       ("Intent confusion (civic records)", "confusion_intent"), ("Language confusion (gold, -rom = romanised)", "confusion_language")):
        md += [f"## {title}", ""] + [f"- {gold}: " + ", ".join(f"{p} {n}" for p, n in d.items()) for gold, d in out[key].items()] + [""]
    ra = out.get("reviewer_agreement") or {}
    md += ["## Reviewer agreement (live workflow)", ""]
    if ra.get("reviews"):
        md.append(f"{ra['reviews']} reviews in the last {ra['days']} days; statuses {ra.get('status_counts')}.")
        md += [f"- {f}: kept {v['kept']}, changed {v['changed']}, agreement {v['rate']}" for f, v in ra["agreement"].items()]
    else: md.append("No reviews recorded yet; agreement is reported once analysts verify records in the dashboard.")
    return "\n".join(md) + "\n"
