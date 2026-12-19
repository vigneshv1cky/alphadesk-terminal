"""News ingestion — poll each reader's own feeds, merge, persist.

No model touches a story: nothing is labelled, scored or summarised. A feed
that fails is logged and remembered (feed_problem) so the Account page can say
why, and the window keeps what it already has.
"""

import functools
import inspect
import logging
import math
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from alphadesk.config import NEWS_OLDER_PAGE_DAYS as OLDER_PAGE_DAYS
from alphadesk.config import SYMBOL_NEWS_LOOKBACK_DAYS as SYMBOL_LOOKBACK_DAYS
from alphadesk.ledger import store

log = logging.getLogger("alphadesk.news")

_BATCH = 30               # articles per enrichment call — fewer calls, less overhead
_seen_ids: set[str] = set()
_SEEN_CAP = 100_000       # bound memory in a 24/7 process; clearing only risks
                          # re-fetching an old article, absorbed by enrichment_cache

@functools.lru_cache(maxsize=32)
def _user_news_provider(user_id: str, created_at: str, provider_name: str, sealed: str):
    """One reader's feed instance from their sealed vault config — the same
    LRU-on-created_at pattern as the per-user LLM path: replacing the key
    builds a fresh instance, the old one ages out."""
    from alphadesk.ledger import vault
    from alphadesk.providers import registry
    cfg = vault.decrypt(sealed)
    return registry.build(
        "news", provider_name,
        api_key=cfg.get("api_key") or None,
        api_secret=cfg.get("api_secret") or None,
    )


# One fetched batch per (reader, feed), remembered briefly. The normal
# cadence (NEWS_REFRESH_MINUTES, 20 min) always misses this memo — it exists
# so a hot loop, an extra scheduler or a misconfigured refresh cannot ride a
# Aligned below NEWS_REFRESH_MINUTES (2 min = 120s) so a poll cycle never
# collides with its own memo and skips a full cycle (2026-12-18). Free
# Alpha Vantage allows only 25 req/day so it keeps a 1h per-provider floor.
NEWS_USER_FETCH_TTL_S = float(os.environ.get("NEWS_USER_FETCH_TTL_S", "90"))
_PROVIDER_MIN_TTL_S: dict[str, float] = {"alphavantage": 3600.0}
_USER_FETCH_MEMO_MAX = 256
_user_fetch_memo: dict[tuple[str, str], tuple[float, list[dict]]] = {}
_user_fetch_lock = threading.Lock()


def _memoized_user_fetch(user_id: str, provider_name: str, provider,
                         since: datetime, limit: int) -> tuple[list[dict], bool]:
    """fetch_articles for one reader's feed, behind the TTL memo.
    Returns (articles, fetched_live) — the caller stamps last_used only for
    a call that actually reached the provider."""
    key = (user_id, provider_name)
    now = time.monotonic()
    ttl = max(NEWS_USER_FETCH_TTL_S, _PROVIDER_MIN_TTL_S.get(provider_name, 0.0))
    with _user_fetch_lock:
        hit = _user_fetch_memo.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1], False
    batch = fetch_articles(since, limit, provider=provider, owner=user_id)
    with _user_fetch_lock:
        if len(_user_fetch_memo) >= _USER_FETCH_MEMO_MAX:
            live = {k: v for k, v in _user_fetch_memo.items()
                    if now - v[0] < max(NEWS_USER_FETCH_TTL_S, _PROVIDER_MIN_TTL_S.get(k[1], 0.0))}
            _user_fetch_memo.clear()
            _user_fetch_memo.update(live if len(live) < _USER_FETCH_MEMO_MAX else {})
        _user_fetch_memo[key] = (now, batch)
    return batch, True


# ── US-listed tags only (2026-11-23) ──────────────────────────────────────
#
# Alpaca's feed has carried fiscal.ai alone since about 19 November 2026
# (Benzinga's last stored story is from the 15th), and fiscal.ai covers
# markets worldwide, tagging each story with its own exchange's code: Maybank
# as 1155 (Bursa Malaysia), SoftBank as 9984, Siemens as SIE, Mercedes-Benz as
# MBG. Measured over 600 stored stories that day: 397 carried only US-listed
# tickers, 9 a mix, and 194 none at all. A code no US exchange lists names no
# chart, quote or filing here, so a tag that is not a US listing is dropped,
# and a story left with no tag is not stored — the rule that already drops a
# story arriving with no ticker (providers/news.alpaca_article). The owner's
# call: "leave out stories with no US ticker".
#
# THE LIST IS THE SEC's tickers, the coin pairs, AND the funds the reader's
# broker lists (the SEC file leaves out most exchange-traded funds: QQQ, TLT,
# VOO), loaded under that reader an hour at a time. Until the broker listing
# is in, nothing is dropped: cutting SPY off a story is worse than keeping a
# foreign code. NOT CAUGHT: a foreign code that is also a US ticker (an
# exchange elsewhere may reuse "T" or "M"); nothing in the record tells them
# apart.

#: A loaded broker listing is read again after this long; a failed one sooner.
LISTING_KEEP_S = 3600.0
LISTING_RETRY_S = 600.0
#: Below this many symbols the list is taken as not loaded.
UNIVERSE_MIN = 5000
_listing_state = {"at": float("-inf"), "ok": False}
_listing_lock = threading.Lock()


def _listing_loaded(user_id: str) -> bool:
    """Whether the symbol list holds the broker's funds, loading them under
    `user_id` when due. Never raises."""
    import time
    from alphadesk.config import register_equity_listing, universe_size
    with _listing_lock:
        wait = LISTING_KEEP_S if _listing_state["ok"] else LISTING_RETRY_S
        if time.monotonic() - _listing_state["at"] < wait:
            return _listing_state["ok"] and universe_size() >= UNIVERSE_MIN
        _listing_state["at"] = time.monotonic()
    ok = False
    try:
        from alphadesk.identity import reset_request_user, set_request_user
        from alphadesk.providers import get_prices
        token = set_request_user(user_id)
        try:
            listing = get_prices().get("asset_listing")
        finally:
            reset_request_user(token)
        if listing:
            register_equity_listing(listing)
            ok = True
    except Exception as exc:
        log.info("news: broker listing unavailable, tags kept as sent (%s)", exc)
    with _listing_lock:
        _listing_state["ok"] = ok
    return ok and universe_size() >= UNIVERSE_MIN


