"""Failure paths found by the independent review. Each test is one way the system could have lost, leaked or misreported something."""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import time

import httpx
import pytest
from conftest import FAKE_EMBEDDER, FAKE_GENERATOR, Api, add_records, login, run

from civic import analytics, auth, config, db, emerging, geoutil, ingest, nlp, notify, ops, reports, scope, taxonomy

RSS = """<rss version="2.0"><channel><item><guid>g1</guid><title>Rajkot: water cut in ward 5</title><link>https://example.org/a</link><description>RMC notice about the water supply in the city</description></item></channel></rss>"""
POTHOLE = "Terrible pothole on the road near the bus stand, please fix it soon"
DEPT = "Roads & Buildings"


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch):
    async def public(url):
        return url.startswith(("http://", "https://")) and "169.254" not in url and "127.0.0.1" not in url

    monkeypatch.setattr(ingest, "is_public_url", public)
    monkeypatch.setattr(notify, "is_public_url", public)


@pytest.fixture()
def nosleep(monkeypatch):
    async def instant(_seconds):
        return None

    monkeypatch.setattr(ingest.asyncio, "sleep", instant)


def _feed(admin, url: str = "https://feeds.example.org/a.xml") -> None:
    r = admin.post("/api/sources", json={"id": "test-feed", "name": "Test feed", "kind": "news", "config": {"type": "rss", "pause_s": 0, "feeds": [{"url": url, "name": "A"}]}})
    assert r.status_code == 200, r.text
    run(db.execute("UPDATE sources SET enabled=FALSE WHERE id<>'test-feed'"))


def _mock(handler) -> None:
    ingest.TRANSPORT = httpx.MockTransport(handler)


def _ago(**kw) -> str:
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(**kw)).isoformat()


# --- collection ------------------------------------------------------------------------------------------------------
def test_a_login_page_answering_200_is_a_failure_not_an_empty_feed(admin):
    _feed(admin)
    _mock(lambda r: httpx.Response(200, text="<html><body>Please sign in</body></html>"))
    out = run(ingest.run_source("test-feed"))
    assert out["status"] == "error" and "not a feed" in out["error"]


def test_an_empty_feed_is_empty_not_failed(admin):
    _feed(admin)
    _mock(lambda r: httpx.Response(200, text='<rss version="2.0"><channel></channel></rss>'))
    assert run(ingest.run_source("test-feed"))["status"] == "empty"


def test_api_keys_in_feed_addresses_are_never_stored(admin, nosleep):
    _feed(admin, "https://feeds.example.org/a.xml?key=TOPSECRET&x=1")

    def refuse(request):
        raise httpx.ConnectError(f"cannot reach {request.url}")

    _mock(refuse)
    out = run(ingest.run_source("test-feed"))
    state = run(db.fetch("SELECT url, last_error FROM source_feed_state WHERE source_id='test-feed'"))
    runs = run(db.fetch("SELECT error, detail FROM source_runs WHERE source_id='test-feed'"))
    src = run(db.fetchrow("SELECT last_error FROM sources WHERE id='test-feed'"))
    stored = json.dumps([dict(x) for x in state]) + json.dumps([dict(x) for x in runs], default=str) + str(src["last_error"]) + json.dumps(out, default=str)
    assert state and "TOPSECRET" not in stored and "[redacted]" in stored


def test_a_failed_insert_does_not_lose_items_to_a_304(admin, monkeypatch):
    _feed(admin)
    seen = []

    def handler(request):
        seen.append(request.headers.get("if-none-match"))
        return httpx.Response(304) if request.headers.get("if-none-match") == '"v1"' else httpx.Response(200, text=RSS, headers={"ETag": '"v1"'})

    _mock(handler)
    real = ingest.insert_items

    async def broken(*a, **k):
        raise RuntimeError("database went away")

    monkeypatch.setattr(ingest, "insert_items", broken)
    assert run(ingest.run_source("test-feed"))["status"] == "error"
    monkeypatch.setattr(ingest, "insert_items", real)
    assert run(ingest.run_source("test-feed"))["inserted"] == 1 and seen[1] is None, "the validator of a failed run was not remembered"
    run(ingest.run_source("test-feed"))
    assert seen[2] == '"v1"'


def test_folder_import_keeps_the_file_until_its_records_are_stored(fresh, tmp_path, monkeypatch):
    (tmp_path / "export.csv").write_text("id,text\n7,Street light not working near the school\n")
    run(db.execute("UPDATE sources SET config=$1, enabled=TRUE WHERE id='rmc-export'", {"type": "folder-import", "dir": str(tmp_path)}))
    real = ingest.insert_items

    async def broken(*a, **k):
        raise RuntimeError("database went away")

    monkeypatch.setattr(ingest, "insert_items", broken)
    run(ingest.run_source("rmc-export"))
    assert (tmp_path / "export.csv").exists()
    monkeypatch.setattr(ingest, "insert_items", real)
    assert run(ingest.run_source("rmc-export"))["inserted"] == 1 and (tmp_path / "processed" / "export.csv").exists()


