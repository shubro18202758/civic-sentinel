"""An isolated dashboard for browser tests: real application and SQL on the civic_test database, model services faked, seeded with labelled demo
posts plus hostile records. It never touches live data. Run: PYTHONPATH=. .venv/bin/python scripts/serve_ui_test.py [port]"""

from __future__ import annotations

import datetime as dt
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests"))

import conftest as t  # noqa: E402  (sets the environment to the test database before importing the application)
import uvicorn  # noqa: E402

from civic import analytics, config, db, emerging, ingest, nlp, reports, scope  # noqa: E402


async def seed() -> None:
    await t._reset()
    posts = [json.loads(line) for line in (config.DATA_DIR / "demo_posts.jsonl").read_text().splitlines() if line.strip()]
    random.Random(7).shuffle(posts)
    now = dt.datetime.now(dt.timezone.utc)
    items = []
    for i, d in enumerate(posts[:90]):
        items.append({"source_record_id": f"ui-{i}", "url": f"https://example.org/post/{i}", "published_at": (now - dt.timedelta(hours=3 + i * 5)).isoformat(), "text": d["text"]})
    items += [
        {
            "source_record_id": "xss-1",
            "url": "javascript:window.__xss=1",
            "published_at": now.isoformat(),
            "text": 'Pothole on Kalawad Road <img src=x onerror="window.__xss=1"> <script>window.__xss=1</script> please fix',
        },
        {
            "source_record_id": "xss-2",
            "url": "https://example.org/ok",
            "published_at": now.isoformat(),
            "text": 'Garbage near Mavdi Chowk " onmouseover="window.__xss=1" \' ><svg onload=window.__xss=1> please clean',
        },
    ]
    items += [
        {
            "source_record_id": f"burst-{i}",
            "url": "https://example.org/b",
            "published_at": (now - dt.timedelta(hours=2)).isoformat(),
            "text": f"Unique road damage complaint number {i * 41} near Raiya Chowk please fix a{i} b{i} c{i} d{i}",
        }
        for i in range(7)
    ]
    await ingest.insert_items("reddit-public", items)
    await ingest.run_source("synthetic-demo")
    await nlp.analyze_pending(400)
    await nlp.analyze_pending(400)
    with scope.using(scope.Scope(data="live")):
        await emerging.compute_emerging()
        await analytics.run_alerts()
        await analytics.refresh_summaries(7)
        await reports.generate_report("weekly", actor="seed")
    await db.execute("UPDATE sources SET last_run=now(), last_status='ok', last_count=3 WHERE id='reddit-public'")
    await db.close()


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8901
    t.install_fakes()
    t.run(seed())
    t.run(db.close())
    uvicorn.run(t.app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
