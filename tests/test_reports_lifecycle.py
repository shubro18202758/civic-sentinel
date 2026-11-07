"""PRD FR-10 reports; FR-12 and 12.1 retention, deletion and audit; 12.2 security; 8.3 evaluation; FR-03/FR-08 configurable taxonomy; annotation."""

from __future__ import annotations

import datetime as dt

import pytest
from conftest import FAKE_DECIDER, FAKE_GENERATOR, Api, add_records, login, run

from civic import analytics, annotation, config, db, evaluation, geoutil, ingest, nlp, reports, taxonomy
from civic.api import _csv_cell

SECTIONS = [
    "## Executive summary",
    "## Sentiment and intent trends",
    "## Department-wise issue breakdown",
    "## Emerging and recurring concerns",
    "## Geographic findings",
    "## Representative evidence records",
    "## Data coverage and limitations",
    "## Recommended areas for human investigation",
]


def _ago(**kw):
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(**kw)).isoformat()


@pytest.fixture()
def world(fresh):
    ids = add_records(
        [{"text": f"Unique pothole {i * 29} on Kalawad Road please fix number {i}", "published_at": _ago(hours=5 + i), "sid": f"r{i}"} for i in range(6)]
        + [{"text": f"Garbage heap {i * 31} near Mavdi Chowk please clean {i}", "published_at": _ago(hours=9 + i), "sid": f"g{i}"} for i in range(3)]
        + [{"text": "કાલાવડ રોડ પર ગટર ઉભરાય છે, કોઈ આવતું નથી", "published_at": _ago(hours=3), "sid": "gu"}]
    )
    run(analytics.refresh_summaries(7))
    run(analytics.run_alerts())
    return ids


def test_report_has_every_required_section_and_real_numbers(world):
    an = login("analyst")
    r = an.post("/api/reports/generate", json={"period": "weekly"}).json()
    md = r["markdown"]
    for s in SECTIONS:
        assert s in md, s
    assert "not a representative poll" in md and "Investigate" in md and "rec:" in md and "Reddit public feeds" in md
    assert "Denominator: " in md and "Data: live sources only" in md
    stored = an.get(f"/api/reports/{r['id']}").json()
    assert stored["markdown"] == md and "data" not in stored
    assert run(db.fetchval("SELECT count(*) FROM audit_log WHERE action='report.generate'")) == 1


def test_custom_period_and_validation(world):
    an = login("analyst")
    today = dt.date.today()
    r = an.post("/api/reports/generate", json={"date_from": (today - dt.timedelta(days=2)).isoformat(), "date_to": today.isoformat()})
    assert r.status_code == 200 and r.json()["period"] == "custom"
    assert an.post("/api/reports/generate", json={"date_from": "2026-11-07", "date_to": "2026-11-01"}).status_code == 422
    assert an.post("/api/reports/generate", json={"date_from": "garbage"}).status_code == 422
    assert an.post("/api/reports/generate", json={"period": "yearly"}).status_code == 422


def test_report_views_follow_the_role(world):
    rid = login("analyst").post("/api/reports/generate", json={"period": "weekly"}).json()["id"]
    dept = login("dept_roads").get(f"/api/reports/{rid}").json()["markdown"]
    assert "Roads & Buildings" in dept and "Solid Waste Management" not in dept and "Department view" in dept
    viewer = login("viewer").get(f"/api/reports/{rid}").json()["markdown"]
    assert "Source excerpts are available" in viewer and "Unique pothole" not in viewer
    assert "Unique pothole" in login("muni").get(f"/api/reports/{rid}").json()["markdown"]