def test_a_feed_cannot_redirect_to_a_private_address(admin, nosleep):
    _feed(admin)
    reached = []

    def handler(request):
        if request.url.host == "169.254.169.254":
            reached.append(str(request.url))
            return httpx.Response(200, text=RSS)
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data"})

    _mock(handler)
    out = run(ingest.run_source("test-feed"))
    assert not reached and out["inserted"] == 0 and out["status"] == "error"


def test_post_ids_that_name_an_account_are_stored_hashed(fresh):
    statuses = [
        {
            "uri": "https://mastodon.example/users/alice/statuses/1",
            "url": "https://mastodon.example/@alice/1",
            "content": "<p>Road broken near Rajkot bus stand please fix it soon</p>",
            "created_at": "2026-11-06T10:00:00Z",
        }
    ]
    _mock(lambda r: httpx.Response(200, json=statuses))
    run(db.execute("UPDATE sources SET enabled=TRUE, config=$1 WHERE id='mastodon-public'", {"type": "mastodon", "instances": ["https://mastodon.example"], "tags": ["rajkot"]}))
    assert run(ingest.run_source("mastodon-public"))["inserted"] == 1
    sid = run(db.fetchval("SELECT source_record_id FROM records WHERE source_id='mastodon-public'"))
    assert sid.startswith("h:") and "alice" not in sid
    assert run(ingest.run_source("mastodon-public"))["inserted"] == 0, "the same post is recognised on the next run"


def test_the_account_id_migration_is_safe_to_repeat(fresh):
    run(ingest.insert_items("mastodon-public", [{"source_record_id": "https://mastodon.example/users/bob/statuses/2", "text": "Road broken near Rajkot bus stand please fix"}]))
    run(ingest.insert_items("bluesky-public", [{"source_record_id": "purged:abc", "text": "Road broken near Rajkot railway station please"}]))

    async def migrate():
        async with db.transaction() as c:
            await db._m_hash_account_ids(c)

    run(migrate())
    first = run(db.fetchval("SELECT source_record_id FROM records WHERE source_id='mastodon-public'"))
    assert first == db.anon_id("https://mastodon.example/users/bob/statuses/2")
    assert run(db.fetchval("SELECT source_record_id FROM records WHERE source_id='bluesky-public'")) == "purged:abc"
    run(migrate())
    assert run(db.fetchval("SELECT source_record_id FROM records WHERE source_id='mastodon-public'")) == first


def test_bad_values_in_one_item_do_not_lose_the_batch(fresh):
    items = [
        {"source_record_id": "a\x00b", "text": "Road broken near the bus stand \x00 please fix it", "url": "https://example.org/\x00x", "published_at": 1e30, "lang_hint": "en\x00"},
        {"source_record_id": "b", "text": ["not", "text"]},
        {"source_record_id": "c", "text": "Another broken road near the city bus stand", "published_at": "not a date", "lang_hint": 7},
    ]
    inserted, _ = run(ingest.insert_items("reddit-public", items))
    assert inserted == 2
    assert run(db.fetchval("SELECT count(*) FROM records WHERE content_text LIKE '%' || chr(1) || '%'")) == 0


def test_dates_that_cannot_be_represented_are_unknown_dates():
    assert ingest._ts(1e30) is None and ingest._ts(-1e30) is None and ingest._ts("not a date") is None


def test_upload_takes_only_text_that_is_text():
    data = b'{"id":7,"text":"Street light broken near the school in Mavdi"}\n{"text":5}\n{"text":["x"]}\n[1,2]\nnot json\n'
    items, skipped = ingest.parse_upload("x.jsonl", data)
    assert [i["source_record_id"] for i in items] == ["7"] and skipped == 4


def test_a_failed_upload_finishes_its_run_row(admin, monkeypatch):
    async def broken(*a, **k):
        raise RuntimeError("no")

    monkeypatch.setattr(ingest, "insert_items", broken)
    r = admin.post("/api/sources/csv/upload", files={"file": ("a.csv", b"id,text\n1,Street light is not working near school\n", "text/csv")})
    assert r.status_code == 500 and "no" not in r.json()["detail"].split()
    row = run(db.fetchrow("SELECT status, finished_at FROM source_runs WHERE source_id='csv-import' ORDER BY id DESC LIMIT 1"))
    assert row["status"] == "error" and row["finished_at"]


