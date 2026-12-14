# Data sources

Every upstream AlphaDesk touches, what it is used for, how it is collected, and
whose key it runs on.

Nothing here is legal advice. Where a source's terms matter, the link is the
authority, not this table.

## The rule (2026-09-13)

**The server holds no market-data or news keys.** Every price, headline and
estimate is fetched on a key the signed-in reader connected on
the Account page, under that reader's own agreement with the vendor, and is
served to that reader only. Caches that hold vendor data are keyed by the
reader (and by the vendors they connected), so one reader's entitlement never
answers another's request.

The only sources read without a key are **public government data**: SEC EDGAR
and the US Treasury's yield curve.

Removed on the same date, and not to be reintroduced even as an opt-in:

- **Yahoo Finance via `yfinance`** — an unofficial scrape of the endpoints
  behind Yahoo's own site. It backed charts, quotes, fundamentals, ownership,
  movers and corporate actions.
- **Nasdaq's `api.nasdaq.com` calendar and holdings routes** — undocumented
  endpoints behind Nasdaq's public pages.
- **Keyless CoinGecko and the Coinbase public feed** — crypto now runs on the
  reader's Alpaca key alone (CoinGecko was removed entirely on 2026-10-05).
- **The operator's Alpaca stream, shared Polygon news feed and default model
  key** — every reader brings their own.

## Keyless: public government data

| Source | Used for | Collection | Terms |
|---|---|---|---|
| **SEC EDGAR** | filings and their text, Form 4 insider trades, XBRL financial statements (fundamentals, revenue history), the earnings calendar's release instants (8-K Item 2.02 full-text search), the symbol list (`company_tickers_exchange.json`), company names | official public JSON/HTML endpoints | [SEC access policy](https://www.sec.gov/os/webmaster-faq#developers) |
| **US Treasury** | the Treasury yields movers tile (daily par yield curve, change in basis points) | official public CSV | [Treasury data](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics) |

## On the reader's key

Each panel asks the reader's connected vendors in a fixed order and takes the
first that carries the figure. A vendor that refuses on the reader's plan is
noted, and a panel no connected vendor carries answers HTTP 428 with a prompt
naming the vendors (and plans) that would.