def us_listed_only(rows: list[dict], user_id: str) -> list[dict]:
    """`rows` with every tag that is not a US listing (or a coin pair) removed,
    and the rows left with none dropped. Unchanged when the list is not
    loaded. Pure given the list."""
    if not rows or not _listing_loaded(user_id):
        return rows
    from alphadesk.config import in_universe
    out = []
    for r in rows:
        tags = [t for t in (r.get("tickers") or []) if t and in_universe(str(t))]
        # A US ticker on a story about ANOTHER company with the same code is
        # dropped too (2026-11-26): see newsquery.tag_is_named.
        tags = [t for t in tags if _names_tag(str(t), r)]
        if tags:
            out.append(r if len(tags) == len(r.get("tickers") or []) else {**r, "tickers": tags})
    return out


def _aliases_for(symbol: str) -> tuple[str, ...]:
    from alphadesk.config import _ALIASES
    return tuple(k for k, syms in _ALIASES.items() if symbol in syms)


# PUBLISHERS WHOSE TAGS ARE CHECKED AGAINST THE STORY (2026-11-26). fiscal.ai
# (Alpaca's feed since ~2026-11-19) tags a company by its HOME-MARKET code, so
# Centrica landed under CNA and Amplifon under AMP. Measured on 806 of its live
# stories: 136 of 804 tags dropped, nearly all of them another company. NOT
# applied to every feed: Polygon and FMP tag companies an article names only in
# its BODY, and the same check cut 36% of their tags, almost all correct.
CHECKED_SOURCES = frozenset({"fiscal.ai"})


def _names_tag(symbol: str, row: dict) -> bool:
    """Keep the tag unless the story plainly names some other company: True
    where the story names it, it cannot be judged, or its publisher is not
    one whose tags are checked."""
    if (row.get("source") or "").strip().lower() not in CHECKED_SOURCES:
        return True
    from alphadesk.config import company_name
    from alphadesk.newsquery import tag_is_named
    return tag_is_named(symbol, company_name(symbol), row.get("title"), row.get("summary"),
                        _aliases_for(symbol)) is not False


def _save(rows: list[dict], user_id: str, owner: str | None = None) -> list[dict]:
    """Store `rows` for the reader, US-listed tags only; returns what was kept."""
    rows = us_listed_only(rows, user_id)
    if rows:
        store.save_articles(rows, owner=owner if owner is not None else user_id)
    return rows


def news_owner(user_id: str | None) -> str:
    """Whose window a reader sees: their own, always (2026-09-13 — the
    server's shared feed is gone). An anonymous caller owns nothing and
    sees an empty window. The single place that decision is made."""
    return user_id or "\x00anonymous"


def _title_dedupe_key(a: dict) -> str:
    """Normalized headline key for cross-wire dedupe (e.g. the exact same press
    release arriving on both TradingView and direct GlobeNewswire/PRN RSS with
    different URLs). Only matches non-trivial headlines (>= 28 chars). Pure."""
    raw = re.sub(r"[^a-z0-9]+", " ", (a.get("title") or "").lower()).strip()
    if len(raw) < 28:
        return ""
    return raw[:90]


def _merge_feeds(batches: list[list[dict]]) -> list[dict]:
    """Concatenate several feeds' articles, dropping the SAME STORY told
    twice: provider ids never collide, so dedupe by URL (query stripped) AND
    by normalized headline across wires. First feed wins, so provider order is
    a preference, not just a set."""
    kept: dict[str, dict] = {}
    kept_title: dict[str, dict] = {}
    merged: list[dict] = []
    for batch in batches:
        for a in batch:
            u = store.article_url_key(a.get("url"))
            if u and u in kept:
                # The same story from a second feed: one article, both feeds.
                first = kept[u]
                first["feeds"] = sorted(set(first.get("feeds") or []) | set(a.get("feeds") or []))
                continue
            tk = _title_dedupe_key(a)
            if tk and tk in kept_title:
                first = kept_title[tk]
                first["feeds"] = sorted(set(first.get("feeds") or []) | set(a.get("feeds") or []))
                if a.get("tickers"):
                    first["tickers"] = sorted(set(first.get("tickers") or []) | set(a.get("tickers") or []))
                continue
            a = {**a, "feeds": sorted(set(a.get("feeds") or []))}
            if u:
                kept[u] = a
            if tk:
                kept_title[tk] = a
            merged.append(a)
    return merged


# WHAT EACH FEED LAST SAID (2026-10-03). A rejected key made the poll fail
# quietly every five minutes for half a day while the news window read "no
# news" — nothing on the page said why. The last failure per reader and feed is
# kept so the Account page can say it, and cleared by the next good answer.
_feed_errors: dict[tuple[str, str], str] = {}


_REFUSAL = re.compile(r"\b(401|403)\b|unauthori[sz]ed|not authori[sz]ed|authorization required|forbidden"
                      r"|unknown api key|invalid api key|invalid key|api key (is )?(missing|invalid)", re.I)


def _refused(text: str) -> bool:
    """Whether a vendor's error text is a REFUSAL of the credentials. The
    status code does not survive the providers' re-wrap of the vendor's
    exception, so the wording is read too (Alpaca answers "request is not
    authorized", Polygon "Unknown API Key", a gateway "401 Authorization
    Required"). Matched without regard to case, and a number only as a word."""
    return bool(_REFUSAL.search(text or ""))


def has_feed_problem(user_id: str) -> bool:
    """Whether any of this reader's feeds failed its last ask."""
    return any(owner == user_id for owner, _ in list(_feed_errors))


def feed_problem(user_id: str, provider_name: str) -> str | None:
    """Why this feed last failed, in words, or None when its last ask worked."""
    msg = _feed_errors.get((user_id, provider_name))
    if not msg:
        return None
    if _refused(msg):
        return "the vendor rejected this key — replace it with a current key and secret"
    return msg.strip().splitlines()[0][:160]