# --- retention and erasure -------------------------------------------------------------------------------------------
def test_purged_records_keep_no_identifying_key_and_cannot_return(fresh):
    key = "https://reddit.example/u/alice/1"
    rid = add_records([{"text": POTHOLE, "sid": key}])[0]
    run(db.execute("UPDATE records SET retention_expiry = now() - interval '1 day' WHERE id=$1", rid))
    assert run(ingest.purge_expired()) == 1
    row = run(db.fetchrow("SELECT source_record_id, content_text, source_url, metadata FROM records WHERE id=$1", rid))
    assert row["source_record_id"].startswith("purged:") and "alice" not in row["source_record_id"] and row["content_text"] == "[removed]" and row["source_url"] is None
    assert run(ingest.insert_items("reddit-public", [{"source_record_id": key, "text": "The same post, with its words edited after the purge"}])) == (0, 1)
    assert run(db.fetchval("SELECT count(*) FROM analyses WHERE record_id=$1", rid)) == 0


def test_erasure_takes_derived_words_with_it(fresh):
    gone, kept = add_records([{"text": POTHOLE, "sid": "e1"}, {"text": "Garbage is piling up at Raiya chowk for many days now", "sid": "e2"}])
    run(db.execute("INSERT INTO summaries(department,days,text,citations) VALUES ($1,7,'cites it',$2)", DEPT, [gone]))
    run(db.execute("INSERT INTO summaries(department,days,text,priorities) VALUES ($1,7,'priority cites it',$2)", DEPT, [{"title": "t", "evidence_ids": [gone]}]))
    run(db.execute("INSERT INTO summaries(department,days,text,citations) VALUES ('Solid Waste',7,'unrelated',$1)", [kept]))
    run(db.execute("INSERT INTO emerging_topics(fingerprint,kind,title,score,n,evidence_ids) VALUES ('t1','phrase_burst','Words of the post',5,1,$1)", [gone]))
    run(db.execute("INSERT INTO alerts(kind,severity,title,condition,evidence_ids) VALUES ('emerging_topic','low','Words of the post','c',$1)", [gone, kept]))
    md = f"# Report\n\n- A quote from the post [rec:{gone}]\n- Another point [rec:{kept}]"
    run(db.execute("INSERT INTO reports(period,markdown,data) VALUES ('weekly',$1,$2)", md, {"department_sections": {DEPT: "quote"}, "department_evidence": {DEPT: [gone]}, "n": 2}))
    assert run(ingest.erase_records([gone], kind="record", reference=str(gone), reason="request", actor="admin")) == 1
    assert [r["text"] for r in run(db.fetch("SELECT text FROM summaries"))] == ["unrelated"]
    assert run(db.fetchval("SELECT count(*) FROM emerging_topics")) == 0
    alert = run(db.fetchrow("SELECT title, evidence_ids FROM alerts"))
    assert "withheld" in alert["title"] and alert["evidence_ids"] == [kept]
    report = run(db.fetchrow("SELECT markdown, data FROM reports"))
    assert f"rec:{gone}" not in report["markdown"] and f"rec:{kept}" in report["markdown"] and "department_sections" not in report["data"] and report["data"]["n"] == 2


def test_the_deletion_register_keeps_only_a_hash_of_a_link(admin):
    url = "https://example.org/u/alice/post"
    add_records([{"text": POTHOLE, "url": url, "sid": "d1"}])
    assert admin.post("/api/admin/deletions", json={"kind": "url", "reference": url, "reason": "request"}).status_code == 200
    reference = run(db.fetchval("SELECT reference FROM deletion_requests WHERE kind='url'"))
    audit = run(db.fetchval("SELECT target FROM audit_log WHERE action='records.erase'"))
    assert reference.startswith("url-hash:") and "alice" not in reference and "alice" not in audit


def test_audit_verification_covers_the_whole_chain_in_batches(fresh):
    for i in range(7):
        run(db.audit("tester", "test.action", str(i), {"i": i}))
    assert run(db.audit_verify(batch=2))["checked"] >= 7
    victim = run(db.fetchval("SELECT max(id) FROM audit_log"))
    run(db.execute("UPDATE audit_log SET target='edited' WHERE id=$1", victim))
    out = run(db.audit_verify(batch=2))
    assert not out["ok"] and out["broken_at"] == victim


