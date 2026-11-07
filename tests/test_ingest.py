"""PRD FR-01: a test source can be configured, records are ingested, duplicates are handled, failures are logged and recoverable, and source health is honest."""

from __future__ import annotations

import datetime as dt
import json

import httpx
import pytest
from conftest import add_records, run

from civic import config, db, ingest, nlp

RSS = """<rss version="2.0"><channel><item><guid>g1</guid><title>Rajkot: water cut in ward 5</title><link>https://example.org/a</link><description>RMC notice about the water supply</description><pubDate>Fri, 06 Nov 2026 10:00:00 GMT</pubDate></item>
<item><guid>g2</guid><title>Garbage on Raiya Road</title><link>javascript:alert(1)</link><description>Near the chowk</description></item></channel></rss>"""


def mock(handler):
    ingest.TRANSPORT = httpx.MockTransport(handler)


@pytest.fixture()
def source(admin):
    assert (
        admin.post(
            "/api/sources",
            json={
                "id": "test-feed",
                "name": "Test feed",
                "kind": "news",
                "config": {"type": "rss", "pause_s": 0, "feeds": [{"url": "https://feeds.example.org/a.xml", "name": "A"}, {"url": "https://feeds.example.org/b.xml", "name": "B"}]},
            },
        ).status_code
        == 200
    )
    run(db.execute("UPDATE sources SET enabled=FALSE WHERE id<>'test-feed'"))
    return admin


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch):
    async def public(url):
        return url.startswith(("http://", "https://")) and "169.254" not in url and "127.0.0.1" not in url

    monkeypatch.setattr(ingest, "is_public_url", public)


def test_acceptance_configure_ingest_dedupe_and_recover(source):
    calls = {"n": 0, "fail": True}

    def handler(request):
        calls["n"] += 1
        if "a.xml" in str(request.url) and calls["fail"]:
            return httpx.Response(500)
        return httpx.Response(200, text=RSS if "a.xml" in str(request.url) else "<rss><channel></channel></rss>")

    mock(handler)
    first = run(ingest.run_source("test-feed"))
    assert first["status"] == "partial" and first["inserted"] == 0 and "server error" in first["error"]
    state = run(db.fetchrow("SELECT * FROM source_feed_state WHERE url LIKE '%a.xml'"))
    assert state["consecutive_failures"] == 1 and state["next_allowed_at"] is not None
    run_row = run(db.fetchrow("SELECT status, error, detail FROM source_runs WHERE source_id='test-feed' ORDER BY id DESC LIMIT 1"))
    assert run_row["status"] == "partial" and {f["outcome"] for f in run_row["detail"]["feeds"]} == {"failed", "ok"}
    # Recovery: the cooldown passes and the same items arrive once.
    calls["fail"] = False
    run(db.execute("UPDATE source_feed_state SET next_allowed_at=NULL"))
    second = run(ingest.run_source("test-feed"))
    assert second["status"] == "ok" and second["inserted"] == 2
    assert run(db.fetchval("SELECT consecutive_failures FROM source_feed_state WHERE url LIKE '%a.xml'")) == 0
    third = run(ingest.run_source("test-feed"))
    assert third["inserted"] == 0 and third["duplicates"] == 2
    rows = run(db.fetch("SELECT source_record_id, source_url, published_at, ingested_at, retention_expiry FROM records WHERE source_id='test-feed' ORDER BY id"))
    assert rows[0]["source_url"] == "https://example.org/a" and rows[0]["published_at"].year == 2026 and rows[0]["retention_expiry"] > rows[0]["ingested_at"]
    assert rows[1]["source_url"] is None, "a javascript: link must never be stored"


def test_all_feeds_refused_is_an_error_with_a_cooldown_and_an_alert(source):
    mock(lambda request: httpx.Response(403))
    out = run(ingest.run_source("test-feed"))
    assert out["status"] == "error" and "refused" in out["error"]
    requests = {"n": 0}

    def counting(request):
        requests["n"] += 1
        return httpx.Response(403)

    mock(counting)
    out = run(ingest.run_source("test-feed"))
    assert out["status"] == "cooldown" and requests["n"] == 0, "a refusing endpoint is not hammered"
    alerts = run(_alerts())
    assert any(a["kind"] == "source_failure" and a["metrics"]["source"] == "test-feed" for a in alerts)


async def _alerts():
    from civic import analytics

    await analytics.run_alerts()
    return await analytics.list_alerts("open")


