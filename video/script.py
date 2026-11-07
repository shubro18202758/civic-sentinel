"""The film's words. `say` is what the voice reads (spelled for pronunciation), `caption` is what is written on screen.
The numbers come from the product's own evaluation and tests; shoot.py checks them against eval/latest.json before filming."""

VOICE, SPEED = "af_heart", 1.04

# id, kind (graphics or product), seconds before the first line, seconds after the last
SCENES = [
    ("open", "graphics", 0.9, 0.5),
    ("how", "graphics", 0.7, 0.5),
    ("overview", "product", 0.9, 0.5),
    ("explorer", "product", 0.9, 0.5),
    ("geo", "product", 0.8, 0.6),
    ("trends", "product", 0.8, 0.6),
    ("alerts", "product", 0.8, 0.5),
    ("departments", "product", 0.8, 0.5),
    ("reports", "product", 0.8, 0.5),
    ("admin", "product", 0.8, 0.5),
    ("evidence", "graphics", 0.6, 0.5),
    ("annotation", "product", 0.5, 0.5),
    ("proof", "graphics", 0.4, 0.5),
    ("close", "graphics", 0.5, 3.2),
]


def lines(n: dict) -> list[dict]:
    """n: figures read from the product."""

    def L(scene, lid, say, caption=None, gap=0.32):
        return {"scene": scene, "id": lid, "say": say, "caption": caption or say, "gap": gap}

    return [
        L(
            "open",
            "o1",
            "Every day, people in Raajkote talk about their city online. A pothole on Kaalaavaad Road. No water in Ward five.",
            "Every day, people in Rajkot talk about their city online. A pothole on Kalawad Road. No water in Ward 5.",
        ),
        L("open", "o2", "They write in Gujarati, Hindi and English, often mixed, across news sites and social platforms."),
        L(
            "open",
            "o3",
            "Civic Sentinel turns that into evidence Raajkote Municipal Corporation can check and act on.",
            "Civic Sentinel turns that into evidence Rajkot Municipal Corporation can check and act on.",
        ),
        L(
            "how",
            "h1",
            "It runs as one pipeline on a single machine, and no post goes to an outside AI service.",
            "It runs as one pipeline on a single machine, and no post goes to an outside AI service.",
        ),
        L("how", "h2", "Connectors collect from news feeds, Reddit, Mastodon, Telegram, YouTube and approved complaint exports, with account handles removed before storage."),
        L("how", "h3", "A decision model screens each post, then answers six questions, from the service involved to sentiment and severity, each with a probability."),
        L("how", "h4", "A second model writes an English gist and finds the places named. Embeddings spot copies and retellings, so one incident counts once."),
        L("overview", "v1", "A municipal administrator signs in and sees the city at a glance.", gap=0.5),
        L(
            "overview",
            "v2",
            f"Every figure shows its window and denominator. Here, {n['posts_words']} posts reduce to {n['reports_words']} independent reports.",
            f"Every figure shows its window and denominator. Here, {n['posts']} posts reduce to {n['reports']} independent reports.",
        ),
        L("overview", "v3", "Sentiment, intent, services and languages sit side by side, with a data table behind each chart."),
        L("overview", "v4", "Department change shows where load is growing, and one reminder stays on every page: online feedback is not a poll."),
        L("explorer", "e1", "The Issue Explorer is where any number can be checked, down to the post behind it."),
        L("explorer", "e2", "Filter by service, language, sentiment or place, or search by meaning: an English query finds Gujarati posts.", gap=0.5),
        L("explorer", "e3", "Open a record. The original words sit beside an English gist, with each label, its confidence, the place and how it was found, and the source link.", gap=0.5),
        L(
            "explorer",
            "e4",
            "When the model is unsure, the record waits for a person, with the reason shown. An analyst's correction counts everywhere at once, the model's answer is kept, and the change is audited.",
        ),
        L("geo", "g1", "Geographic Intelligence places reports on named localities, roads and wards, and shows how each place was identified."),
        L(
            "geo",
            "g2",
            "A post that only says Raajkote stays at city level, and points are locality centres, never a person's position.",
            "A post that only says Rajkot stays at city level, and points are locality centres, never a person's position.",
        ),
        L(
            "trends",
            "t1",
            "Trends compares each service with its own baseline. Emerging-issue detection looks for phrases rising faster than expected, and clusters of posts unlike anything seen before.",
        ),
        L("alerts", "a1", "Those signals feed the Alerts Center, where seven rules watch for spikes, rising negativity, repeated reports from one place, suspicious bursts and failing sources."),
        L("alerts", "a2", "One situation is one alert, however long it lasts, showing its condition, baseline, confidence and the records behind it."),
        L("alerts", "a3", "Analysts acknowledge, resolve or dismiss with a note. Thresholds are configurable, and webhook or email delivery never carries source text."),
        L("departments", "d1", "Each department gets its own view: recurring issues, areas, representative records and uncertain findings."),
        L("departments", "d2", "Its written summary is grounded. A claim without a valid citation is dropped, and with too little evidence it says so."),
        L("departments", "d3", "Sign in as a department user, and only that department's data exists."),
        L("reports", "r1", "Reports run daily, weekly and monthly, or for any period."),
        L("reports", "r2", "Every number in the executive summary must match the statistics, or a rule-based text takes its place."),
        L(
            "reports",
            "r3",
            "They download as PDF with Gujarati intact, as H T M L or Markdown, and every export is audited.",
            "They download as PDF with Gujarati intact, as HTML or Markdown, and every export is audited.",
        ),
        L("admin", "m1", "Administration holds what a public body must answer for: source health feed by feed, and five roles enforced on every route."),
        L("admin", "m2", "Retention with automatic purge, erasure on request, and an audit log that can prove its own integrity."),
        L("admin", "m3", "Nightly backups, with a restore drill that proves they work."),
        L(
            "evidence",
            "k1",
            f"And it measures itself. On held-out real Raajkote records, relevance reaches {n['rel_words']} percent, service category accuracy {n['cat_words']}, and sentiment accuracy {n['sent_words']}.",
            f"And it measures itself. On held-out real Rajkot records, relevance reaches {n['rel']}%, service category accuracy {n['cat']}%, and sentiment accuracy {n['sent']}%.",
        ),
        L("evidence", "k2", "The weak spots are shown too. Gujarati sentiment is lower and rarer categories drag the macro score, so this ships as a human-reviewed pilot."),
        L(
            "annotation",
            "k3",
            "R M C's reviewers can label real records blind here, and the scores update from their work.",
            "RMC's reviewers can label real records blind here, and the scores update from their work.",
        ),
        L(
            "proof",
            "k4",
            f"Behind it: over two hundred automated tests, {n['ui_words']} browser checks, and a load test at one hundred thousand records.",
            f"Behind it: over 200 automated tests, {n['ui']} browser checks, and a load test at 100,000 records.",
        ),
        L(
            "close",
            "c1",
            "What comes next is Raajkote's to give: official ward boundaries, the complaint export, platform credentials, and reviewers' time.",
            "What comes next is Rajkot's to give: official ward boundaries, the complaint export, platform credentials, and reviewers' time.",
        ),
        L("close", "c2", "Civic Sentinel. Hear the city early. Check the evidence. Act with confidence."),
    ]