# --- analysis --------------------------------------------------------------------------------------------------------
def test_ward_needs_its_own_word():
    assert nlp.WARD_RE.search("heading toward 15 feet road") is None
    assert nlp.WARD_RE.search("Ward 15 water").group(1) == "15"
    assert nlp.WARD_RE.search("ward no. 7 has no water").group(1) == "7"
    assert nlp.WARD_RE.search("વોર્ડ નં. ૭ માં પાણી નથી").group(1) == "૭"
    assert nlp.WARD_RE.search("ward 150") is None


def test_collapsing_repeats_leaves_numbers_alone():
    out = nlp.normalize("paid 10000 rupees sooooo bad")
    assert "10000" in out and "sooooo" not in out


def test_an_embedder_outage_leaves_the_record_waiting(fresh, monkeypatch):
    async def down(texts, *, priority="bulk"):
        return None

    with monkeypatch.context() as m:
        m.setattr(FAKE_EMBEDDER, "embed", down)
        rid = add_records([{"text": POTHOLE, "sid": "o1"}])[0]
        assert run(db.fetchval("SELECT count(*) FROM analyses WHERE record_id=$1", rid)) == 0
    assert run(nlp.analyze_pending(10)) == 1
    assert run(db.fetchval("SELECT embedding IS NOT NULL FROM analyses WHERE record_id=$1", rid))


def test_gists_missed_in_a_generator_outage_are_filled_in_later(fresh):
    FAKE_GENERATOR.down = True
    rid = add_records([{"text": POTHOLE, "sid": "g1"}])[0]
    before = run(db.fetchrow("SELECT summary_en, raw, primary_category, sentiment FROM analyses WHERE record_id=$1", rid))
    assert before["summary_en"] is None and "extract_error" in before["raw"]
    FAKE_GENERATOR.down = False
    assert run(nlp.repair_extracts()) == 1
    after = run(db.fetchrow("SELECT summary_en, raw, primary_category, sentiment FROM analyses WHERE record_id=$1", rid))
    assert after["summary_en"] and "extract_error" not in after["raw"] and (after["primary_category"], after["sentiment"]) == (before["primary_category"], before["sentiment"])
    assert run(nlp.repair_extracts()) == 0


def test_recluster_gathers_copies_under_the_oldest_record(fresh):
    newest, middle, oldest = add_records(
        [
            {"text": POTHOLE, "sid": "c1", "published_at": _ago(hours=1)},
            {"text": POTHOLE + ".", "sid": "c2", "published_at": _ago(hours=5)},
            {"text": POTHOLE + "!", "sid": "c3", "published_at": _ago(hours=9)},
        ]
    )
    run(db.execute("UPDATE analyses SET dedupe_cluster=record_id, is_duplicate=FALSE"))
    run(nlp.recluster())
    rows = {r["record_id"]: r for r in run(db.fetch("SELECT record_id, dedupe_cluster, is_duplicate FROM analyses"))}
    assert {r["dedupe_cluster"] for r in rows.values()} == {oldest}
    assert not rows[oldest]["is_duplicate"] and rows[newest]["is_duplicate"] and rows[middle]["is_duplicate"]


def test_a_canonical_record_that_joins_another_cluster_takes_its_copies_along(fresh):
    first, one, two = add_records(
        [
            {"text": "Garbage is piling up at Raiya chowk for many days now", "sid": "m1"},
            {"text": POTHOLE, "sid": "m2"},
            {"text": POTHOLE + ".", "sid": "m3"},
        ]
    )
    canon = run(db.fetchval("SELECT dedupe_cluster FROM analyses WHERE record_id=$1", one))  # whichever of the two copies was analysed first
    assert canon == run(db.fetchval("SELECT dedupe_cluster FROM analyses WHERE record_id=$1", two)) and canon != first
    copy = two if canon == one else one
    text = run(db.fetchval("SELECT content_text FROM records WHERE id=$1", first))
    a = run(nlp.classify_text(text))
    vec = run(FAKE_EMBEDDER.embed([nlp.normalize(text)]))[0]
    run(nlp.store_analysis(canon, a, vec, {"prompt": "t"}, None))
    assert run(db.fetchval("SELECT dedupe_cluster FROM analyses WHERE record_id=$1", copy)) == first


def test_search_follows_corrected_labels(fresh):
    rid = add_records([{"text": POTHOLE, "sid": "s1"}])[0]
    assert login("analyst").post(f"/api/records/{rid}/review", json={"review_status": "corrected", "primary_category": "water_supply"}).status_code == 200
    hits = run(nlp.search("pothole road", categories=["water_supply"]))
    assert [h["id"] for h in hits] == [rid] and hits[0]["primary_category"] == "water_supply"
    assert not run(nlp.search("pothole road", categories=["roads_infrastructure"]))