def test_downloads_in_every_format_with_gujarati(world):
    an = login("analyst")
    rid = an.post("/api/reports/generate", json={"period": "weekly"}).json()["id"]
    md = an.get(f"/api/reports/{rid}/download?format=md")
    assert md.status_code == 200 and "text/markdown" in md.headers["content-type"] and "attachment" in md.headers["content-disposition"]
    html = an.get(f"/api/reports/{rid}/download?format=html")
    assert html.status_code == 200 and "<table" in html.text and "કાલાવડ" in html.text
    pdf = an.get(f"/api/reports/{rid}/download?format=pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF" and len(pdf.content) > 2000
    assert an.get(f"/api/reports/{rid}/download?format=exe").status_code == 422
    assert run(db.fetchval("SELECT count(*) FROM audit_log WHERE action='report.download'")) == 3


def test_html_report_escapes_public_text(fresh):
    html = reports.render_html("A post said <script>alert(1)</script> and <img src=x onerror=alert(2)>", "t")
    assert "<script>alert" not in html and "<img src=x" not in html


def test_generated_prose_with_invented_numbers_is_replaced(world):
    FAKE_GENERATOR.exec_text = "There were 12345 complaints and 77% were negative. Online feedback is not a representative poll."
    r = login("analyst").post("/api/reports/generate", json={"period": "weekly"}).json()
    assert "12345" not in r["markdown"] and "independent civic reports were found" in r["markdown"]


def test_grounded_numbers_accepts_numbers_from_the_statistics():
    assert reports.grounded_numbers("In the last 7 days there were 12 reports, 50% negative.", {"window": "last 7 days", "n": 12, "pct": "50%"})[0]
    ok, bad = reports.grounded_numbers("There were 13 reports", {"n": 12})
    assert not ok and bad == ["13"]


def test_report_survives_a_generator_outage(world):
    FAKE_GENERATOR.down = True
    r = login("analyst").post("/api/reports/generate", json={"period": "weekly"})
    assert r.status_code == 200 and "independent civic reports were found" in r.json()["markdown"]


def test_historical_comparison_lists_stored_reports(world):
    an = login("analyst")
    an.post("/api/reports/generate", json={"period": "daily"})
    an.post("/api/reports/generate", json={"period": "weekly"})
    items = an.get("/api/reports-comparison").json()["items"]
    assert len(items) == 2 and items[0]["relevant_reports"] is not None


def test_exports_are_audited_and_safe(world):
    an = login("analyst")
    for path, marker in (("records.csv", "record_id"), ("alerts.csv", "condition"), ("departments.csv", "department"), ("emerging.csv", "title"), ("corrections.csv", "reviewer")):
        r = an.get(f"/api/export/{path}")
        assert r.status_code == 200 and marker in r.text.splitlines()[0], path
    actions = {r["action"] for r in run(db.fetch("SELECT action FROM audit_log WHERE action LIKE 'export.%'"))}
    assert actions == {"export.records", "export.alerts", "export.departments", "export.emerging", "export.corrections"}
    header = an.get("/api/export/records.csv").text.splitlines()[0]
    for field in (
        "record_id",
        "source_id",
        "source_record_id",
        "source_url",
        "published_at",
        "ingested_at",
        "content_text",
        "language",
        "issue_categories",
        "sentiment",
        "intent",
        "location_entity",
        "location_method",
        "review_status",
        "model_version",
        "evidence_reference",
        "retention_expiry",
    ):
        assert field in header, f"PRD 9.1 field {field} missing"


@pytest.mark.parametrize("cell", ["=SUM(A1)", "+1", "-1", "@cmd", "\tx"])
def test_csv_formula_injection_is_neutralised(cell):
    assert str(_csv_cell(cell)).startswith("'")


def test_csv_export_neutralises_a_malicious_post(fresh):
    add_records([{"text": '=HYPERLINK("http://evil.example","pothole on the road please fix")', "sid": "evil"}])
    text = login("analyst").get("/api/export/records.csv").text
    assert "'=HYPERLINK" in text


def test_retention_purge_removes_text_links_and_derived_data(world):
    rid = world[0]
    run(db.execute("UPDATE records SET retention_expiry = now() - interval '1 day' WHERE id=$1", rid))
    assert run(ingest.purge_expired()) == 1
    r = run(db.fetchrow("SELECT content_text, source_url, deleted_at FROM records WHERE id=$1", rid))
    assert r["content_text"] == "[removed]" and r["source_url"] is None and r["deleted_at"] is not None
    for table in ("analyses", "record_locations", "record_review_state"):
        assert run(db.fetchval(f"SELECT count(*) FROM {table} WHERE record_id=$1", rid)) == 0, table
    assert login("analyst").get(f"/api/records/{rid}").status_code == 404
    reg = run(db.fetchrow("SELECT kind, affected FROM deletion_requests ORDER BY id DESC LIMIT 1"))
    assert reg["kind"] == "retention" and reg["affected"] == 1
    # the feed may still list the item: the stub stops it coming back
    ins, dup = run(
        ingest.insert_items(
            "reddit-public", [{"source_record_id": run(db.fetchval("SELECT source_record_id FROM records WHERE id=$1", rid)), "text": "Completely new wording of the same feed item about the road"}]
        )
    )
    assert ins == 0 and dup == 1


def test_erasure_removes_everything_and_cannot_return(world):
    admin = login("admin")
    rid = run(db.fetchval("SELECT (citations->>0)::bigint FROM summaries WHERE jsonb_array_length(citations) > 0 LIMIT 1"))
    source_record_id = run(db.fetchval("SELECT source_record_id FROM records WHERE id=$1", rid))
    text = run(db.fetchval("SELECT content_text FROM records WHERE id=$1", rid))
    cited = run(db.fetchval("SELECT count(*) FROM summaries WHERE citations @> to_jsonb(ARRAY[$1::bigint])", rid))
    assert cited >= 1
    run(db.execute("UPDATE analyses SET severity=4 WHERE record_id=$1", rid))
    rep = login("analyst").post("/api/reports/generate", json={"period": "weekly"}).json()
    assert f"rec:{rid}" in rep["markdown"]
    assert admin.post("/api/admin/deletions", json={"kind": "record", "reference": "abc", "reason": "x"}).status_code == 422
    assert admin.post("/api/admin/deletions", json={"kind": "record", "reference": str(rid), "reason": " "}).status_code == 422
    assert admin.post("/api/admin/deletions", json={"kind": "record", "reference": str(rid), "reason": "data-subject request 42"}).json()["erased"] == 1
    assert run(db.fetchval("SELECT count(*) FROM records WHERE id=$1", rid)) == 0
    assert run(db.fetchval("SELECT count(*) FROM summaries WHERE citations @> to_jsonb(ARRAY[$1::bigint])", rid)) == 0
    assert run(db.fetchval("SELECT count(*) FROM alerts WHERE evidence_ids @> to_jsonb(ARRAY[$1::bigint])", rid)) == 0
    assert f"rec:{rid}" not in run(db.fetchval("SELECT markdown FROM reports WHERE id=$1", rep["id"]))
    assert run(ingest.insert_items("reddit-public", [{"source_record_id": source_record_id, "text": text}])) == (0, 1)
    assert run(ingest.insert_items("reddit-public", [{"source_record_id": "other-id", "text": text}])) == (0, 1), "same content under a new id"
    reg = admin.get("/api/admin/deletions").json()[0]
    assert reg["kind"] == "record" and reg["reason"] == "data-subject request 42" and reg["requested_by"] == "admin"


def test_erase_by_url_and_by_source(fresh):
    admin = login("admin")
    add_records([{"text": "A pothole on the road by a url", "url": "https://example.org/to-erase", "sid": "u1"}, {"text": "Second post about garbage here", "sid": "u2"}])
    assert admin.post("/api/admin/deletions", json={"kind": "url", "reference": "https://example.org/to-erase", "reason": "takedown"}).json()["erased"] == 1
    assert admin.post("/api/admin/deletions", json={"kind": "source", "reference": "reddit-public", "reason": "terms"}).status_code == 422
    assert admin.post("/api/admin/deletions", json={"kind": "source", "reference": "reddit-public", "confirm": "reddit-public", "reason": "terms changed"}).json()["erased"] == 1
    assert run(db.fetchval("SELECT count(*) FROM records WHERE source_id='reddit-public'")) == 0


def test_audit_chain_detects_edits_and_removals(fresh):
    admin = login("admin")
    admin.put("/api/admin/retention", json={"days": 100})
    assert admin.get("/api/admin/audit/verify").json()["ok"] is True
    target = run(db.fetchval("SELECT id FROM audit_log ORDER BY id DESC OFFSET 2 LIMIT 1"))
    original = run(db.fetchval("SELECT action FROM audit_log WHERE id=$1", target))
    run(db.execute("UPDATE audit_log SET action='tampered' WHERE id=$1", target))
    v = admin.get("/api/admin/audit/verify").json()
    assert v["ok"] is False and v["broken_at"] == target and "edited" in v["reason"]
    run(db.execute("UPDATE audit_log SET action=$2 WHERE id=$1", target, original))
    assert admin.get("/api/admin/audit/verify").json()["ok"] is True
    run(db.execute("DELETE FROM audit_log WHERE id=$1", target))
    assert "removed" in admin.get("/api/admin/audit/verify").json()["reason"]


def test_audit_filters_and_export(fresh):
    admin = login("admin")
    admin.put("/api/admin/retention", json={"days": 100})
    rows = admin.get("/api/admin/audit?action=retention&actor=admin").json()
    assert rows and all("retention" in r["action"] for r in rows)
    assert admin.get("/api/admin/audit?since=2099-01-01").json() == []
    assert "entry_hash" in admin.get("/api/admin/audit.csv").text.splitlines()[0]


def test_security_headers_and_oversize_request(fresh, monkeypatch):
    r = Api().get("/api/meta")
    assert (
        r.headers["x-content-type-options"] == "nosniff"
        and r.headers["x-frame-options"] == "DENY"
        and r.headers["referrer-policy"] == "no-referrer"
        and "script-src 'self'" in r.headers["content-security-policy"]
    )
    assert "unsafe-inline" not in r.headers["content-security-policy"].split("script-src")[1].split(";")[0]
    monkeypatch.setattr(config, "MAX_UPLOAD_MB", 1)
    assert Api().post("/api/auth/login", content=b"x" * (2 * 1024 * 1024), headers={"content-type": "application/json"}).status_code == 413


def test_filters_resist_sql_injection(fresh):
    an = login("analyst")
    add_records([{"text": "A pothole on the road please fix", "sid": "z"}])
    assert an.get("/api/records", params={"q": "'; DROP TABLE records; --"}).json()["total"] == 0
    assert an.get("/api/records", params={"category": "x' OR '1'='1"}).json()["total"] == 0
    assert an.get("/api/records", params={"sort": "id; DROP TABLE records"}).status_code == 200
    assert an.get("/api/records").json()["total"] == 1


def test_scope_defaults_to_live_and_labels_synthetic(fresh):
    add_records([{"text": "A real pothole on the road please fix", "sid": "live1"}])
    add_records([{"text": "A demo garbage post please clean", "sid": "syn1"}], source="synthetic-demo", synthetic=True)
    an = login("analyst")
    assert an.get("/api/overview?days=7").json()["totals"]["relevant"] == 1
    assert an.get("/api/overview?days=7&data=all").json()["totals"]["synthetic"] == 1
    assert an.get("/api/overview?days=7&data=synthetic").json()["totals"]["relevant"] == 1
    assert an.get("/api/records").json()["total"] == 1
    assert an.get("/api/records?data=all").json()["total"] == 2


def test_date_range_filters(fresh):
    an = login("analyst")
    add_records([{"text": "Old pothole on the road please fix", "published_at": "2026-01-15T10:00:00+05:30", "sid": "o"}, {"text": "New garbage pile near here please clean", "sid": "n"}])
    assert an.get("/api/records?date_from=2026-01-01&date_to=2026-01-31").json()["total"] == 1
    assert an.get("/api/overview?date_from=2026-01-01&date_to=2026-01-31").json()["totals"]["relevant"] == 1
    assert an.get("/api/records?date_from=bad").status_code == 422


def test_reliability_counts_failures_without_losing_records(fresh):
    from civic import metrics

    FAKE_DECIDER.down = True
    ids = add_records([{"text": "A pothole on the road please fix", "sid": "down"}])
    assert run(db.fetchval("SELECT kind FROM analysis_failures WHERE record_id=$1", ids[0])) == "infrastructure"
    assert run(db.fetchval("SELECT count(*) FROM analyses")) == 0
    FAKE_DECIDER.down = False
    assert run(nlp.analyze_pending(10)) == 1
    assert run(db.fetchval("SELECT count(*) FROM analysis_failures")) == 0
    assert run(metrics.reliability())["success_rate"] == 1.0


def test_a_bad_record_is_retried_then_set_aside(fresh, monkeypatch):
    add_records([{"text": "A fine pothole report on the road", "sid": "fine"}])
    ins, _ = run(ingest.insert_items("reddit-public", [{"source_record_id": "bad", "text": "A record that always breaks the pipeline"}]))
    assert ins == 1
    original = nlp.classify_text

    async def flaky(text, **kw):
        if "always breaks" in text:
            raise RuntimeError("boom")
        return await original(text, **kw)

    monkeypatch.setattr(nlp, "classify_text", flaky)
    for _ in range(nlp.MAX_ANALYSIS_ATTEMPTS):
        assert run(nlp.analyze_pending(10)) == 0
    assert run(db.fetchval("SELECT given_up FROM analysis_failures")) is True
    assert run(nlp.analyze_pending(10)) == 0
    assert run(db.fetchval("SELECT count(*) FROM records r LEFT JOIN analyses a ON a.record_id=r.id WHERE a.record_id IS NULL")) == 1


def test_low_language_confidence_becomes_unknown(fresh, monkeypatch):
    real = FAKE_DECIDER.decide

    async def shaky(state, questions, **kw):
        out = await real(state, questions, **kw)
        if "language" in out:
            out["language"] = {"value": "en", "probability": 0.2, "distribution": {"en": 0.2}}
        return out

    monkeypatch.setattr(FAKE_DECIDER, "decide", shaky)
    a = run(nlp.classify_text("some short text about the road"))
    assert a["language"] == "unknown" and a["raw"]["language_low_confidence_guess"] == "en"


# --- taxonomy ---------------------------------------------------------------------------------------------------------
def test_taxonomy_validation():
    good = {"categories": {"a_cat": "A", "not_civic": "No"}, "issue_types": {"a_cat": {"x_y": "X"}}, "departments": {"Dept": ["a_cat"]}}
    assert taxonomy.validate(good)["departments"] == {"Dept": ["a_cat"]}
    for bad, msg in [
        ({"categories": {"a_cat": "A"}, "departments": {"D": ["a_cat"]}}, "at least two"),
        ({"categories": {"a_cat": "A", "b_cat": "B"}, "departments": {"D": ["a_cat", "b_cat"]}}, "not_civic"),
        ({"categories": {"Bad Id": "A", "not_civic": "N"}, "departments": {"D": ["Bad Id"]}}, "lowercase"),
        ({"categories": {"a_cat": "", "not_civic": "N"}, "departments": {"D": ["a_cat"]}}, "description"),
        (good | {"departments": {"D": ["nope"]}}, "unknown category"),
        (good | {"departments": {"D": []}}, "unmapped"),
        (good | {"departments": {"D": ["a_cat", "not_civic"]}}, "cannot own"),
        (good | {"issue_types": {"nope": {"x": "y"}}}, "unknown category"),
    ]:
        with pytest.raises(ValueError, match=msg):
            taxonomy.validate(bad)


def test_department_mapping_changes_take_effect_and_new_labels_go_stale(fresh):
    admin = login("admin")
    add_records([{"text": "A pothole on the road please fix", "sid": "t1"}])
    doc = admin.get("/api/taxonomy").json()
    new = {"categories": doc["categories"], "issue_types": doc["issue_types"], "departments": {"City Engineer": [c for c in doc["categories"] if c != "not_civic"]}}
    assert admin.put("/api/admin/taxonomy", json=new).status_code == 200
    assert [d["department"] for d in admin.get("/api/departments?days=7").json()] == ["City Engineer"]
    assert admin.get("/api/health").json()["stale_analyses"] == 0, "re-mapping departments does not need re-labelling"
    renamed = new | {
        "categories": doc["categories"] | {"heritage": "Heritage sites and monuments"},
        "departments": {"City Engineer": [c for c in doc["categories"] if c != "not_civic"] + ["heritage"]},
    }
    assert admin.put("/api/admin/taxonomy", json=renamed).json()["label_hash"]
    assert "heritage" in nlp.label_questions()["primary_category"]["options"]
    assert admin.get("/api/health").json()["stale_analyses"] == 1
    assert admin.put("/api/admin/taxonomy", json={"categories": {}}).status_code == 422
    assert admin.delete("/api/admin/taxonomy").status_code == 200
    assert not nlp.prompt_version().count("+")
    run(taxonomy.refresh(force=True))


# --- annotation -------------------------------------------------------------------------------------------------------
def test_annotation_is_blind_and_scores_the_model(fresh):
    add_records([{"text": f"Unique pothole {i * 3} on the road please fix", "sid": f"a{i}"} for i in range(12)])
    an = login("analyst")
    assert an.post("/api/annotation/sets", json={"name": "Bad Name!", "size": 12}).status_code == 422
    assert an.post("/api/annotation/sets", json={"name": "synthetic", "size": 12}).status_code == 422
    assert an.post("/api/annotation/sets", json={"name": "pilot-1", "size": 5}).status_code == 422
    made = an.post("/api/annotation/sets", json={"name": "pilot-1", "size": 12})
    assert made.status_code == 200 and made.json()["tasks"] == 12
    task = an.get("/api/annotation/sets/pilot-1/next").json()["task"]
    assert set(task) == {"record_id", "position", "content_text", "source_id", "source_url", "published_at"}, "no model answer reaches the annotator"
    rid = task["record_id"]
    assert an.post(f"/api/annotation/sets/pilot-1/{rid}", json={"labels": {"relevant": True, "language": "en"}}).status_code == 422
    assert (
        an.post(
            f"/api/annotation/sets/pilot-1/{rid}",
            json={"labels": {"relevant": True, "language": "en", "primary_category": "roads_infrastructure", "sentiment": "negative", "intent": "complaint", "issue_type": "blocked_drain"}},
        ).status_code
        == 422
    )
    good = {
        "relevant": True,
        "language": "en",
        "primary_category": "roads_infrastructure",
        "sentiment": "negative",
        "intent": "complaint",
        "issue_type": "pothole",
        "content_type": "first_person_report",
    }
    assert an.post(f"/api/annotation/sets/pilot-1/{rid}", json={"labels": good}).status_code == 200
    assert an.post("/api/annotation/sets/pilot-1/99999", json={"labels": good}).status_code == 404
    assert an.get("/api/annotation/sets/pilot-1/next").json()["task"]["record_id"] != rid
    run(annotation.submit("pilot-1", rid, "second-reviewer", good))
    rep = an.get("/api/annotation/sets/pilot-1/report").json()
    assert rep["double_labelled"] == 1 and rep["model_vs_gold"]["overall"]["category_accuracy"] == 1.0
    assert rep["agreement"]["analyst / second-reviewer"]["records"] == 1
    assert an.get("/api/annotation/sets").json()[0]["labelled"] == 1


def test_cohen_kappa():
    assert evaluation.cohen_kappa([("a", "a"), ("b", "b"), ("a", "a"), ("b", "b")]) == 1.0
    assert evaluation.cohen_kappa([("a", "b"), ("b", "a")]) == -1.0
    assert evaluation.cohen_kappa([]) is None


# --- evaluation ---------------------------------------------------------------------------------------------------------
def test_eval_end_to_end_on_a_small_set(fresh, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "EVAL_DIR", tmp_path)
    ids = add_records(
        [
            {"text": "Big pothole on Kalawad Road please fix", "sid": "e1"},
            {"text": "Cricket match in the stadium tonight", "sid": "e2"},
            {"text": "Thanks for good garbage cleaning in Mavdi", "sid": "e3"},
        ],
        source="synthetic-demo",
        synthetic=True,
    )
    golds = [
        {
            "language": "en",
            "romanized": False,
            "primary_category": "roads_infrastructure",
            "categories": ["roads_infrastructure"],
            "intent": "complaint",
            "sentiment": "negative",
            "locations": ["Kalawad Road"],
            "notes": "none",
        },
        {"language": "en", "romanized": False, "primary_category": "not_civic", "categories": [], "intent": "general", "sentiment": "neutral", "locations": [], "notes": "none"},
        {
            "language": "en",
            "romanized": False,
            "primary_category": "waste_management",
            "categories": ["waste_management"],
            "intent": "appreciation",
            "sentiment": "positive",
            "locations": ["Mavdi"],
            "notes": "sarcasm",
        },
    ]
    for i, g in zip(ids, golds):
        run(db.execute("INSERT INTO gold_labels(record_id,set_name,annotator,labels) VALUES ($1,'synthetic','authored',$2)", i, g))
    out = run(evaluation.run_eval())
    assert out["n"] == 3 and out["overall"]["location_recall"] == 1.0 and "sarcasm" in out["by_content_type"]
    assert "Restricted to a human-reviewed pilot" in out["deployment_status"]
    report = (tmp_path / "REPORT.md").read_text()
    assert "By content type" in report and "Deployment status" in report
    assert login("analyst").get("/api/eval").json()["n"] == 3


# --- wards ------------------------------------------------------------------------------------------------------------
def _square(lon, lat, d=0.01):
    return {"type": "Polygon", "coordinates": [[[lon - d, lat - d], [lon + d, lat - d], [lon + d, lat + d], [lon - d, lat + d], [lon - d, lat - d]]]}


def test_point_in_polygon_handles_holes_and_multipolygons():
    sq = _square(70.0, 22.0)
    assert geoutil.point_in_geometry(70.0, 22.0, sq) and not geoutil.point_in_geometry(71.0, 22.0, sq)
    holed = {"type": "Polygon", "coordinates": [sq["coordinates"][0], _square(70.0, 22.0, 0.002)["coordinates"][0]]}
    assert not geoutil.point_in_geometry(70.0, 22.0, holed) and geoutil.point_in_geometry(70.005, 22.0, holed)
    multi = {"type": "MultiPolygon", "coordinates": [sq["coordinates"], _square(71.0, 23.0)["coordinates"]]}
    assert geoutil.point_in_geometry(71.0, 23.0, multi)
    assert geoutil.ward_number({"name": "Ward No. 7"}) == 7 and geoutil.ward_number({"x": 1}) is None


def test_ward_upload_assigns_places_and_reaches_the_map(fresh):
    import json

    admin = login("admin")
    place = run(db.fetchrow("SELECT id, name, lat, lon FROM gazetteer WHERE name='Kalawad Road'"))
    doc = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "properties": {"ward_no": 8}, "geometry": _square(place["lon"], place["lat"])}, {"type": "Feature", "properties": {}, "geometry": _square(1, 1)}],
    }
    r = admin.post("/api/admin/wards", files={"file": ("wards.geojson", json.dumps(doc).encode(), "application/json")})
    assert r.status_code == 200 and r.json()["wards"] == 1 and r.json()["features_skipped"] == 1 and r.json()["places_assigned"] >= 1
    assert run(db.fetchval("SELECT ward FROM gazetteer WHERE id=$1", place["id"])) == "8"
    add_records([{"text": "A pothole on Kalawad Road please fix", "sid": "w"}])
    g = admin.get("/api/geo?days=7").json()
    assert g["ward_boundaries"][0]["ward_id"] == "ward-08"
    assert {w["ward_id"]: w for w in g["wards"]}["ward-08"]["count"] == 1
    assert admin.post("/api/admin/wards", files={"file": ("x.json", b"not json", "application/json")}).status_code == 422
    assert admin.post("/api/admin/wards", files={"file": ("x.json", b'{"type":"Point"}', "application/json")}).status_code == 422


def test_city_only_posts_are_not_called_located(fresh):
    add_records(
        [
            {"text": "Rajkot has a pothole problem on every road please fix", "sid": "c1"},
            {"text": "A pothole on Kalawad Road please fix it", "sid": "c2"},
            {"text": "A pothole somewhere on the road near my house", "sid": "c3"},
        ]
    )
    g = login("analyst").get("/api/geo?days=7").json()["coverage"]
    assert g == {"total": 3, "located": 1, "city_only": 1, "unlocated": 1, "pct": 33.3}


def test_kpis_compute_on_real_tables(world):
    k = login("muni").get("/api/admin/kpis").json()
    assert k["evidence_traceability"]["audited"] >= 1 and k["evidence_traceability"]["rate"] == 1.0
    assert k["freshness"]["records"] == 10 and k["adoption"]["active_users"] >= 1 and k["reliability"]["success_rate"] == 1.0
    assert isinstance(k["source_health"], list)
    assert login("admin").get("/api/metrics").text.count("civic_uptime_seconds") >= 1
