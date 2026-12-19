"""THE WATCH LIST: WHICH SYMBOLS THE SCRAPED NEWS SOURCES ARE ASKED ABOUT
(2026-12-11).

A page read one company at a time (providers/webnews.py) cannot discover
what is moving. The owner's answer to that objection: "what if we have it
only for gainer, losers, active, halts?" The reader's own lists have already
done the discovering, so the sources only have to answer for the names on
them:

  * the stock movers' gainers, losers and most active,
  * today's halted stocks,
  * the reader's board.

NOTHING HERE FETCHES A LIST. A movers list is keyed market data, and keyed
market data is fetched on the reader's own request and never by a loop
(invariant 8). So a list is NOTED as the reader's own page receives it, and
it stops being watched half an hour after the reader last asked for it: a
terminal nobody is looking at asks no site about anything (invariant 4). The
board is the reader's own record and is read from the store.

THE SWEEP (`cycle`) runs on its own thread every minute, and only for a
reader who has switched a scraped news source on and has been seen lately
(the same gate as the news poll). Each source is asked about a symbol no
oftener than the source says (ten minutes for TradingView, whose copies are
that old at most; five for Finviz; thirty for the web search), a bounded
number of asks a pass, most urgent list first. A story is kept only when its
headline names the company, the rule every symbol ask is held to. The web
search is asked last, and only about a symbol the others left with nothing
from the last day.

ALPHADESK_NEWS_WATCH=off stops it dead from the console, for the reason the
scrape loop and the embedding worker have their switches.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone

log = logging.getLogger("alphadesk.newswatch")

#: A list the reader has not asked for in this long is no longer watched.
LIST_FRESH_S = 1800.0
#: Most urgent first: a halt and a big move are what a headline is wanted for.
ORDER = ("halts", "gainers", "losers", "board", "active")
MAX_WATCHED = 60
#: Asks of the sites per reader per pass, so one pass is seconds, not minutes.
ASKS_PER_PASS = 24
#: How far back a symbol's ask looks: this is about today, not an archive.
LOOKBACK_DAYS = 2
#: "Nothing recent": no stored story newer than this sends the last resort.
QUIET_HOURS = 24.0

_lock = threading.Lock()
_lists: dict[str, dict[str, tuple[float, list[str]]]] = {}     # reader -> list -> (noted at, symbols)
_asked: dict[tuple[str, str, str], float] = {}                 # (reader, source, symbol) -> asked at


def switched_on() -> bool:
    return os.environ.get("ALPHADESK_NEWS_WATCH", "on").lower() not in ("off", "0", "false", "no")


def _clean(symbols) -> list[str]:
    out: list[str] = []
    for s in symbols or []:
        sym = str(s or "").strip().upper()
        if sym and len(sym) <= 12 and "-USD" not in sym and sym not in out:
            out.append(sym)
    return out


def note(user_id: str | None, kind: str, symbols) -> None:
    """The reader's page has just been given this list. Never raises."""
    if not user_id or kind not in ORDER:
        return
    with _lock:
        _lists.setdefault(user_id, {})[kind] = (time.monotonic(), _clean(symbols)[:MAX_WATCHED])


def note_movers(user_id: str | None, payload) -> None:
    """The stock movers' tabs as the lists they are. Other categories are not
    watched: a fund, a coin and a currency pair have no company to name."""
    try:
        if not user_id or not isinstance(payload, dict) or payload.get("category") != "stocks":
            return
        kinds = {"gainers": "gainers", "losers": "losers", "most_active": "active"}
        for tab in payload.get("tabs") or []:
            kind = kinds.get(str(tab.get("id") or ""))
            if kind:
                note(user_id, kind, [r.get("symbol") for r in tab.get("rows") or []])
    except Exception as exc:                       # a note must never fail the list it rides on
        log.debug("movers not noted: %s", exc)


def note_halts(user_id: str | None, payload) -> None:
    try:
        rows = payload.get("rows") if isinstance(payload, dict) else payload
        note(user_id, "halts", [r.get("symbol") for r in rows or [] if isinstance(r, dict)])
    except Exception as exc:
        log.debug("halts not noted: %s", exc)


def watched(user_id: str, board: list[str] | None = None, now: float | None = None) -> list[str]:
    """The reader's watch list, most urgent first, each symbol once."""
    now = time.monotonic() if now is None else now
    with _lock:
        lists = dict(_lists.get(user_id) or {})
    out: list[str] = []
    for kind in ORDER:
        if kind == "board":
            symbols = _clean(board)
        else:
            at, symbols = lists.get(kind, (float("-inf"), []))
            if now - at > LIST_FRESH_S:
                continue
        for s in symbols:
            if s not in out:
                out.append(s)
    return out[:MAX_WATCHED]