def test_a_corrected_language_counts_everywhere(fresh):
    rid = add_records([{"text": POTHOLE, "sid": "l1"}])[0]
    assert login("analyst").post(f"/api/records/{rid}/review", json={"review_status": "corrected", "language": "gu"}).status_code == 200
    assert run(db.fetchval(f"WITH {scope.EFF} SELECT language FROM eff WHERE id=$1", rid)) == "gu"


# --- alerts ----------------------------------------------------------------------------------------------------------
def _fire(severity: str, n: int = 1) -> list[int]:
    now = dt.datetime.now(dt.timezone.utc)
    fired: list[int] = []
    run(analytics._fire(fired, "volume_spike", severity, "T", "C", now, now, "roads_infrastructure", None, {"n": n}, 0.9, []))
    return fired


def test_a_worsening_condition_reopens_an_acknowledged_alert_and_notifies(fresh):
    aid = _fire("low")[0]
    run(db.execute("UPDATE alerts SET status='acknowledged' WHERE id=$1", aid))
    assert _fire("low") == [] and run(db.fetchval("SELECT status FROM alerts WHERE id=$1", aid)) == "acknowledged"
    assert _fire("high") == [aid]
    row = run(db.fetchrow("SELECT status, severity, notes FROM alerts WHERE id=$1", aid))
    assert row["status"] == "open" and row["severity"] == "high" and "rose" in row["notes"][-1]["note"]


def test_a_dismissed_condition_returns_only_if_much_worse(fresh):
    aid = _fire("medium", n=5)[0]
    run(db.execute("UPDATE alerts SET status='dismissed', updated_at=now() WHERE id=$1", aid))
    assert _fire("medium", n=6) == []
    assert _fire("medium", n=10), "twice the volume breaks the snooze"
    run(db.execute("UPDATE alerts SET status='dismissed', updated_at=now()"))
    assert _fire("high", n=10), "a higher severity breaks the snooze"


def test_a_rise_in_a_large_category_does_not_explain_itself_away():
    assert analytics.others_activity_ratio({0: 30, 1: 12, 2: 12}, {0: 20, 1: 2, 2: 2}, [1, 2]) == 1.0
    assert analytics.others_activity_ratio({0: 42, 1: 12, 2: 12}, {0: 22, 1: 2, 2: 2}, [1, 2]) == 2.0


def test_an_acknowledged_alert_that_no_longer_holds_clears_itself(fresh):
    run(db.execute("INSERT INTO alerts(kind,severity,title,condition,status,last_triggered_at) VALUES ('volume_spike','low','t','c','acknowledged', now()-interval '5 days')"))
    assert run(analytics.clear_stale_alerts()) == 1
    assert run(db.fetchval("SELECT status FROM alerts")) == "cleared"


def test_one_broken_rule_does_not_stop_the_others(fresh, monkeypatch):
    async def broken(*a, **k):
        raise RuntimeError("rule bug")

    monkeypatch.setattr(analytics, "_rule_multi_source", broken)
    out = run(analytics.run_alerts())
    assert out["failed_rules"] == ["multi_source_rise"] and out["new_alerts"] >= 1


def test_operational_detail_in_alerts_is_for_administrators(fresh):
    run(db.execute("UPDATE sources SET last_status='error', last_error='https://internal.example/x failed', last_run=now() WHERE id='reddit-public'"))
    run(analytics.run_alerts())

    def of(user):
        return next(a for a in login(user).get("/api/alerts?kind=source_failure").json() if a["metrics"].get("source") == "reddit-public")

    assert "internal.example" in of("admin")["metrics"]["last_error"]
    assert "last_error" not in of("analyst")["metrics"]


def test_thresholds_must_make_sense(admin):
    for rid, params in (("volume_spike", {"window_hours": 0.5}), ("volume_spike", {"n_min": 0}), ("source_failure", {"feed_failures": 0}), ("locality_repeat", {"min_clusters": 1.5})):
        assert admin.put(f"/api/alert-rules/{rid}", json={"params": params}).status_code == 422, (rid, params)
    assert admin.put("/api/alert-rules/volume_spike", json={"params": {"z_min": 2.5}}).status_code == 200
    assert admin.put("/api/alert-rules/multi_source_rise", json={"params": {"min_ratio": 1.2}}).status_code == 200


# --- delivery --------------------------------------------------------------------------------------------------------
def test_the_most_severe_alerts_get_the_delivery_slots(admin):
    assert admin.put("/api/admin/notifications", json={"enabled": True, "webhook_url": "https://hooks.example.org/secret-token", "min_severity": "low", "max_per_run": 1}).status_code == 200
    sent = []

    def handler(request):
        sent.append(json.loads(request.content)["severity"])
        return httpx.Response(200)

    notify.TRANSPORT = httpx.MockTransport(handler)
    try:
        ids = [run(db.fetchval("INSERT INTO alerts(kind,severity,title,condition) VALUES ('volume_spike',$1,'t','c') RETURNING id", s)) for s in ("low", "medium", "high")]
        assert run(notify.dispatch(ids)) == 1 and sent == ["high"]
        assert run(db.fetchval("SELECT target FROM notifications")) == "hooks.example.org", "the secret in the address is not kept"
    finally:
        notify.TRANSPORT = None