def check_news_key(provider_name: str, api_key: str, api_secret: str | None) -> str | None:
    """Try a freshly typed news key once and say if the vendor REFUSES it
    (401 or 403). Any other trouble — a timeout, an outage, a vendor with no
    cheap test — never blocks a save: only a refusal is certain."""
    from alphadesk.providers import ProviderError, registry
    if os.environ.get("ALPHADESK_SKIP_KEY_CHECK", "").strip() == "1":
        return None                                   # offline, or a test: save without trying
    try:
        provider = registry.build("news", provider_name, api_key=api_key, api_secret=api_secret or None)
        provider.fetch(datetime.now(timezone.utc) - timedelta(hours=6), limit=1)
    except ProviderError as exc:
        if _refused(str(exc)):
            return f"{provider_name} rejected that key and secret — check them and try again"
    except Exception as exc:                          # noqa: BLE001 — never block a save on our own trouble
        log.debug("news key check for %s: %s", provider_name, exc)
    return None


def fetch_articles(since: datetime, limit: int = 200, provider=None,
                   owner: str = "") -> list[dict]:
    """Ticker-tagged articles since `since`, NEWEST first, from `provider`
    — one of the reader's own feeds; no provider, no articles.

    Returns the dict shape the rest of the pipeline stores. A provider failure
    is logged and yields an empty list: a dead feed must leave the terminal
    showing the articles it already has, never an error page.
    """
    from alphadesk.providers import ProviderError
    if provider is None:
        return []                                  # no server feed: a user's own key fetches
    name = getattr(provider, "name", "")
    try:
        articles = provider.fetch(since, limit=limit)
        _feed_errors.pop((owner, name), None)
    except ProviderError as exc:
        log.warning("news provider unavailable: %s", exc)
        _feed_errors[(owner, name)] = str(exc)
        return []
    except Exception as exc:                      # a broken plugin is not fatal
        log.error("news provider raised unexpectedly: %s", exc)
        return []

    out: list[dict] = []
    for a in articles:
        # Dedupe across polls, PER OWNER — the same story may legitimately
        # land once in the shared feed and once in a reader's own. The window
        # overlaps by design, so without this every cycle would re-scan the
        # same articles (enrichment_cache absorbs the LLM cost either way).
        seen_key = f"{owner}:{a.id}"
        if not a.id or seen_key in _seen_ids:
            continue
        if len(_seen_ids) >= _SEEN_CAP:
            _seen_ids.clear()
        _seen_ids.add(seen_key)
        out.append({
            "id": a.id, "title": a.title, "summary": a.summary,
            "source": a.source, "url": a.url,
            "published_at": a.published_at, "tickers": a.symbols,
            "image_url": a.image_url, "author": a.author, "body": a.body,
        })
    return out


#: The coins whose stories the poll asks the feed for BY NAME, beside the newest
#: of everything. Crypto stories are a small share of the feed, so the newest
#: 200 across all of it held few (2026-10-05: coin news panels were empty).
#: Alpaca's news writes a coin as BTCUSD.
CRYPTO_NEWS_SYMBOLS = ("BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD", "DOGEUSD", "ADAUSD", "LINKUSD", "AVAXUSD",
                       "DOTUSD", "LTCUSD", "BCHUSD", "UNIUSD", "AAVEUSD", "SHIBUSD", "PEPEUSD")
CRYPTO_NEWS_LIMIT = 60


def reads_symbol(provider) -> bool:
    """Whether a feed can be asked for ONE symbol's own stories, backwards
    from a page edge.

    DECLARED, NOT SNIFFED (2026-12-07). A signature says which parameters a
    feed ACCEPTS; it cannot say what they mean. Finnhub takes `symbols` and
    `until` and answers a symbol alone over a date range, but its other half
    is a firehose with no date filter, so it reads one symbol and cannot page
    backwards — one parameter sniff answered both questions the same way and
    would have been wrong about one of them. A provider that declares nothing
    is judged by its signature, exactly as before, so no existing plugin
    changes behaviour."""
    declared = getattr(provider, "READS_SYMBOL", None)
    if declared is not None:
        return bool(declared)
    params = inspect.signature(provider.fetch).parameters
    return "symbols" in params and "until" in params


def pages_back(provider) -> bool:
    """Whether a feed's `until` really walks BACKWARDS (a page of older news,
    a day of backfill). See reads_symbol. """
    declared = getattr(provider, "PAGES_BACK", None)
    if declared is not None:
        return bool(declared)
    return "until" in inspect.signature(provider.fetch).parameters


def reads_crypto(provider) -> bool:
    """Whether a feed can be asked by symbol for COINS as well as stocks.

    Alpaca's news endpoint answers coin pairs; Finnhub's company endpoint is
    an equity lookup and would answer nothing for BTC-USD while spending a
    request per coin on every poll."""
    declared = getattr(provider, "READS_CRYPTO", None)
    if declared is not None:
        return bool(declared)
    return "symbols" in inspect.signature(provider.fetch).parameters


class _BySymbols:
    """A news provider asked for a fixed set of symbols, so the ordinary
    fetch path (dedupe, shaping) can be reused for them."""

    def __init__(self, inner, symbols) -> None:
        self._inner, self._symbols = inner, list(symbols)
        self.name = getattr(inner, "name", "")

    def fetch(self, since, limit: int = 200):
        return self._inner.fetch(since, limit=limit, symbols=self._symbols)


def crypto_batch(provider, since: datetime, owner: str) -> list[dict]:
    """The feed's stories tagged with the main coins, or none when the feed
    cannot be asked by symbol or the request fails. Never raises."""
    try:
        if not reads_crypto(provider):
            return []
        return fetch_articles(since, limit=CRYPTO_NEWS_LIMIT, provider=_BySymbols(provider, CRYPTO_NEWS_SYMBOLS),
                              owner=f"{owner}:crypto")
    except Exception as exc:
        log.debug("crypto news fetch: %s", exc)
        return []


def feed_rows(user_id: str) -> list[dict]:
    """The reader's news FEEDS: every row stored on the news seam except the
    page reader's switch, which is kept beside them and fetches no feed
    (providers/webnews.PAGE_READER)."""
    from alphadesk.providers.webnews import PAGE_READER
    return [r for r in store.get_user_keys(user_id, "news") if r["provider"] != PAGE_READER]


