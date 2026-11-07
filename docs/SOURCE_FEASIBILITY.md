# Source feasibility assessment (PRD 9.3)

Written for RMC's product owner and IT team, to decide what to procure. Measured on the pilot machine in November 2026. Platform terms change. They were checked on the web in November 2026, from secondary sources where noted, so confirm each against the platform's current documents before relying on it.

## Summary

Keyless public feeds give a steady view of **news about Rajkot**, and very little of what **citizens say first-hand**. Of 200 real records sampled, 77 were civic, and nearly all of those were news or official items. First-person complaints mostly live on X, Instagram and Facebook, which need access RMC must procure. RMC's own complaint export is the cheapest way to close that gap.

## Sources running today

| Source | Access | Historical | Text and link retained | Reliability seen | Civic yield |
|---|---|---|---|---|---|
| Google News RSS (en, gu, hi) | Keyless | Yes: date-window queries reach back months, about 10-50 items per query | Headline and snippet, link to publisher | Steady | High |
| Bing News RSS (en, gu, hi) | Keyless | Limited | Headline and snippet | Steady | High |
| Times of India Rajkot, Indian Express Rajkot, DeshGujarat, TV9 Gujarati | Publisher RSS | Latest items only | Headline and summary | Steady; TV9 had intermittent TLS errors | Medium: the city feeds carry much general news, which the relevance screen removes |
| Reddit public Atom feeds (r/rajkot, r/gujarat, search) | Keyless, with a descriptive User-Agent | About a month through search | Title and text; bylines stripped | Search feeds answer 429 readily; fetched 25 s apart with back-off | Low: mostly personal and local chatter |
| YouTube channel feeds (RMC official, Sandesh, GSTV, Zee 24 Kalak) | Keyless | Latest 15 videos per channel | Title and description | Occasional failures | Low: few items mention Rajkot |
| Telegram public previews (Divya Bhaskar) | Keyless web preview | Latest page | Message text | Steady | Low |
| Mastodon public tags | Keyless | About 40 items per tag | Text | Steady | Very low |

## Sources that need credentials

Connectors for the first three are built and tested against simulated responses shaped from the platforms' documentation, not against the live services, because no credentials exist yet. Bluesky stays enabled and reports `needs_credentials` until a key is set. YouTube comments and X stay disabled until a key is set and an administrator enables the source.

| Source | What it needs | Notes for RMC |
|---|---|---|
| Bluesky search | App password (`CIVIC_BSKY_HANDLE`, `CIVIC_BSKY_APP_PASSWORD`) | The public endpoint answers 403 from this network |
| YouTube comments | Data API v3 key (`CIVIC_YOUTUBE_API_KEY`) | Default quota 10,000 units a day; `commentThreads.list` costs 1 unit per page. Comments on RMC's own channel are the natural start |
| X recent search | Bearer token (`CIVIC_X_BEARER_TOKEN`) | X moved new developers to pay-per-use in 2026. Secondary sources quote about $0.005 per post read and disagree on caps; recent search covers about 7 days. At Rajkot's volume this looks affordable, but confirm on X's own pricing page |
| RMC complaint export | Folder or upload, already working | Needs a data-sharing arrangement. Location and ward columns become source metadata, the best location evidence available |
| Instagram hashtags, Facebook public pages | Meta app review and business verification; Instagram Public Content Access; an Instagram professional account linked to a Facebook Page | No connector built: it depends on Meta's review, and third-party notes describe limits on hashtags per week. Start only if RMC decides it is worth the process |

## The questions PRD 9.3 asks

1. **Which platforms permit the required access?** The table above. All running connectors use endpoints offered publicly; none works around a refusal.
2. **Endpoints, permissions and rate limits?** Listed in `civic/ingest.py`. Reddit's 2023 announcement gave 10 requests a minute without OAuth; in practice its search feeds refuse sooner, so they run 25 s apart with cooldowns.
3. **Is history available?** News: yes, through date-window searches (`python -m civic backfill`). Social: only what the feeds still list. So trend baselines are strong for news and short for social.
4. **May text and URLs be retained or exported?** News feeds offer headlines and snippets; the platform stores what the feed publishes and links to the publisher. Republishing is not a use the platform makes: exports are for internal analysis. **RMC's counsel should confirm terms per source, Reddit's Data API terms in particular.**
5. **Is the volume consistent?** Measured on 7 Nov 2026 once the first collection had settled: 1 to 8 new records per hour across all live sources, about half of them not civic. Analysis capacity (15 civic posts per minute) is far above it. The first run of a source and a history backfill are larger one-off batches.
6. **Can municipal datasets and directories be used?** Technically yes: complaint exports through the folder or upload, ward boundaries as GeoJSON. Both await an arrangement with RMC. The gazetteer's places are from local knowledge: 23 checked against OpenStreetMap, 36 not found there and marked approximate.

## What this means for coverage claims

The platform can honestly claim to read public news and open social feeds about Rajkot. It cannot claim to represent citizens' views or to see most complaints, and every page says so. PRD section 18's critical dependency applies: without access to richer data, emerging-issue detection is validated on news, not on citizen complaints.

## Sources consulted for platform terms

- [YouTube Data API quota costs](https://developers.google.com/youtube/v3/determine_quota_cost)
- [Instagram Public Content Access](https://developers.facebook.com/docs/features-reference/instagram-public-content-access)
- [X API pricing overview, secondary](https://www.postproxy.dev/blog/x-api-pricing-2026/) and [another with differing caps](https://www.upload-post.com/x-api-pricing/)
- [Reddit API access, secondary](https://www.activepieces.com/blog/reddit-api-access-in-2026-how-to-get-started.md)