def _due(user_id: str, source: str, symbol: str, every_s: float, now: float) -> bool:
    with _lock:
        return now - _asked.get((user_id, source, symbol), float("-inf")) >= every_s


def _mark(user_id: str, source: str, symbol: str, now: float) -> None:
    with _lock:
        _asked[(user_id, source, symbol)] = now
        if len(_asked) > 20_000:
            _asked.clear()


def _quiet(owner: str, symbol: str) -> bool:
    """Whether the store holds nothing about the symbol from the last day."""
    from alphadesk.ledger import store
    rows = store.articles_for_symbol(owner, symbol, None, 1, body=False)
    if not rows:
        return True
    try:
        newest = datetime.fromisoformat(str(rows[0].get("published_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return True
    if newest.tzinfo is None:
        newest = newest.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - newest > timedelta(hours=QUIET_HOURS)


def sweep_user(user_id: str, budget: int = ASKS_PER_PASS) -> int:
    """One reader's pass: the due asks, most urgent symbol first, within the
    budget. Returns the stories stored. Never raises."""
    from alphadesk.ingest import news
    from alphadesk.ledger import store
    from alphadesk.providers.webnews import SCRAPED_NEWS
    rows = [r for r in store.get_user_keys(user_id, "news") if r["provider"] in SCRAPED_NEWS]
    if not rows:
        return 0
    sources = []
    for row in rows:
        try:
            provider = news._user_news_provider(user_id, row["created_at"], row["provider"], row["config"])
        except Exception as exc:
            log.debug("watch: %s cannot be built: %s", row["provider"], exc)
            continue
        if news.reads_symbol(provider):
            sources.append(provider)
    if not sources:
        return 0
    board = (store.get_board(user_id) or {}).get("symbols") or []
    symbols = watched(user_id, board)
    if not symbols:
        return 0
    owner = news.news_owner(user_id)
    since = datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)
    first = [p for p in sources if not getattr(p, "LAST_RESORT", False)]
    last = [p for p in sources if getattr(p, "LAST_RESORT", False)]
    spent = stored = 0

    def ask(provider, symbol) -> None:
        nonlocal spent, stored
        name = provider.name
        _mark(user_id, name, symbol, time.monotonic())
        spent += 1
        try:
            got = provider.fetch(since, limit=40, symbols=[symbol])
            news._feed_errors.pop((user_id, name), None)
        except Exception as exc:
            # Said on the Account page, like any feed that failed its last ask.
            news._feed_errors[(user_id, name)] = str(exc)
            log.info("watch: %s for %s: %s", name, symbol, exc)
            return
        dicts = [d for d in news._article_dicts(got, name)
                 if news._names_the_company(symbol, d.get("title") or "")]
        for d in dicts:
            if symbol not in {str(t).upper() for t in d["tickers"] or []}:
                d["tickers"] = [symbol, *(d["tickers"] or [])]
        if dicts:
            # NOT TOUCHING THE FEED'S LAST-USED STAMP (2026-12-12). The poll's
            # cursor after a restart, and for as long as any feed has a
            # problem, is the newest of those stamps; moving it from here
            # pushed the market-wide poll's "since" up to the minute of the
            # last watch-list pass, and a story the site lists late was never
            # asked for.
            added = len(news._save(news._merge_feeds([dicts]), user_id, owner))
            if added:
                stored += added
                news.bump_stream_seq(user_id)

    for symbol in symbols:
        for provider in first:
            if spent >= budget:
                return stored
            if _due(user_id, provider.name, symbol, float(getattr(provider, "WATCH_EVERY_S", 600.0)), time.monotonic()):
                ask(provider, symbol)
        for provider in last:
            if spent >= budget:
                return stored
            if (_due(user_id, provider.name, symbol, float(getattr(provider, "WATCH_EVERY_S", 1800.0)), time.monotonic())
                    and _quiet(owner, symbol)):
                ask(provider, symbol)
    return stored


def cycle() -> dict[str, int]:
    """One pass over every reader the news poll would serve. Returns what was
    stored, by reader, for the log."""
    if not switched_on():
        return {}
    from alphadesk.config import NEWS_USER_ACTIVE_HOURS
    from alphadesk.ledger import store
    done: dict[str, int] = {}
    try:
        readers = store.news_poll_users(NEWS_USER_ACTIVE_HOURS)
    except Exception as exc:                       # never kill the loop
        log.warning("watch: readers unreadable: %s", exc)
        return done
    for user_id in readers:
        try:
            got = sweep_user(user_id)
        except Exception as exc:
            log.warning("watch pass for reader %s: %s", user_id[:8], exc)
            continue
        if got:
            done[user_id[:8]] = got
    return done