def test_rate_limit_honours_retry_after_and_backs_off(source):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(429, headers={"Retry-After": "120"})

    mock(handler)
    out = run(ingest.run_source("test-feed"))
    assert "rate limited" in out["error"]
    st = run(db.fetchrow("SELECT next_allowed_at, last_status FROM source_feed_state WHERE url LIKE '%a.xml'"))
    assert st["last_status"] == "rate_limited" and st["next_allowed_at"] > dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=10)
    assert len(seen) == 2


def test_transient_errors_are_retried(source, monkeypatch):
    async def no_sleep(_):
        return None

    monkeypatch.setattr(ingest.asyncio, "sleep", no_sleep)
    attempts = {"a": 0}

    def handler(request):
        if "a.xml" in str(request.url):
            attempts["a"] += 1
            if attempts["a"] < 3:
                raise httpx.ConnectTimeout("slow")
        return httpx.Response(200, text=RSS)

    mock(handler)
    out = run(ingest.run_source("test-feed"))
    assert out["status"] == "ok" and attempts["a"] == 3


def test_conditional_get_uses_validators(source):
    seen = []

    def handler(request):
        seen.append(request.headers.get("if-none-match"))
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, text=RSS, headers={"ETag": '"v1"'})

    mock(handler)
    assert run(ingest.run_source("test-feed"))["status"] == "ok"
    out = run(ingest.run_source("test-feed"))
    assert out["status"] == "ok" and {f["outcome"] for f in out["feeds"]} == {"not_modified"}
    assert '"v1"' in seen


def test_source_form_refuses_private_addresses_and_bad_patterns(admin):
    base = {"id": "bad-feed", "name": "x", "kind": "news"}
    for url in ("http://169.254.169.254/latest", "http://127.0.0.1:30003/decide", "file:///etc/passwd", "ftp://x/y"):
        assert admin.post("/api/sources", json=base | {"config": {"type": "rss", "feeds": [{"url": url}]}}).status_code == 422, url
    assert admin.post("/api/sources", json=base | {"config": {"type": "rss", "feeds": [{"url": "https://ok.example.org/f", "must_match": "("}]}}).status_code == 422
    assert admin.post("/api/sources", json=base | {"config": {"type": "folder-import", "dir": "/etc"}}).status_code == 422, "file-reading connectors are not available through the API"
    assert admin.post("/api/sources", json=base | {"id": "reddit-public", "config": {"type": "rss", "feeds": [{"url": "https://ok.example.org/f"}]}}).status_code == 409
    assert admin.put("/api/sources/reddit-public", json={"config": {"type": "rss"}}).status_code == 409


def test_real_is_public_url_blocks_private_ranges(monkeypatch):
    monkeypatch.undo()
    assert not run(_check("http://127.0.0.1/x"))
    assert not run(_check("http://10.1.2.3/x"))
    assert not run(_check("file:///etc/passwd"))


async def _check(u):
    import importlib

    return await importlib.import_module("civic.ingest").is_public_url(u)


def test_per_source_retention_restamps_records(source):
    mock(lambda request: httpx.Response(200, text=RSS))
    run(ingest.run_source("test-feed"))
    assert source.put("/api/sources/test-feed", json={"retention_days": 30}).status_code == 200
    r = run(db.fetchrow("SELECT ingested_at, retention_expiry FROM records WHERE source_id='test-feed' LIMIT 1"))
    assert (r["retention_expiry"] - r["ingested_at"]).days == 30
    assert source.get("/api/admin/retention").json()["per_source"]["test-feed"] == 30
    assert source.put("/api/sources/test-feed", json={"retention_days": 0}).status_code == 422


def test_retention_setting_is_validated_and_respects_source_overrides(source):
    mock(lambda request: httpx.Response(200, text=RSS))
    run(ingest.run_source("test-feed"))
    source.put("/api/sources/test-feed", json={"retention_days": 30})
    assert source.put("/api/admin/retention", json={"days": 0}).status_code == 422
    assert source.put("/api/admin/retention", json={"days": -5}).status_code == 422
    assert source.put("/api/admin/retention", json={"days": 90}).status_code == 200
    r = run(db.fetchrow("SELECT ingested_at, retention_expiry FROM records WHERE source_id='test-feed' LIMIT 1"))
    assert (r["retention_expiry"] - r["ingested_at"]).days == 30