def poll_user(user_id: str, since: datetime, limit: int | None = None) -> int:
    """One reader's feed cycle: their vaulted news key fetches and their rows
    are owned by them. Nothing is labelled or summarised — no model runs here
    or anywhere else (2026-09-17). Capped harder than the shared feed
    (NEWS_USER_LIMIT): this runs unattended for every active keyed reader.

    Any failure is that reader's alone — logged, zero returned, the loop
    moves on to the next reader."""
    from alphadesk.config import NEWS_USER_LIMIT
    rows = feed_rows(user_id)
    if not rows:
        return 0
    batches: list[list[dict]] = []
    served: list[str] = []
    for row in rows:
        try:
            provider = _user_news_provider(user_id, row["created_at"], row["provider"], row["config"])
        except Exception as exc:
            log.warning("user %s %s news key cannot build its provider: %s",
                        user_id[:8], row["provider"], exc)
            continue
        if not getattr(provider, "MARKET_WIDE", True):
            continue
        batch, live = _memoized_user_fetch(user_id, row["provider"], provider,
                                           since, limit or NEWS_USER_LIMIT)
        batch = [{**a, "feeds": [row["provider"]]} for a in batch]
        batch += [{**a, "feeds": [row["provider"]]} for a in crypto_batch(provider, since, user_id)]
        if batch and live:
            served.append(row["provider"])
        batches.append(batch)
    articles = _save(_merge_feeds(batches), user_id)
    if not articles:
        return 0
    try:
        from alphadesk.ingest import earnings_announcements
        earnings_announcements.record_from_articles(user_id, articles)
    except Exception as exc:                          # the window never waits on the calendar
        log.debug("announcement parse failed for %s: %s", user_id[:8], exc)
    for name in served:
        store.touch_user_key_provider(user_id, "news", name)
    if served and articles:
        bump_stream_seq(user_id)
    return len(articles)


# ── real-time delivery (2026-09-15) ───────────────────────────────────────

# How many streamed stories each reader has received this process. The tab's
# live connection watches its reader's count and tells the page to reread the
# list when it moves; the page never parses a story off the socket.
_stream_seq: dict[str, int] = {}
_stream_seq_lock = threading.Lock()


STREAM_TEXT_RETRY_S = 120.0


def _refill_text(user_id: str, article_id: str) -> None:
    try:
        # Background stream retries ask Alpaca only, never a publisher's page:
        # page reading runs only when someone opens that story.
        story = full_story(user_id, article_id, read_page=False)
    except Exception as exc:
        log.debug("text refill for %s: %s", article_id, exc)
        return
    if story and story.get("body"):
        with _stream_seq_lock:
            _stream_seq[user_id] = _stream_seq.get(user_id, 0) + 1


def stream_seq(owner: str) -> int:
    with _stream_seq_lock:
        return _stream_seq.get(owner, 0)


def bump_stream_seq(owner: str) -> int:
    """Notify open SSE tabs for `owner` that new stories landed in the store."""
    with _stream_seq_lock:
        nxt = _stream_seq.get(owner, 0) + 1
        _stream_seq[owner] = nxt
        return nxt


def ingest_streamed(user_id: str, article) -> bool:
    """One story from the reader's real-time feed (an Article): stored as
    theirs, parsed for earnings announcements, and counted so their open tabs
    reread the list.

    The connection is held for every active reader now, tab or no tab
    (ingest/stream.py), so this is the ordinary path for an Alpaca key rather
    than the lucky one. The poll (NEWS_REFRESH_MINUTES, five) stays the
    backstop for what the socket missed while it was down, and for the feeds
    with no stream at all; a story both deliver is one row (save_articles
    dedupes by id and URL). False when the story carried nothing to store."""
    rows = fetch_articles_from([article], owner=user_id)
    if not rows:
        return False
    rows = _save([{**r, "feeds": ["alpaca"]} for r in rows], user_id)
    if not rows:
        return False
    if not rows[0].get("body"):
        # A story can stream before Benzinga attaches its text (one did at
        # 18:56 UTC on 2026-09-15, and the feed had no text for it minutes
        # later either): asked for again once, a little later.
        timer = threading.Timer(STREAM_TEXT_RETRY_S, _refill_text, args=(user_id, rows[0]["id"]))
        timer.daemon = True
        timer.start()
    with _stream_seq_lock:
        _stream_seq[user_id] = _stream_seq.get(user_id, 0) + 1
    try:
        from alphadesk.ingest import earnings_announcements
        earnings_announcements.record_from_articles(user_id, rows)
    except Exception as exc:                          # the window never waits on the calendar
        log.debug("announcement parse failed for %s: %s", user_id[:8], exc)
    return True


def fetch_articles_from(articles, owner: str) -> list[dict]:
    """Articles already in hand (a stream's) in the stored dict shape, with
    the same per-owner dedupe the poll uses."""
    out: list[dict] = []
    for a in articles:
        seen_key = f"{owner}:{a.id}"
        if not a.id or seen_key in _seen_ids:
            continue
        if len(_seen_ids) >= _SEEN_CAP:
            _seen_ids.clear()
        _seen_ids.add(seen_key)
        out.append({
            "id": a.id, "title": a.title, "summary": a.summary,
            "source": a.source, "url": a.url,
            "published_at": a.published_at, "tickers": a.symbols,
            "image_url": a.image_url, "author": a.author, "body": a.body,
        })
    return out


# ── older stories (2026-09-15) ─────────────────────────────────────────────

# How far back one page of older news may reach at the vendor (30 days when
# a longer keep-data setting is on; config.py): OLDER_PAGE_DAYS, imported above.


def _article_dicts(got, feed: str) -> list[dict]:
    """A feed's answer in the stored shape, WITHOUT the process-wide seen-id
    set the poll uses: that set exists so a poll does not re-scan its own
    window, and on a page, a backfill or a symbol's ask it hid stories that had
    since been pruned from the store, so the page stayed short until a
    restart (2026-10-03)."""
    return [{"id": a.id, "title": a.title, "summary": a.summary, "source": a.source,
             "url": a.url, "published_at": a.published_at, "tickers": a.symbols,
             "image_url": a.image_url, "author": a.author, "body": a.body,
             "feeds": [feed]} for a in got if a.id]


