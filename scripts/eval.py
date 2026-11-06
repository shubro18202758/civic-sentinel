"""Model evaluation against the labelled synthetic set: macro-F1 per task, per language; PRD 14.1 gates.

The gold labels were authored with the synthetic posts (not Rajkot citizen data), so this measures the pipeline's
behaviour on the contract, not production accuracy. Run: python -m civic eval  -> eval/latest.json, eval/REPORT.md
"""
from __future__ import annotations
import asyncio, datetime as dt, json
from collections import defaultdict
from civic import config, db, nlp

def macro_f1(pairs: list[tuple[str, str]], labels: set[str]) -> float:
    f1s = []
    for l in labels:
        tp = sum(1 for g, p in pairs if g == l and p == l); fp = sum(1 for g, p in pairs if g != l and p == l); fn = sum(1 for g, p in pairs if g == l and p != l)
        if tp + fp + fn == 0: continue
        pr = tp / (tp + fp) if tp + fp else 0; rc = tp / (tp + fn) if tp + fn else 0
        f1s.append(2 * pr * rc / (pr + rc) if pr + rc else 0)
    return round(sum(f1s) / len(f1s), 4) if f1s else 0.0

def block(items: list[dict]) -> dict:
    cat = [(i["gold"]["primary_category"], i["pred"]["primary_category"]) for i in items]
    sen = [(i["gold"]["sentiment"], i["pred"]["sentiment"] or "uncertain") for i in items if i["gold"]["primary_category"] != "not_civic"]
    inn = [(i["gold"]["intent"], i["pred"]["intent"] or "other") for i in items if i["gold"]["primary_category"] != "not_civic"]
    lang_ok = sum(1 for i in items if i["gold"]["language"] == i["pred"]["language"])
    rel = [(str(i["gold"]["primary_category"] != "not_civic"), str(bool(i["pred"]["relevant"]))) for i in items]
    loc = [i for i in items if i["gold"].get("locations")]
    loc_hit = sum(1 for i in loc if {l["name"].lower() for l in i["pred"]["locations"] if l.get("entity_id")} & {n.lower() for n in i["gold"]["locations"]})
    return {"n": len(items), "category_macro_f1": macro_f1(cat, set(config.CATEGORIES)), "sentiment_macro_f1": macro_f1(sen, set(config.SENTIMENTS)),
            "intent_macro_f1": macro_f1(inn, set(config.INTENTS)), "language_accuracy": round(lang_ok / len(items), 4) if items else 0,
            "relevance_f1": macro_f1(rel, {"True", "False"}), "category_accuracy": round(sum(1 for g, p in cat if g == p) / len(cat), 4) if cat else 0,
            "location_recall": round(loc_hit / len(loc), 4) if loc else None, "location_n": len(loc)}

async def run_eval() -> dict:
    rows = await db.fetch("""SELECT r.id, r.lang_hint AS gold, a.language, a.relevant, a.primary_category, a.sentiment, a.intent, a.locations
                             FROM records r JOIN analyses a ON a.record_id=r.id WHERE r.source_id='synthetic-demo' AND r.lang_hint LIKE '{%'""")
    items = []
    for r in rows:
        g = json.loads(r["gold"]); items.append({"gold": g, "pred": {"language": r["language"], "relevant": r["relevant"], "primary_category": r["primary_category"],
                                                                "sentiment": r["sentiment"], "intent": r["intent"], "locations": r["locations"] or []}})
    by_lang = defaultdict(list)
    for i in items: by_lang[i["gold"]["language"]].append(i)
    rom = [i for i in items if i["gold"].get("romanized")]
    overall = block(items)
    conf = defaultdict(lambda: defaultdict(int))
    for i in items: conf[i["gold"]["primary_category"]][i["pred"]["primary_category"]] += 1
    out = {"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(), "n": len(items), "overall": overall,
           "by_language": {k: block(v) for k, v in sorted(by_lang.items())}, "romanized": block(rom) if rom else None,
           "gates": {"category_gate_0_80": overall["category_macro_f1"] >= 0.80, "sentiment_gate_0_75": overall["sentiment_macro_f1"] >= 0.75},
           "confusion_category": {k: dict(v) for k, v in conf.items()},
           "models": (await db.fetchval("SELECT model_versions FROM analyses WHERE record_id=$1", rows[0]["id"])) if rows else {},
           "note": "Synthetic labelled set authored with the demo posts; a Rajkot-sourced, reviewer-labelled set must replace it before any production claim."}
    await db.execute("INSERT INTO evaluations(data) VALUES ($1)", out)
    config.EVAL_DIR.mkdir(exist_ok=True); (config.EVAL_DIR / "latest.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    md = [f"# Model evaluation - {out['generated_at'][:16]} UTC", "", out["note"], "", f"Records evaluated: {out['n']}. Models: `{json.dumps(out['models'])}`", "",
          "| Slice | n | Category macro-F1 | Sentiment macro-F1 | Intent macro-F1 | Language acc | Relevance F1 | Location recall |", "|---|---|---|---|---|---|---|---|"]
    def row(name, b): return f"| {name} | {b['n']} | {b['category_macro_f1']} | {b['sentiment_macro_f1']} | {b['intent_macro_f1']} | {b['language_accuracy']} | {b['relevance_f1']} | {b['location_recall']} ({b['location_n']}) |"
    md.append(row("overall", overall)); md += [row(k, v) for k, v in out["by_language"].items()]
    if out["romanized"]: md.append(row("romanized gu/hi", out["romanized"]))
    md += ["", f"Gate category macro-F1 >= 0.80: **{'PASS' if out['gates']['category_gate_0_80'] else 'FAIL'}**; sentiment macro-F1 >= 0.75: **{'PASS' if out['gates']['sentiment_gate_0_75'] else 'FAIL'}**.", "",
           "## Category confusion (gold -> predicted)", ""]
    for g, d in out["confusion_category"].items(): md.append(f"- {g}: " + ", ".join(f"{p} {n}" for p, n in sorted(d.items(), key=lambda x: -x[1])))
    (config.EVAL_DIR / "REPORT.md").write_text("\n".join(md))
    return out