def test_parse_feed_drops_google_news_doubled_headline():
    rss = b"""<rss version="2.0"><channel><item><guid>1</guid><title>Water cut in Rajkot - The Daily</title><description>&lt;a href="x"&gt;Water cut in Rajkot&lt;/a&gt;&amp;nbsp;&lt;font&gt;The Daily&lt;/font&gt;</description></item></channel></rss>"""
    assert ingest.parse_feed(rss)[0]["text"] == "Water cut in Rajkot - The Daily"


def test_rajkot_filter_does_not_pass_other_cities():
    import re

    must = re.compile(ingest.RAJKOT_RE, re.I)
    assert must.search("રાજકોટ મનપા") and must.search("RMC notice") and must.search("Rajkot civic body")
    assert not must.search("સુરત મનપા") and not must.search("Ahmedabad Municipal Corporation") and not must.search("भोपाल नगर निगम")


def test_stored_text_keeps_the_original_except_handles(fresh):
    rid = add_records([{"text": "@somebody the roooad at https://maps.example.org/x is broken!!! please fix"}])[0]
    text = run(db.fetchval("SELECT content_text FROM records WHERE id=$1", rid))
    assert text == "@[user] the roooad at https://maps.example.org/x is broken!!! please fix"
    assert nlp.normalize(text) == "@[user] the roooad at is broken!! please fix".replace("roooad", "rooad")


def test_hashtags_reach_the_gazetteer():
    assert "Kalawad Road" in nlp.expand_hashtags("Too many holes #KalawadRoad")
    assert nlp.expand_hashtags("no tags here") == "no tags here"


def test_upload_csv_with_location_metadata_and_failures(admin):
    csv_bytes = b"id,text,location,date\n1,Water leak near the temple please fix,Mavdi,2026-11-05\n2,,Mavdi,2026-11-05\n1,Water leak near the temple please fix,Mavdi,2026-11-05\n"
    r = admin.post("/api/sources/csv/upload", files={"file": ("complaints.csv", csv_bytes, "text/csv")})
    assert r.status_code == 200 and r.json()["ingested"] == 1 and r.json()["skipped"] == 1 and r.json()["duplicates"] == 1
    run(nlp.analyze_pending(10))
    row = run(db.fetchrow("SELECT a.location_method, r.metadata FROM records r JOIN analyses a ON a.record_id=r.id WHERE r.source_id='csv-import'"))
    assert row["location_method"] == "metadata" and row["metadata"]["location"] == "Mavdi"
    assert admin.post("/api/sources/csv/upload", files={"file": ("x.exe", b"MZ", "application/octet-stream")}).status_code == 422
    assert admin.post("/api/sources/csv/upload", files={"file": ("empty.csv", b"foo,bar\n1,2\n", "text/csv")}).status_code == 422
    assert run(db.fetchval("SELECT count(*) FROM audit_log WHERE action='source.upload'")) == 1


def test_upload_is_size_limited(admin, monkeypatch):
    monkeypatch.setattr(config, "MAX_UPLOAD_MB", 1)
    big = b"text\n" + b"x" * (2 * 1024 * 1024)
    assert admin.post("/api/sources/csv/upload", files={"file": ("big.csv", big, "text/csv")}).status_code == 413


def test_jsonl_upload_survives_bad_lines():
    items, skipped = ingest.parse_upload("a.jsonl", b'{"id":"1","text":"Road broken near the school"}\nnot json\n{"id":"2"}\n')
    assert len(items) == 1 and skipped == 2


def test_bluesky_without_credentials_reports_needs_credentials(fresh):
    mock(lambda request: httpx.Response(403))
    out = run(ingest.run_source("bluesky-public"))
    assert out["status"] == "needs_credentials" and "CIVIC_BSKY_HANDLE" in out["error"]
    assert run(ingest.run_source("bluesky-public"))["status"] == "needs_credentials", "the state does not flap into an alert during the back-off"


def test_bluesky_with_a_session_uses_the_authenticated_endpoint(fresh, monkeypatch):
    monkeypatch.setenv("CIVIC_BSKY_HANDLE", "rmc.example")
    monkeypatch.setenv("CIVIC_BSKY_APP_PASSWORD", "app-pass")
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.path.endswith("createSession"):
            return httpx.Response(200, json={"accessJwt": "tok"})
        assert request.headers["authorization"] == "Bearer tok"
        return httpx.Response(200, json={"posts": [{"uri": "at://did/1", "record": {"text": "Road broken near Rajkot bus stand please fix", "createdAt": "2026-11-06T10:00:00Z"}}]})

    mock(handler)
    out = run(ingest.run_source("bluesky-public"))
    assert out["status"] == "ok" and out["inserted"] == 1 and seen[1].url.host == "bsky.social"


