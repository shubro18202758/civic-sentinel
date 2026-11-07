"""Model-free unit tests for the deterministic parts added on 2026-11-07: code-mix rule, feed parsing, Telegram preview
parsing, burst scoring, greedy clustering, evaluation metrics and the review-queue rule."""

from __future__ import annotations
import numpy as np
from civic import nlp, ingest, emerging
from scripts.eval import macro_f1, accuracy, confusion, block


def test_english_share_rule():
    assert nlp.english_share("RMC website nu complaint page mobile par server error aape che. 3 browser try karya") >= nlp.CODEMIX_SHARE
    assert nlp.english_share("Ayodhya chowk par roj saanje jam, ek pan traffic police nathi hoto. Kai to karo.") < nlp.CODEMIX_SHARE
    assert nlp.english_share("રાજકોટ મહાનગરપાલિકા") == 0.0
    assert "band" not in nlp.english_vocab() and "nathi" not in nlp.english_vocab()
    # decider said mixed with little English evidence -> stronger of gu/hi from its own distribution
    lang, p, share = nlp.refine_language("latin", "mixed", 0.5, "Ayodhya chowk par roj saanje jam, ek pan traffic police nathi hoto.", {"gu": 0.3, "hi": 0.2, "mixed": 0.5})
    assert lang == "gu" and share is not None
    assert nlp.refine_language("gujarati", "gu", 0.98, "રાજકોટ", {}) == ("gu", 0.98, None)


def test_parse_feed_reddit_atom_strips_usernames():
    atom = b"""<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><id>t3_abc</id><title>Pothole on Kalavad Road</title>
    <link href="https://www.reddit.com/r/rajkot/comments/abc/"/><updated>2026-11-06T10:00:00+00:00</updated>
    <content type="html">&lt;div class="md"&gt;&lt;p&gt;Huge pothole near the mall.&lt;/p&gt;&lt;/div&gt; submitted by /u/someone &lt;a href="x"&gt;[link]&lt;/a&gt; [comments]</content></entry></feed>"""
    items = ingest.parse_feed(atom, lang=None, feed_name="r/rajkot")
    assert len(items) == 1 and items[0]["source_record_id"] == "t3_abc"
    assert "someone" not in items[0]["text"] and "[link]" not in items[0]["text"] and "Huge pothole" in items[0]["text"]
    assert items[0]["published_at"] is not None


def test_parse_feed_must_match_filters_statewide_feed():
    rss = b"""<rss version="2.0"><channel><item><title>Mehsana bus service free</title><description>Not our city</description></item>
    <item><title>Rajkot: water supply cut in ward 5</title><description>RMC notice</description></item></channel></rss>"""
    items = ingest.parse_feed(rss, lang="gu", must_match=ingest.RAJKOT_RE)
    assert [i["text"].split("\n")[0] for i in items] == ["Rajkot: water supply cut in ward 5"]


def test_parse_telegram_preview():
    page = """<div class="tgme_widget_message" data-post="chan/101"><div class="tgme_widget_message_text js-message_text" dir="auto">રાજકોટમાં પાણી કાપ <br/>ward 3</div>
    <a class="tgme_widget_message_date" href="https://t.me/chan/101"><time datetime="2026-11-06T08:00:00+00:00"></time></a></div>
    <div class="tgme_widget_message" data-post="chan/102"><div class="tgme_widget_message_text js-message_text">Surat news only</div></div>"""
    items = ingest.parse_telegram(page, "chan", must_match=ingest.RAJKOT_RE)
    assert len(items) == 1 and items[0]["source_record_id"] == "tg:chan/101" and items[0]["published_at"].startswith("2026-11-06")


def test_burst_score_and_phrase_norm():
    s, exp = emerging.burst_score(observed=6, baseline_count=7, window_hours=48, baseline_days=14)
    assert abs(exp - 1.0) < 1e-9 and s > 3.0
    s0, _ = emerging.burst_score(observed=2, baseline_count=14, window_hours=48, baseline_days=14)
    assert s0 == 0.0
    assert emerging.norm_phrase("  The Kalavad Road, potholes! ") == "kalavad road potholes"
    assert emerging.is_boilerplate("rajkot municipality") and emerging.is_boilerplate("civic body") and emerging.is_boilerplate("nagar nigam")
    assert not emerging.is_boilerplate("150 feet ring road") and not emerging.is_boilerplate("rajkot water supply")


def test_greedy_clusters_single_linkage():
    a = np.array([1.0, 0.0])
    b = np.array([0.95, 0.31])
    c = np.array([0.0, 1.0])
    vecs = np.stack([v / np.linalg.norm(v) for v in (a, b, c)])
    groups = emerging.greedy_clusters(vecs, 0.9)
    assert sorted(map(sorted, groups)) == [[0, 1], [2]]
    assert emerging.greedy_clusters(np.zeros((0, 2)), 0.9) == []


def test_eval_metrics():
    pairs = [("a", "a"), ("a", "b"), ("b", "b"), ("c", "c")]
    assert accuracy(pairs) == 0.75 and 0.7 < macro_f1(pairs) < 0.9
    assert confusion(pairs)["a"] == {"a": 1, "b": 1}
    items = [
        {
            "gold": {"primary_category": "water_supply", "sentiment": "uncertain", "intent": "question", "language": "en", "locations": ["Mavdi"]},
            "pred": {"primary_category": "water_supply", "sentiment": "neutral", "intent": "question", "language": "en", "relevant": True, "locations": [{"name": "Mavdi", "entity_id": "x"}]},
        },
        {
            "gold": {"primary_category": "not_civic", "sentiment": "neutral", "intent": "general", "language": "hi", "locations": []},
            "pred": {"primary_category": "not_civic", "sentiment": None, "intent": None, "language": "hi", "relevant": False, "locations": []},
        },
    ]
    b = block(items)
    assert b["sentiment_n"] == 0 and b["category_accuracy"] == 1.0 and b["location_recall"] == 1.0 and b["language_accuracy"] == 1.0


def test_review_reasons():
    a = {"relevance_p": 0.5, "relevant": True, "categories": [{"category": "water_supply", "p": 0.4}], "sentiment_p": 0.9, "language_p": 0.9, "sarcasm": False, "sentiment": "negative"}
    why = nlp.review_reasons(a)
    assert any("borderline" in w for w in why) and any("category" in w for w in why) and a["raw"]["review_reasons"] == why
    assert nlp.review_reasons({"relevance_p": 0.98, "relevant": True, "categories": [{"category": "x", "p": 0.9}], "sentiment_p": 0.8, "language_p": 0.9}) == []