def older_articles(user_id: str, before: str, limit: int = 100, query: str = "") -> list[dict]:
    """A page of the reader's stories published before `before` (ISO), newest
    first; with `query`, only those whose headline, summary or tickers
    contain it. From what is stored first; when the store runs short of a
    page (and no query narrows it), the reader's feeds that can page backwards
    (Alpaca) are asked for the week before `before`, the answer stored as
    theirs, and the page read again."""
    owner = news_owner(user_id)
    rows = store.articles_before(owner, before, limit, query, body=False)
    if len(rows) >= limit or query:
        return rows
    try:
        until = datetime.fromisoformat(before.replace("Z", "+00:00"))
    except ValueError:
        return rows
    since = until - timedelta(days=OLDER_PAGE_DAYS)
    batches = []
    for row in feed_rows(user_id):
        try:
            provider = _user_news_provider(user_id, row["created_at"], row["provider"], row["config"])
        except Exception:
            continue
        if not pages_back(provider):
            continue                                   # this feed cannot page backwards
        try:
            got = provider.fetch(since, limit=limit, until=until)
        except Exception as exc:
            log.info("older news from %s: %s", row["provider"], exc)
            continue
        batches.append(_article_dicts(got, row["provider"]))
    merged = _save(_merge_feeds(batches), user_id, owner)
    if merged:
        rows = store.articles_before(owner, before, limit, query, body=False)
    return rows