def test_bluesky_expired_credentials_are_a_reported_failure(fresh, monkeypatch):
    monkeypatch.setenv("CIVIC_BSKY_HANDLE", "rmc.example")
    monkeypatch.setenv("CIVIC_BSKY_APP_PASSWORD", "expired")
    mock(lambda request: httpx.Response(401))
    out = run(ingest.run_source("bluesky-public"))
    assert out["status"] == "error" and "sign-in failed" in out["error"]


def test_credentialed_connectors_activate_only_with_credentials(fresh, monkeypatch):
    run(db.execute("UPDATE sources SET enabled=TRUE WHERE id IN ('youtube-comments','x-recent')"))
    out = run(ingest.run_source("youtube-comments"))
    assert out["status"] == "needs_credentials"
    monkeypatch.setenv("CIVIC_YOUTUBE_API_KEY", "k")
    monkeypatch.setenv("CIVIC_X_BEARER_TOKEN", "t")

    def handler(request):
        if "googleapis" in request.url.host:
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "c1",
                            "snippet": {
                                "topLevelComment": {
                                    "snippet": {"videoId": "v1", "publishedAt": "2026-11-06T10:00:00Z", "textOriginal": "Please repair the road near Raiya Chowk", "authorDisplayName": "Some Person"}
                                }
                            },
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"data": [{"id": "9", "text": "@someone Rajkot road is broken please fix", "created_at": "2026-11-06T10:00:00Z"}]})

    mock(handler)
    assert run(ingest.run_source("youtube-comments"))["inserted"] == 1
    assert run(ingest.run_source("x-recent"))["inserted"] == 1
    texts = [r["content_text"] for r in run(db.fetch("SELECT content_text FROM records WHERE source_id IN ('youtube-comments','x-recent')"))]
    assert not any("Some Person" in t or "@someone" in t for t in texts), "no author name or handle is stored"


def test_folder_import_picks_up_and_moves_files(fresh, tmp_path):
    (tmp_path / "export.csv").write_text("id,text,ward\n7,Street light not working near the school,5\n")
    cfg = {"type": "folder-import", "dir": str(tmp_path)}
    run(db.execute("UPDATE sources SET config=$1, enabled=TRUE WHERE id='rmc-export'", cfg))
    out = run(ingest.run_source("rmc-export"))
    assert out["inserted"] == 1 and (tmp_path / "processed" / "export.csv").exists() and not (tmp_path / "export.csv").exists()
    assert run(db.fetchval("SELECT metadata->>'ward' FROM records WHERE source_id='rmc-export'")) == "5"


def test_one_connector_crash_does_not_stop_the_others(fresh, monkeypatch):
    async def boom(cfg, ctx):
        raise RuntimeError("connector bug")

    monkeypatch.setitem(ingest.CONNECTORS, "mastodon", boom)
    mock(lambda request: httpx.Response(200, text="<rss><channel></channel></rss>"))
    results = {r["source"]: r for r in run(ingest.run_all())}
    assert results["mastodon-public"]["status"] == "error" and "connector bug" in results["mastodon-public"]["error"]
    assert "google-news-rss" in results


def test_synthetic_set_is_flagged_and_gold_goes_to_its_own_table(fresh):
    run(ingest.run_source("synthetic-demo"))
    assert run(db.fetchval("SELECT count(*) FROM records WHERE synthetic")) == 240
    assert run(db.fetchval("SELECT count(*) FROM gold_labels WHERE set_name='synthetic'")) == 240
    assert run(db.fetchval("SELECT count(*) FROM records WHERE lang_hint LIKE '{%'")) == 0
    assert json.loads(json.dumps(run(db.fetchval("SELECT labels FROM gold_labels LIMIT 1"))))["primary_category"]


def test_a_recovered_source_closes_its_own_alert(source):
    mock(lambda request: httpx.Response(403))
    run(ingest.run_source("test-feed"))
    assert any(a["kind"] == "source_failure" for a in run(_alerts()))
    run(db.execute("UPDATE source_feed_state SET next_allowed_at=NULL"))
    mock(lambda request: httpx.Response(200, text=RSS))
    assert run(ingest.run_source("test-feed"))["status"] == "ok"
    assert not [a for a in run(_alerts()) if a["kind"] == "source_failure" and a["metrics"].get("source") == "test-feed"]