def test_a_webhook_must_be_public_when_saved_and_when_sent(admin, monkeypatch):
    assert admin.put("/api/admin/notifications", json={"enabled": True, "webhook_url": "http://127.0.0.1:9/x"}).status_code == 422
    assert admin.put("/api/admin/notifications", json={"enabled": True, "webhook_url": "https://hooks.example.org/x", "min_severity": "low"}).status_code == 200

    async def now_private(url):
        return False

    monkeypatch.setattr(notify, "is_public_url", now_private)
    aid = run(db.fetchval("INSERT INTO alerts(kind,severity,title,condition) VALUES ('volume_spike','high','t','c') RETURNING id"))
    assert run(notify.dispatch([aid])) == 0
    row = run(db.fetchrow("SELECT status, error FROM notifications"))
    assert row["status"] == "failed" and "refused" in row["error"]


def test_a_delivery_error_does_not_repeat_the_webhook_address():
    request = httpx.Request("POST", "https://hooks.example.org/secret-token")
    assert "secret" not in notify._short_error(httpx.ConnectError("https://hooks.example.org/secret-token failed", request=request))
    assert notify._short_error(httpx.HTTPStatusError("x", request=request, response=httpx.Response(502))) == "HTTP 502"


# --- web interface and access ----------------------------------------------------------------------------------------
def test_an_unexpected_failure_still_gets_json_and_the_security_headers(fresh, monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(analytics, "overview", boom)
    r = login("analyst").get("/api/overview")
    assert r.status_code == 500 and "secret detail" not in r.text
    assert r.json()["request_id"] == r.headers["X-Request-ID"] and r.headers["X-Content-Type-Options"] == "nosniff" and "Content-Security-Policy" in r.headers


def test_anonymous_requests_do_not_fill_the_audit_log(fresh):
    before = run(db.fetchval("SELECT count(*) FROM audit_log"))
    assert Api().post("/api/sources", json={}).status_code == 401
    assert run(db.fetchval("SELECT count(*) FROM audit_log")) == before


def test_a_chunked_body_over_the_limit_is_refused(fresh, monkeypatch):
    monkeypatch.setattr(config, "MAX_UPLOAD_MB", 1)

    async def body():
        yield b'--zz\r\nContent-Disposition: form-data; name="file"; filename="a.csv"\r\nContent-Type: text/csv\r\n\r\n'
        for _ in range(3):
            yield b"x" * (700 * 1024)

    r = login("admin").post("/api/sources/csv/upload", content=body(), headers={"Content-Type": "multipart/form-data; boundary=zz"})
    assert r.status_code == 413 and "larger" in r.json()["detail"]


def test_a_department_loses_a_record_corrected_away_from_it(fresh):
    rid = add_records([{"text": POTHOLE, "sid": "x1"}])[0]
    dept = login("dept_roads")
    assert dept.get(f"/api/records/{rid}").status_code == 200
    assert login("analyst").post(f"/api/records/{rid}/review", json={"review_status": "corrected", "primary_category": "water_supply"}).status_code == 200
    assert dept.get(f"/api/records/{rid}").status_code in (403, 404)
    assert rid not in [x["id"] for x in dept.get("/api/records").json()["items"]]


def test_a_department_user_sees_no_citywide_comparison(fresh):
    assert login("dept_roads").get("/api/reports-comparison").json() == {"items": []}


def test_a_department_user_with_no_department_exports_nothing(fresh):
    add_records([{"text": POTHOLE, "sid": "x2"}])
    run(db.execute("UPDATE users SET department=NULL WHERE username='dept_roads'"))
    dept = login("dept_roads")
    r = dept.get("/api/export/departments.csv")
    assert r.status_code == 200 and "Roads" not in r.text and r.text.strip().count("\n") == 0
    assert dept.get("/api/departments").json() == []


def test_a_bad_password_changes_nothing_else(admin):
    assert admin.put("/api/admin/users/viewer", json={"role": "analyst", "password": "short"}).status_code == 422
    assert run(db.fetchval("SELECT role FROM users WHERE username='viewer'")) == "viewer"


def test_a_record_and_its_export_show_reviewed_places(fresh):
    rid = add_records([{"text": "Terrible pothole on Kalawad Road please fix it soon", "sid": "p1"}])[0]
    an = login("analyst")
    place = next(x for x in an.get(f"/api/records/{rid}").json()["locations"] if x["name"] == "Kalawad Road")
    added = next(e["id"] for e in an.get("/api/gazetteer").json() if e["name"] == "Raiya Road")
    assert an.post(f"/api/records/{rid}/locations", json={"entity_id": place["entity_id"], "action": "reject"}).status_code == 200
    assert an.post(f"/api/records/{rid}/locations", json={"entity_id": added, "action": "add"}).status_code == 200
    names = [x["name"] for x in an.get(f"/api/records/{rid}").json()["locations"]]
    assert "Kalawad Road" not in names and "Raiya Road" in names
    row = next(csv.DictReader(io.StringIO(an.get("/api/export/records.csv").text.lstrip("\ufeff"))))
    assert "Raiya Road" in row["location_entity"] and "Kalawad Road" not in row["location_entity"]


def test_published_demo_passwords_do_not_survive_outside_demo_mode(fresh, monkeypatch):
    monkeypatch.setattr(config, "DEMO_USERS", False)
    run(db.execute("UPDATE users SET password_hash=$1 WHERE username='analyst'", auth.hash_password("a-much-longer-Password-2026")))
    assert run(auth.retire_demo_accounts()) == 4
    disabled = {r["username"] for r in run(db.fetch("SELECT username FROM users WHERE disabled"))}
    assert "admin" in disabled and "analyst" not in disabled
    assert Api().post("/api/auth/login", json={"username": "admin", "password": "admin123"}).status_code in (401, 403)
    assert run(auth.retire_demo_accounts()) == 0


def test_demo_mode_keeps_its_accounts(fresh, monkeypatch):
    monkeypatch.setattr(config, "DEMO_USERS", True)
    assert run(auth.retire_demo_accounts()) == 0


def test_the_sign_in_throttle_forgets_old_addresses(fresh, monkeypatch):
    auth._ip_failures["203.0.113.9"].append(time.monotonic() - auth.IP_WINDOW_S - 1)  # the clock's zero may be recent on a fresh machine
    assert not auth._ip_blocked("203.0.113.9") and "203.0.113.9" not in auth._ip_failures


# --- reports and summaries -------------------------------------------------------------------------------------------
def test_grounding_does_not_accept_a_number_by_stripping_its_zeros():
    assert reports.grounded_numbers("there were 100 reports", {"n": 1})[1] == ["100"]
    assert reports.grounded_numbers("a share of 12.50", {"n": "12.5"})[0]


def test_report_html_cannot_load_or_run_anything():
    md = "# T\n\n![x](http://evil.example/a.png)\n\n[click](javascript:alert(1))\n\n[ok](https://rmc.example/a)\n\n<img src=x onerror=alert(1)>\n\n<script>alert(1)</script>"
    html = reports.render_html(md, "T")
    assert "<img" not in html and "<script" not in html and 'href="javascript' not in html and "Content-Security-Policy" in html
    assert 'href="https://rmc.example/a"' in html
    assert reports.render_pdf(md, "T").startswith(b"%PDF")


def test_excerpts_carry_no_markdown():
    out = reports._plain("[click](javascript:alert(1)) ![img](http://x) | a\nb")
    assert not set(out) & set("[]()!|\n")


def test_a_department_user_with_no_department_sees_only_the_title():
    md = reports.scoped_markdown({"markdown": "# T\n\nCitywide numbers", "data": {}}, {"role": "department_user", "department": None})
    assert "Citywide" not in md and "No department" in md


def test_a_report_for_a_past_period_writes_summaries_of_that_period(fresh):
    add_records([{"text": f"Road number {i} near Mavdi has a broken surface number {i * 13}", "sid": f"r{i}", "published_at": _ago(days=20, hours=i)} for i in range(6)])
    start, end = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=d) for d in (25, 15))
    r = login("muni").post("/api/reports/generate", json={"period": "custom", "date_from": start.date().isoformat(), "date_to": end.date().isoformat()})
    assert r.status_code == 200, r.text
    row = run(db.fetchrow("SELECT window_from, window_to FROM summaries WHERE department=$1 ORDER BY id DESC LIMIT 1", DEPT))
    assert row and abs((row["window_to"] - end).total_seconds()) < 86400 and abs((row["window_from"] - start).total_seconds()) < 86400