| Vendor | What it can serve | Terms |
|---|---|---|
| **Alpaca** (key + secret) | charts (consolidated SIP bars 15 minutes behind on the free plan, Blue Ocean overnight session), quotes and stock movers that take the overnight venue's latest trade from 8pm to 4am New York, live stock and crypto streams, stock movers, market ETFs, crypto, option chains with implied volatility, and a past session's whole market (each listed symbol's daily bar, read 500 symbols to a request and then recorded) | [Alpaca terms](https://alpaca.markets/terms) |
| **Finnhub** | key statistics, comparison, peers, analyst ratings, earnings history and calendar, company profile; price targets, rating changes, short interest, fund holdings, institutional ownership, estimates on paid plans | [Finnhub terms](https://finnhub.io/terms-of-service) |
| **Polygon** | charts, quotes, dividends and splits, news, a past session's whole market in one request where the plan allows it; currencies and option movers on paid plans | [Polygon terms](https://polygon.io/terms) |
| **Alpha Vantage** | key statistics, analyst ratings and mean target, estimates, earnings calendar, company profile, ETF holdings and sector weights (asked at most once every 1.1 s per key, the free plan's limit) | [Alpha Vantage terms](https://www.alphavantage.co/terms_of_service/) |
| **EODHD** | charts only, and deliberately history: end-of-day bars for the whole world and intraday bars back to 2004, dividends and splits, and one symbol's news. No quote — its REST "real-time" price measured 15 minutes behind the live tape on 2026-12-10, and its intraday REST series stops at the last completed session, so a one-day chart is the newest finished session rather than today. Live prices come from a streaming vendor; this one fills history. | [EODHD terms](https://eodhd.com/terms-and-conditions) |
| **Financial Modeling Prep** | key statistics, peers, grades, targets, ETF holdings, dividends and splits, earnings, economic calendar | [FMP terms](https://site.financialmodelingprep.com/terms-of-service) |
| **News feeds** (Polygon, Finnhub, Alpaca, Marketaux, …) | the reader's news window, merged across the feeds they keyed | each provider's terms |

Data fetched on your key is governed by your agreement with that vendor.
Plans differ in what they allow — personal or commercial use, display to
other people, storage and attribution — so read your plan's terms (linked
above) before using AlphaDesk in a hosted or shared setting. This is not
legal advice.

## SEC EDGAR — free, but with a rule

SEC filing data is US-government public domain. Two conditions apply:

- **A descriptive User-Agent with real contact info is required** on every
  request. AlphaDesk reads `SEC_USER_AGENT`, which you MUST set; the default is
  a placeholder that identifies nobody. Requests without one get throttled or
  blocked.
- SEC asks for **no more than 10 requests/second**. `ingest/edgar.py` self-limits
  well under that.

One detail that bit twice: a submission record's `acceptanceDateTime` is
true UTC for older filings but labels a SAME-DAY filing's New York time as
UTC (measured 2026-09-14). Release clocks are therefore read from the
filing's own index header (ACCEPTANCE-DATETIME, New York time); the
submissions field is used only for filing lists.

## Licence: resolved (2026-08-18)

AlphaDesk previously depended on `openbb-core` / `openbb-sec`, which are
**AGPL-3.0-only**. AGPL §13 extends to software users interact with over a
network — exactly what this is. Both are removed; they existed for one
feature, SEC Form 4 insider trades, which `ingest/insider.py` reads straight
from EDGAR instead.

## Dependency licences

Checked from installed package metadata:

| Package | Licence |
|---|---|
| alpaca-py | Apache-2.0 |
| polygon-api-client | MIT |
| beautifulsoup4 | MIT |
| pandas | BSD-3-Clause |
| fastapi | MIT |
| uvicorn | BSD-3-Clause |
| python-dotenv | BSD-3-Clause |
| cryptography | Apache-2.0 / BSD |
| mcp | MIT |
| pg8000 | BSD-3-Clause |

No AGPL or other copyleft dependency remains, and none may be added.

**Optional AI briefs and semantic search:** The default slim install and Docker
image (`LOCAL_EMBEDDINGS=0`) ship with zero PyTorch/transformers dependencies.
When `ALPHADESK_AI_API_KEY` is configured, AlphaDesk sends only the specific
record you clicked to summarize to your configured OpenAI-compatible provider
over HTTPS (`alphadesk/ai_client.py`, stdlib `urllib`), caching answers in
`ai_cache` per account. Optional local CPU embeddings (`Qwen3-Embedding-0.6B`,
Apache-2.0) remain available when built with `LOCAL_EMBEDDINGS=1` and
`ALPHADESK_SEMANTIC_SEARCH=on`.

**Optional news-search fallback (`alphadesk/providers/webnews.py`):** When
stored feeds have no recent headline for a moving symbol, catalyst lookup falls
back over plain HTTP in order: optional Tavily API (`TAVILY_API_KEY`) → Yahoo
Finance per-symbol RSS → Google News RSS (7-day window, strict ticker/company
relevance filter) → DuckDuckGo news.

## What AlphaDesk stores

In its database (`ALPHADESK_DATA/ledger.db` locally, Postgres on Cloud SQL
in production). **Vendor data is kept only as long as a feature reads it**,
pruned hourly. Removing a key keeps what it fetched unless
`ALPHADESK_PURGE_ON_KEY_REMOVAL` is set, and deleting an account deletes every
row keyed to it.

| Data | Whose | Kept |
|---|---|---|
| Vendor keys, sealed with AES-256-GCM under `ALPHADESK_VAULT_KEY` | the reader | until removed |
| Cached on-demand AI briefs (`ai_cache`, keyed by owner + kind + content hash + model) | the reader | until refreshed or account deleted |
| News stories (headline, summary, url, source, symbols) | the reader | 7 days after publication |
| Full article text (feeds licensed to deliver it) | the reader | 72 hours |
| Headline meaning vectors, for search by meaning | the reader | with their story |
| Company announcements of report dates | the reader | 30 days past the report |
| The earnings forecast log | the reader | 120 days |
| Release-session habits, press-release checks | the reader | 3 days / 24 hours |
| Recorded session closes: every listed symbol's open, high, low, close and volume for each finished session, compressed, one row per session | the reader | kept: a finished session never changes |
| Recorded movers days: each session's option movers list after the close, each finished UTC day of coin bars, and each finished day's finished stock, ETF and coin list per set of filters | the reader | kept |
| End-of-day option chains for the board's stocks (nearest six expiries within 60 days, every contract's quote, volume, open interest and implied volatility, and the stock price at the save), saved after each close; the agent reads a past day with `option_chain(on=...)` | the reader | kept |
| Options flow captured during a session (orders with the side they hit, ask/bid tallies, the stock's minutes), saved as the session goes and restored after a restart | the reader | kept |
| Daily price history answers (plain, fully adjusted, coins) in the kept vendor answers, dates preserved | the reader | as the other kept vendor answers |
| An owner's recent read requests, for prewarming (never the answers) | the owner | 24 hours unused |
| SEC filing metadata, filing text, annual-report sections, 8-K/6-K results releases | public | kept |
| SEC company figures files (companyfacts, compressed; refreshed after 12 hours, the kept copy used when EDGAR is unreachable) and each insider Form 4's parsed trades | public | kept |
| The Treasury's daily par yield curve file (refreshed after an hour, the kept copy used when the Treasury is unreachable) | public | kept |
| Each company's transcript and results-release list (refreshed after an hour, the kept copy used when the vendor fails) | the reader | as the other kept vendor answers |

Quotes, bars and other vendor figures are otherwise held only in short-lived
in-memory caches keyed by reader. There is no analytics, advertising or
tracking data.