#: Headlines that name a list rather than a company. A per-symbol answer keeps
#: a story only when the headline NAMES the company (2026-12-07): Finnhub's
#: company endpoint returns every roundup that mentions the ticker — "12
#: Information Technology Stocks Moving In Tuesday's Intraday Session" — and a
#: panel of those says nothing about why the stock moved. Measured over a week
#: on the owner's ten-name board, 309 Finnhub stories against fiscal.ai's 29;
#: the difference was mostly this shape.
def _is_all_caps(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 12 and sum(1 for c in letters if c.isupper()) / len(letters) >= 0.65


_NON_FIRST_NAMES = frozenset({
    "the", "why", "how", "what", "when", "where", "after", "before", "amid",
    "inside", "about", "for", "from", "with", "over", "under", "into", "onto",
    "on", "in", "at", "by", "as", "to", "of", "and", "or", "is", "are", "was",
    "were", "will", "can", "could", "should", "may", "does", "did", "has", "have",
    "new", "big", "top", "brief", "update", "breaking", "alert", "watch", "buy",
    "sell", "short", "long", "here", "heres", "stock", "shares",
})


def _matches_possessive_brand(stem: str, raw: str) -> bool:
    """Match possessive brand names like `Reed's` / `Lowe's` / `Macy's` while
    rejecting hyphenated surnames (`Matlock-Reed's`) and people's full names
    (`Lou Reed's`, `Bronson Reed's`). Pure."""
    for m in re.finditer(rf"(?<![A-Za-z\-]){re.escape(stem)}(?:['’]s|s)\b", raw, re.I):
        before = raw[:m.start()].rstrip()
        prev_m = re.search(r"([A-Za-z]+)$", before)
        if prev_m:
            prev_word = prev_m.group(1)
            # A capitalized preceding word that is not a headline connector
            # (e.g. "Lou", "Bronson", "Scott") means a person's name, not the company.
            if prev_word[0].isupper() and prev_word.lower() not in _NON_FIRST_NAMES:
                continue
        return True
    return False


def _names_the_company(symbol: str, title: str) -> bool:
    """Whether a headline names the COMPANY the story is filed under — its
    ticker (case-sensitive uppercase, with delimiter required on ALL-CAPS
    headlines so 'DANIEL REED' never matches REED), or a distinctive word of
    its SEC name (preserving possessives like 'Reed's' so 'Reed Hastings' or
    'reed diffusers' never match REED'S, INC., 2026-12-17). Pure."""
    from alphadesk.config import company_names
    from alphadesk.ingest.related_funds import company_word
    raw = (title or "").strip()
    if not raw:
        return True
    sym = (symbol or "").upper().strip()
    if sym:
        if _is_all_caps(raw):
            # On ALL-CAPS headlines, require explicit ticker punctuation
            if re.search(rf"(?:[\(\$\>:]\s*|:\s*){re.escape(sym)}(?![A-Z0-9])", raw):
                return True
        elif re.search(rf"(?<![A-Z0-9]){re.escape(sym)}(?![A-Z0-9])", raw):
            return True
    t = raw.lower()
    names = company_names(symbol)
    if not names:
        return True          # a fund or a coin: nothing to judge it by
    spoken = f" {' '.join(re.split(r'[^a-z0-9]+', t))} "
    for name in names:
        # Possessive brand names like "REED'S, INC.", "LOWE'S", "MACY'S":
        # match "reed's" / "reed’s" / "reeds" rather than bare surname/noun "reed".
        m_poss = re.match(r"^\s*([a-z]{3,})['’]s\b", str(name or "").lower())
        if m_poss:
            if _matches_possessive_brand(m_poss.group(1), raw):
                return True
            continue
        word = company_word(name)
        if word and re.search(rf"\b{re.escape(word.lower())}\b", t):
            return True
        pair = name_pair(name)
        if pair and f" {pair} " in spoken:
            return True
    return False


def name_pair(name: str | None) -> str | None:
    """The two leading words of a company's name as a headline writes them
    ("ysx tech", "ace green", "american airlines"), or None where they would
    not identify it: a name of one word, a fund's name (its first words are
    its issuer), two words that are both everyday ones, or a pair too short
    to mean anything ("at t"). Pure."""
    from alphadesk.ingest.related_funds import _FUND_WORDS
    from alphadesk.newsquery import _GENERIC, _NAME_TAIL, words
    low = str(name or "").lower()
    if any(re.search(rf"(?<![a-z]){w}(?![a-z])", low) for w in _FUND_WORDS):
        return None
    lead = words(_NAME_TAIL.sub("", str(name or "").upper()).strip(" .,-"))[:2]
    if len(lead) < 2 or all(w in _GENERIC for w in lead) or sum(map(len, lead)) < 5:
        return None
    return " ".join(lead)


# A symbol's own ask at the vendor, remembered so a panel that refreshes every
# minute does not repeat it. Keyed by reader, symbol and page edge.
SYMBOL_ASK_TTL_S = 600.0
# A symbol's own ask looks SYMBOL_LOOKBACK_DAYS back (config.py, imported above).
_symbol_asked: dict[tuple, float] = {}
_symbol_asked_lock = threading.Lock()


def symbol_articles(user_id: str, symbol: str, before: str | None, limit: int) -> list[dict]:
    """One symbol's stories for its panel, newest first (2026-10-02). From
    what is stored first; when the store runs short of `limit`, the reader's
    feeds that can read one symbol (Alpaca) are asked for that symbol alone,
    the answer stored as theirs, and the page read again. The feed-wide poll
    only ever holds the newest slice of everything, so a quiet name such as
    SVRN could be empty here however far back the reader paged. An ask is
    made once per ten minutes per symbol and page edge; any failure leaves
    the stored page as it was."""
    owner = news_owner(user_id)
    rows = store.articles_for_symbol(owner, symbol, before, limit, body=False)
    short = len(rows) < limit
    # A BUSY NAME WITH SCRAPED SOURCES ON (2026-12-11): the store already has
    # `limit` older stories from keyed feeds, so without this opening NVDA or
    # AAPL would skip Finviz/TradingView until the watch loop's next pass.
    # Keyed feeds stay untouched (still asked only when the store runs short).
    keys = feed_rows(user_id)
    if not short:
        from alphadesk.providers.webnews import SCRAPED_NEWS
        fast_scraped = [r for r in keys if r["provider"] in SCRAPED_NEWS
                        and not getattr(SCRAPED_NEWS[r["provider"]], "LAST_RESORT", False)]
        if before or not fast_scraped or not _nothing_recent(rows, hours=0.25):
            return rows
        keys = fast_scraped
    key = (user_id, symbol, before or "")
    now = time.monotonic()
    with _symbol_asked_lock:
        if now - _symbol_asked.get(key, -1e9) < SYMBOL_ASK_TTL_S:
            return rows
        _symbol_asked[key] = now
        if len(_symbol_asked) > 2000:
            _symbol_asked.clear()
    try:
        until = datetime.fromisoformat(before.replace("Z", "+00:00")) if before else None
    except ValueError:
        return rows
    since = (until or datetime.now(timezone.utc)) - timedelta(days=SYMBOL_LOOKBACK_DAYS)
    batches = []
    # A LAST-RESORT SOURCE WAITS ITS TURN (2026-12-11, providers/webnews.py):
    # the web search is hours behind and is asked only when the other feeds
    # left this symbol with nothing from the last day, so it is held back
    # here and asked below.
    held_back = []
    for row in keys:
        try:
            provider = _user_news_provider(user_id, row["created_at"], row["provider"], row["config"])
        except Exception:
            continue
        if not reads_symbol(provider):
            continue                                   # this feed cannot read one symbol
        if getattr(provider, "LAST_RESORT", False):
            held_back.append((row, provider))
            continue
        try:
            got = provider.fetch(since, limit=limit, until=until, symbols=[symbol])
        except Exception as exc:
            log.info("%s news from %s: %s", symbol, row["provider"], exc)
            continue
        # Said even when empty, so "the vendor has nothing for this name" can be
        # told apart from "the ask never ran" (2026-10-03).
        log.info("%s news from %s: %d stories since %s", symbol, row["provider"], len(got),
                 since.date().isoformat())
        dicts = _article_dicts(got, row["provider"])
        # A roundup mentions the ticker in a list and says nothing about the
        # company; the panel is why it moved, so those are dropped here.
        dicts = [d for d in dicts if _names_the_company(symbol, d.get("title") or "")]
        # The vendor matched the symbol, but keeps only a story's first few
        # tickers, so a many-name story can arrive without it; it is about it.
        for d in dicts:
            if symbol.upper() not in {str(t).upper() for t in d["tickers"] or []}:
                d["tickers"] = [symbol.upper(), *(d["tickers"] or [])]
        batches.append(dicts)
    if not batches and not held_back:
        log.info("%s news: no feed answered the symbol ask", symbol)
    merged = _save(_merge_feeds(batches), user_id, owner)
    if merged:
        rows = store.articles_for_symbol(owner, symbol, before, limit, body=False)
    if held_back and not before and _nothing_recent(rows):
        late = []
        for row, provider in held_back:
            try:
                got = provider.fetch(since, limit=limit, symbols=[symbol])
            except Exception as exc:
                log.info("%s news from %s: %s", symbol, row["provider"], exc)
                continue
            log.info("%s news from %s: %d stories since %s", symbol, row["provider"], len(got),
                     since.date().isoformat())
            dicts = [d for d in _article_dicts(got, row["provider"])
                     if _names_the_company(symbol, d.get("title") or "")]
            for d in dicts:
                if symbol.upper() not in {str(t).upper() for t in d["tickers"] or []}:
                    d["tickers"] = [symbol.upper(), *(d["tickers"] or [])]
            late.append(dicts)
        if _save(_merge_feeds(late), user_id, owner):
            rows = store.articles_for_symbol(owner, symbol, before, limit, body=False)
    return rows


def _nothing_recent(rows: list[dict], hours: float = 24.0) -> bool:
    """Whether a symbol's newest stored story is older than `hours`, or it
    has none. Rows are newest first."""
    if not rows:
        return True
    try:
        newest = datetime.fromisoformat(str(rows[0].get("published_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return True
    if newest.tzinfo is None:
        newest = newest.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - newest > timedelta(hours=hours)


_REPAIR_VENDOR, _REPAIR_METHOD = "alphadesk", "ticker_repair_v1"


def repair_board_tickers(user_id: str, max_symbols: int = 3) -> int:
    """Re-ask the feed, once per symbol, for the symbols on the reader's board,
    so stories stored before the ticker cap was lifted (2026-10-03) gain the
    tickers they lost; a story delivered again keeps the tickers it never had
    (ledger.store.save_articles). A few symbols a call, so the work is spread
    over the poll cycles; a symbol done is remembered and never asked again.
    Returns the number of symbols asked."""
    board = store.get_board(user_id)
    if not board or not board.get("symbols") or not feed_rows(user_id):
        return 0
    owner = news_owner(user_id)
    done = 0
    for sym in board["symbols"][:60]:
        sym = str(sym).strip().upper()
        if not sym or store.vendor_cache_get(owner, _REPAIR_VENDOR, _REPAIR_METHOD, sym):
            continue
        if has_feed_problem(user_id):
            break
        try:
            symbol_articles(user_id, sym, None, 300)
        except Exception as exc:
            log.info("%s ticker repair: %s", sym, exc)
            continue
        store.vendor_cache_put(owner, _REPAIR_VENDOR, _REPAIR_METHOD, sym, "1")
        done += 1
        if done >= max_symbols:
            break
    return done


# One ask returns at most this many stories; a day is walked in up to this many.
BACKFILL_PAGE = 400
BACKFILL_PAGES_PER_DAY = 8


def backfill_user(user_id: str, provider_name: str, days: float | None = None) -> int:
    """Refill the retention window for one feed after its key is saved
    (2026-10-02). The poll only ever asks for the newest stories, so a
    reader whose stored stories were lost, or who has just connected a feed,
    saw a thin window until they paged back by hand. This walks the window a
    day at a time (a single ask is capped well below a week of an all-symbol
    feed) and stores the answer as that feed's. A feed that cannot page
    backwards is skipped. Any failure is logged and ends the backfill; the
    poll carries on regardless. Returns the stories stored."""
    from alphadesk.config import NEWS_BACKFILL_DAYS
    days = NEWS_BACKFILL_DAYS if days is None else days
    row = next((r for r in store.get_user_keys(user_id, "news") if r["provider"] == provider_name), None)
    if row is None:
        return 0
    try:
        provider = _user_news_provider(user_id, row["created_at"], row["provider"], row["config"])
    except Exception as exc:
        log.info("backfill %s for %s: %s", provider_name, user_id[:8], exc)
        return 0
    if not pages_back(provider):
        return 0
    now = datetime.now(timezone.utc)
    stored = 0
    for day in range(max(1, math.ceil(days))):
        day_until = now - timedelta(days=day)
        since = max(day_until - timedelta(days=1), now - timedelta(days=days))
        cursor = day_until
        # A day of an all-symbol feed is far more than one ask returns (the
        # newest BACKFILL_PAGE stories), so walk the day backwards: each ask
        # ends where the last one's oldest story began, until the day is
        # covered, the feed has no more, or a page makes no progress.
        for _page in range(BACKFILL_PAGES_PER_DAY):
            try:
                got = provider.fetch(since, limit=BACKFILL_PAGE, until=cursor)
            except Exception as exc:
                log.info("backfill %s for %s: %s", provider_name, user_id[:8], exc)
                return stored
            batch = _save(_merge_feeds([_article_dicts(got, provider_name)]), user_id, news_owner(user_id))
            stored += len(batch)
            if len(got) < BACKFILL_PAGE:
                break
            try:
                oldest = min(datetime.fromisoformat(a.published_at.replace("Z", "+00:00")) for a in got if a.published_at)
            except ValueError:
                break
            if oldest >= cursor or oldest <= since:
                break
            cursor = oldest
    return stored


# ── the days a reader was away (2026-11-23) ───────────────────────────────
#
# A reader not seen for NEWS_USER_ACTIVE_HOURS is released and nothing is
# fetched for them — invariant 4, an idle terminal spends nothing. But the
# poll that resumes on their return asks for the NEWEST stories only
# (NEWS_USER_LIMIT, 100), so on a feed carrying hundreds a day the days away
# were never filled: nothing at all was stored for 16-18 November 2026 (away
# 15-19 November), and the 18-25 October gap was the same thing. When the
# cursor is further back than GAP_FILL_AFTER, the days in between are walked
# the way a newly saved key's are (backfill_user), on the reader's own keys,
# once, at their return.

#: A cursor further back than this is a gap, not a cycle.
GAP_FILL_AFTER = timedelta(minutes=30)


def resume_point(user_id: str, now: datetime) -> datetime | None:
    """Where the reader's last poll that delivered stories ended, from the
    news keys' last-used stamps (kept in the store, so a restart does not
    forget it). None when no key was ever used."""
    stamps = []
    for row in feed_rows(user_id):
        raw = row.get("last_used_at")
        try:
            at = datetime.fromisoformat(str(raw).replace("Z", "+00:00")) if raw else None
        except ValueError:
            at = None
        if at is not None:
            stamps.append(at if at.tzinfo else at.replace(tzinfo=timezone.utc))
    return min(max(stamps), now) if stamps else None


def gap_days(since: datetime, now: datetime) -> float:
    """How many days back a fill must walk to cover from `since` to `now`,
    capped at the window a backfill may reach; 0 when it is not a gap. Pure."""
    from alphadesk.config import NEWS_BACKFILL_DAYS
    gap = now - since
    if gap <= GAP_FILL_AFTER:
        return 0.0
    return min(NEWS_BACKFILL_DAYS, gap.total_seconds() / 86400 + 1 / 24)


def fill_gap(user_id: str, since: datetime, now: datetime | None = None) -> int:
    """Walk every news feed of the reader's back over the gap since `since`.
    Returns the stories stored; 0 when it is not a gap. Never raises."""
    now = now or datetime.now(timezone.utc)
    days = gap_days(since, now)
    if not days:
        return 0
    stored = 0
    for row in feed_rows(user_id):
        try:
            stored += backfill_user(user_id, row["provider"], days=days)
        except Exception as exc:
            log.info("gap fill %s for %s: %s", row["provider"], user_id[:8], exc)
    log.info("news gap of %.1f days for reader %s filled: %d stories", days, user_id[:8], stored)
    return stored


# ── windows the store is known to have lost (2026-11-26) ─────────────────
#
# The owner: "Yes, fill the gap". fill_gap only covers a gap from the moment
# it shipped (#174); the days before it were never walked. Nothing was stored
# from 15 November 12:07 UTC to 19 November 22:31 UTC (the reader away).
# Walked once per reader on the news loop's first cycle after a start, on the
# reader's own news keys, and only while the window holds fewer than
# PAST_GAP_FULL stories — so once it is filled it never asks again, and a
# window the feed itself has nothing for costs one walk per restart.

PAST_GAPS: tuple[tuple[str, str], ...] = (
    ("2026-11-15T12:00:00+00:00", "2026-11-20T00:00:00+00:00"),
)
PAST_GAP_FULL = 200


def fill_window(user_id: str, start: datetime, end: datetime) -> int:
    """Walk every news feed of the reader's backwards from `end` to `start`,
    storing what comes back. Returns the stories stored. Never raises."""
    stored = 0
    days = max(1.0, (end - start).total_seconds() / 86400)
    for row in feed_rows(user_id):
        try:
            provider = _user_news_provider(user_id, row["created_at"], row["provider"], row["config"])
        except Exception as exc:
            log.info("past gap %s for %s: %s", row["provider"], user_id[:8], exc)
            continue
        # What the feed DECLARES, not what its signature accepts (2026-12-11):
        # a feed that takes `until` and cannot walk backwards with it was
        # asked for the whole window and answered with today's stories.
        if not pages_back(provider):
            continue
        cursor = end
        for _page in range(int(BACKFILL_PAGES_PER_DAY * math.ceil(days))):
            try:
                got = provider.fetch(start, limit=BACKFILL_PAGE, until=cursor)
            except Exception as exc:
                log.info("past gap %s for %s: %s", row["provider"], user_id[:8], exc)
                break
            stored += len(_save(_merge_feeds([_article_dicts(got, row["provider"])]), user_id, news_owner(user_id)))
            if len(got) < BACKFILL_PAGE:
                break
            try:
                oldest = min(datetime.fromisoformat(a.published_at.replace("Z", "+00:00")) for a in got if a.published_at)
            except ValueError:
                break
            if oldest >= cursor or oldest <= start:
                break
            cursor = oldest
    return stored


def fill_past_gaps(user_id: str) -> int:
    """Fill each of PAST_GAPS the reader's store is still missing. Never raises."""
    stored = 0
    owner = news_owner(user_id)
    for start_iso, end_iso in PAST_GAPS:
        try:
            have = store.count_articles_between(owner, start_iso, end_iso)
            if have >= PAST_GAP_FULL:
                continue
            got = fill_window(user_id, datetime.fromisoformat(start_iso), datetime.fromisoformat(end_iso))
            stored += got
            log.info("past news gap %s to %s for reader %s: had %d, stored %d",
                     start_iso[:16], end_iso[:16], user_id[:8], have, got)
        except Exception as exc:
            log.info("past news gap for %s: %s", user_id[:8], exc)
    return stored


def full_story(user_id: str, article_id: str, *, read_page: bool = True) -> Optional[dict]:
    """The reader's stored story with its text. A story stored without it
    (before the feed was asked for text, 2026-09-15) is fetched again from
    the reader's Alpaca news key once, and the text stored; when no feed text
    is available and the reader switched on linked-page reading, the article
    is extracted once from its URL when opened (`read_page=True`). None when
    the reader has no such story."""
    owner = news_owner(user_id)
    story = store.article(owner, article_id)
    if story is None or story.get("body"):
        return story
    if "alpaca" not in (story.get("feeds") or []):
        return _read_linked_page(user_id, owner, story) if read_page else story
    row = next((r for r in store.get_user_keys(user_id, "news") if r["provider"] == "alpaca"), None)
    if row is None or not story.get("tickers") or not story.get("published_at"):
        return _read_linked_page(user_id, owner, story) if read_page else story
    try:
        provider = _user_news_provider(user_id, row["created_at"], row["provider"], row["config"])
        from alphadesk.providers.news import alpaca_story_body
        again = alpaca_story_body(provider.key, provider.secret, article_id, story["tickers"][0], story["published_at"])
    except Exception as exc:
        log.info("full story %s: %s", article_id, exc)
        return _read_linked_page(user_id, owner, story) if read_page else story
    if again is None or not again.body:
        return _read_linked_page(user_id, owner, story) if read_page else story
    store.save_articles([{"id": article_id, "title": story["title"], "url": story["url"],
                          "published_at": story["published_at"], "tickers": story["tickers"],
                          "body": again.body, "feeds": ["alpaca"]}], owner=owner)
    return {**story, "body": again.body}


# A page that gave no text is not asked again for this long: the reader pane
# re-reads a story while it is open, and a site that refused once refuses
# every time.
PAGE_RETRY_S = 3600.0
_page_tried: dict[tuple[str, str], float] = {}


def _read_linked_page(user_id: str, owner: str, story: dict) -> dict:
    """A story that came with no text, read from its own page — ONLY where
    the reader switched that on, and only now, because they opened it
    (ingest/pagereader.py has the reasons and the guards). The text is kept
    with the story; `body_from` says where it came from so the pane can say
    so. Anything short of text leaves the story exactly as it was."""
    from alphadesk.providers.webnews import PAGE_READER
    url = str(story.get("url") or "")
    if not url or not any(r["provider"] == PAGE_READER for r in store.get_user_keys(user_id, "news")):
        return story
    key = (owner, str(story.get("id") or story.get("article_id") or url))
    now = time.monotonic()
    with _symbol_asked_lock:
        if now - _page_tried.get(key, float("-inf")) < PAGE_RETRY_S:
            return story
        _page_tried[key] = now
        if len(_page_tried) > 5000:
            _page_tried.clear()
    from alphadesk.ingest import pagereader
    text = pagereader.read(url)
    if not text:
        return story
    store.save_articles([{"id": key[1], "title": story.get("title") or "", "url": url,
                          "published_at": story.get("published_at") or "", "tickers": story.get("tickers") or [],
                          "body": text, "feeds": story.get("feeds") or []}], owner=owner)
    return {**story, "body": text, "body_from": "page"}