def test_the_department_page_does_not_show_a_summary_of_another_period(fresh):
    add_records([{"text": POTHOLE, "sid": "w1"}])
    run(
        db.execute(
            "INSERT INTO summaries(department,days,text,data_scope,window_from,window_to) VALUES ($1,7,'Text about an old period','live',now()-interval '40 days',now()-interval '33 days')", DEPT
        )
    )
    assert "old period" not in json.dumps(login("analyst").get("/api/departments?days=7").json())


def test_summary_evidence_leaves_out_a_rejected_place(fresh):
    rid = add_records([{"text": POTHOLE, "sid": "e1", "location": "Kalawad Road"}])[0]
    window = scope.window_of(7)
    run(analytics.department_summary(DEPT, window, min_n=1, force=True))
    assert "Kalawad Road" in FAKE_GENERATOR.last_user
    assert login("analyst").post(f"/api/records/{rid}/locations", json={"entity_id": run(db.fetchval("SELECT id FROM gazetteer WHERE name='Kalawad Road'")), "action": "reject"}).status_code == 200
    run(analytics.department_summary(DEPT, window, min_n=1, force=True))
    assert "Kalawad Road" not in FAKE_GENERATOR.last_user


# --- emerging topics -------------------------------------------------------------------------------------------------
def test_a_department_sees_a_shared_topic_only_through_its_own_records(fresh):
    road, water = add_records([{"text": POTHOLE, "sid": "t1"}, {"text": "No water supply in our area for three days now", "sid": "t2"}])
    samples = [{"id": road, "text": "road words"}, {"id": water, "text": "water words"}]
    run(
        db.execute(
            "INSERT INTO emerging_topics(fingerprint,kind,title,score,n,categories,evidence_ids,samples) VALUES ('t','phrase_burst','Shared',5,2,$1,$2,$3)",
            ["roads_infrastructure", "water_supply"],
            [road, water],
            samples,
        )
    )
    topics = login("dept_roads").get("/api/emerging").json()
    items = topics["topics"] if isinstance(topics, dict) else topics
    assert len(items) == 1 and items[0]["evidence_ids"] == [road] and [s["id"] for s in items[0]["samples"]] == [road]


