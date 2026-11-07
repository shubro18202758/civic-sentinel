"""Measure a change to the decider questions on the labelled sets WITHOUT touching the database: runs the screen and label
questions over the synthetic gold set and the dev half of the real-record silver set and prints the metrics that matter.
The test half of the silver set is deliberately not available here. Usage: python scripts/prompt_lab.py"""

from __future__ import annotations

import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from civic import config, db, nlp  # noqa: E402
from scripts.eval import accuracy, macro_f1  # noqa: E402


async def label(text: str, kind: str) -> dict:
    a = await nlp.classify_text_labels(text, source_kind=kind)
    return a


async def main() -> None:
    silver = [json.loads(line) for line in (config.DATA_DIR / "rajkot_silver.jsonl").read_text().splitlines() if line.strip()]
    keys = {(g["source_id"], g["source_record_id"]): g for g in silver if g["split"] == "dev"}
    rows = await db.fetch("SELECT r.source_id, r.source_record_id, r.content_text, s.kind FROM records r JOIN sources s ON s.id=r.source_id WHERE NOT r.synthetic")
    dev = [(keys[(r["source_id"], r["source_record_id"])], r["content_text"], r["kind"]) for r in rows if (r["source_id"], r["source_record_id"]) in keys]
    syn_rows = await db.fetch("SELECT r.content_text, g.labels FROM records r JOIN gold_labels g ON g.record_id=r.id AND g.set_name='synthetic'")
    syn = [(json.loads(r["labels"]) if isinstance(r["labels"], str) else r["labels"], r["content_text"], "social") for r in syn_rows]
    sem = asyncio.Semaphore(6)

    async def run(item):
        g, text, kind = item
        async with sem:
            return g, text, await label(text, kind)

    for name, data in (("silver-dev", dev), ("synthetic", syn)):
        res = await asyncio.gather(*(run(i) for i in data))
        rel = [(str(g.get("relevant", g["primary_category"] != "not_civic")), str(bool(a["relevant"]))) for g, _, a in res]
        tp = sum(1 for g, _, a in res if g.get("relevant", g["primary_category"] != "not_civic") and a["relevant"])
        fp = sum(1 for g, _, a in res if not g.get("relevant", g["primary_category"] != "not_civic") and a["relevant"])
        fn = sum(1 for g, _, a in res if g.get("relevant", g["primary_category"] != "not_civic") and not a["relevant"])
        both = [(g, t, a) for g, t, a in res if g["primary_category"] != "not_civic" and a["relevant"]]
        sent = [(g["sentiment"], a["sentiment"]) for g, _, a in both if g.get("sentiment") and g["sentiment"] != "uncertain"]
        print(f"== {name} n={len(res)} relevance acc {accuracy(rel)} P {tp / max(1, tp + fp):.3f} R {tp / max(1, tp + fn):.3f} (fp {fp} fn {fn})")
        print(
            f"   category acc {accuracy([(g['primary_category'], a['primary_category']) for g, _, a in both])} sentiment acc {accuracy(sent)} macro-F1 {macro_f1(sent, {'positive', 'negative', 'neutral', 'mixed'})} {Counter(s[1] for s in sent).most_common()}"
        )
        same = [(g, t, a) for g, t, a in both if g["primary_category"] == a["primary_category"] and g.get("issue_type")]
        ctype = [(g, t, a) for g, t, a in both if g.get("content_type")]
        if same:
            print(
                f"   issue type acc {accuracy([(g['issue_type'], a['issue_type'] or 'none') for g, _, a in same])} (n={len(same)}) kind of text acc {accuracy([(g['content_type'], a['content_type'] or 'none') for g, _, a in ctype])} (n={len(ctype)})"
            )
        if "--errors" in sys.argv and same:
            for g, t, a in same:
                if g["issue_type"] != a["issue_type"]:
                    print("   ISS", g["issue_type"], a["issue_type"], "|", t[:90])
            for g, t, a in ctype:
                if g["content_type"] != a["content_type"]:
                    print("   CT ", g["content_type"], a["content_type"], "|", t[:90])
        if "--errors" in sys.argv:
            for g, t, a in res:
                rg = g.get("relevant", g["primary_category"] != "not_civic")
                if rg != bool(a["relevant"]):
                    print("   REL", rg, a["relevant"], round(a["relevance_p"], 2), a["primary_category"], "|", t[:100])
            for g, t, a in both:
                if g.get("sentiment") and g["sentiment"] != a["sentiment"]:
                    print("   SEN", g["sentiment"], a["sentiment"], round(a["sentiment_p"], 2), "|", t[:100])
    await db.close()


if __name__ == "__main__":
    asyncio.run(main())