def test_a_rejected_place_does_not_name_a_topic_area(fresh):
    rid = add_records([{"text": POTHOLE, "sid": "a1", "location": "Kalawad Road"}])[0]
    assert [a["name"] for a in run(emerging._areas_for([rid]))] == ["Kalawad Road"]
    assert login("analyst").post(f"/api/records/{rid}/locations", json={"entity_id": run(db.fetchval("SELECT id FROM gazetteer WHERE name='Kalawad Road'")), "action": "reject"}).status_code == 200
    assert run(emerging._areas_for([rid])) == []


def test_a_copied_phrase_counts_once(fresh):
    add_records([{"text": POTHOLE + "." * i, "sid": f"q{i}"} for i in range(8)])  # one story eight times: one cluster
    run(emerging.compute_emerging())
    assert not [t for t in run(emerging.list_topics()) if t["kind"] == "phrase_burst"]


# --- operations ------------------------------------------------------------------------------------------------------
def test_a_bad_ward_file_cannot_replace_good_boundaries(fresh):
    square = [[[70.7, 22.2], [70.9, 22.2], [70.9, 22.4], [70.7, 22.4], [70.7, 22.2]]]

    def doc(coords):
        return {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"ward": "1"}, "geometry": {"type": "Polygon", "coordinates": coords}}]}

    run(geoutil.load_wards(doc(square), "good"))
    before = run(db.fetchval("SELECT count(*) FROM ward_boundaries"))
    for bad in ([[[70.7, 22.2], [70.9]]], [], "x", [[["a", "b"], [1, 2], [3, 4], [5, 6]]]):
        with pytest.raises(ValueError):
            run(geoutil.load_wards(doc(bad), "bad"))
    with pytest.raises(ValueError):
        run(geoutil.load_wards({"type": "FeatureCollection", "features": ["not a feature"]}, "bad"))
    assert run(db.fetchval("SELECT count(*) FROM ward_boundaries")) == before == 1
    assert run(db.fetchval("SELECT source FROM ward_boundaries")) == "good"


def test_a_failed_restore_drill_is_recorded(fresh):
    out = run(ops.restore_drill("no-such-backup.sql.gz"))
    stored = run(db.setting("last_restore_drill"))
    assert out["ok"] is False and stored["ok"] is False and stored["at"]


def test_anon_id_is_stable_and_reveals_nothing():
    a = db.anon_id("https://mastodon.example/users/alice/statuses/1")
    assert a == db.anon_id("https://mastodon.example/users/alice/statuses/1") and a.startswith("h:") and "alice" not in a and a != db.anon_id("other")


def test_taxonomy_stays_usable_after_the_suite(fresh):
    assert DEPT in taxonomy.departments()
