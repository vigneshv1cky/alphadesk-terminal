"""NEWS READ OFF PUBLIC PAGES, WITH NO KEY (2026-12-11).

The owner, over one afternoon: "we need better news, free ones", then "rss is
slow", then "i dont mind scraping too". Every figure below was measured that
day, on the board's own names and that day's movers.

WHAT WAS WRONG. Alpaca's feed has been one publisher since November: its
newest NVIDIA story was four hours old and its newest on Tesla and Apple over
a day. Finnhub's free company news ran 55 to 71 minutes behind on every name
tried. A stock up 282% (YSXT) had no headline in the window at all. Google
News' RSS, the obvious free answer, first showed a story a median 27 minutes
after the story's own stamp.

WHAT ANSWERS QUICKLY, each read here as a scraped source: no key, off until
the reader switches it on from the Account page, marked as scraped wherever
it is listed (providers/scraped.py is the same arrangement for market data).

  * TRADINGVIEW's headline address. Reuters, Dow Jones Newswires, Benzinga
    and the press wires, for the whole US market or for one symbol, each item
    carrying the symbols it is about. The newest item is about a minute old
    at their end. It is the one source here that fills the news WINDOW.
  * FINVIZ's quote page. One company at a time, the freshest list read that
    day (the newest NVIDIA headline six minutes old), with links straight to
    the publishers.
  * A WEB SEARCH for the company by name (DuckDuckGo's news search, which is
    Bing's index). Slow, as every search index is — stories that newly
    appeared were a median three hours old — and wide: it is where the
    pieces on why a small stock moved were, when nothing else had one. So it
    is asked LAST and only for a symbol the two above left with nothing
    recent (LAST_RESORT).

THEY ARE ASKED FOR A SHORT LIST, NOT FOR THE MARKET. A page read one symbol
at a time cannot discover what is moving; the reader's own lists already have:
the board, the day's gainers, losers and most active, and the halts. That is
the watch list ingest/news_watch.py keeps, and the only symbols these are
asked about besides a panel the reader opens.

THREE RULES, each kept on purpose:

  * HONESTLY IDENTIFIED. Every request says "AlphaDesk/1.0 (market research
    terminal)", the same words the other scraped sources send. All three
    sites answered it. Nothing here imitates a browser, and a site that stops
    answering is reported as refusing (the Account page's check), not worked
    around.
  * TRADINGVIEW'S TEN-MINUTE CACHE IS LEFT ALONE. Every address there is
    served from a cache for ten minutes. Adding a changing parameter would
    get a fresh copy each time by making their servers build one for us
    alone; instead the copy's own age is read and the address is not asked
    again until that copy has expired. It is therefore about five minutes
    behind on average and never more than ten.
  * A HEADLINE AND A LINK, NEVER THE PAGE. These return what the listing
    shows. Reading a linked page is a separate switch (ingest/pagereader.py)
    and happens when the reader opens a story.
"""

from __future__ import annotations

import email.utils
import hashlib
import json
import logging
import os
import re
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from html import unescape
from urllib.parse import quote, urlencode, urlparse
from zoneinfo import ZoneInfo

from alphadesk.providers import scraped as _scraped
from alphadesk.providers.base import Article, ProviderError
from alphadesk.providers.registry import register

log = logging.getLogger("alphadesk.providers.webnews")

#: The words every scraped source here introduces itself with.
USER_AGENT = "AlphaDesk/1.0 (market research terminal)"
#: Tickers kept per story, as in providers/news.py.
MAX_STORY_TICKERS = 30
NEW_YORK = ZoneInfo("America/New_York")


def _get(url: str, accept: str, timeout: float = 15.0) -> tuple[str, dict[str, str]]:
    """One paced GET, honestly identified: the text and the reply's headers
    (lower-cased). A refusal or an unreachable site is a ProviderError that
    says which, so the Account page can tell the reader."""
    from urllib.error import HTTPError, URLError
    from urllib.request import Request, urlopen

    _scraped._slot()
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    try:
        with urlopen(req, timeout=timeout) as resp:
            return (resp.read().decode("utf-8", "replace"),
                    {k.lower(): v for k, v in resp.headers.items()})
    except HTTPError as exc:
        raise ProviderError(f"scraped source refused ({exc.code})") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise ProviderError(f"scraped source unreachable: {exc}") from exc


def _epoch(dt: datetime) -> float:
    return (dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat(timespec="seconds")


def _plain(text: str) -> str:
    """A snippet with its markup taken out."""
    return re.sub(r"\s+", " ", unescape(re.sub(r"(?s)<[^>]+>", "", text or ""))).strip()


# ── TradingView ───────────────────────────────────────────────────────────

_TV = "https://news-headlines.tradingview.com/v2/headlines"
#: The exchanges a US-listed ticker is filed under there, in the order tried
#: when nothing here knows where it is listed. A bare ticker, or the wrong
#: exchange, answers nothing at all.
TV_EXCHANGES = ("NASDAQ", "NYSE", "AMEX")
_TV_US = frozenset(TV_EXCHANGES) | {"CBOE"}
#: Their word for each exchange the symbol list names. NYSE Arca is "AMEX"
#: there (AMEX:SPY), and a class share is written with a dot (NYSE:BRK.B):
#: both checked against the live address on 2026-12-11.
_TV_VENUE = {"NASDAQ": "NASDAQ", "NYSE": "NYSE", "ARCA": "AMEX", "NYSEARCA": "AMEX", "AMEX": "AMEX",
             "BATS": "CBOE", "CBOE": "CBOE", "OTC": "OTC"}
#: The least an address is left alone for, whatever its headers say.
_TV_MIN_REST_S = 60.0
#: A symbol no exchange answered for is not tried again for this long.
_TV_UNKNOWN_S = 6 * 3600.0
#: HOW FAR BEHIND ITS OWN STAMPS A COPY CAN BE (2026-12-12, the owner: "why new
#: news is not in top?"). Every address is served from a ten-minute cache, so a
#: story stamped 11:13 first appears at about 11:23 — and the poll's cursor was
#: already 11:20, so asking for "stories since the cursor" never saw it. Beam's
#: and KKR's 11:12–11:13 stories were on their site all morning and missing
#: here. The market-wide ask reaches back this far beyond the cursor; the
#: stories it re-reads are the ones already stored, which the store folds into
#: their rows, and the process-wide seen-set keeps the poll from re-scanning
#: them. Two cache periods and a little over.
TV_LAG_S = 25 * 60.0

_tv_lock = threading.Lock()
_tv_copies: dict[str, tuple[float, list[dict]]] = {}      # address -> (good until, items)
_tv_exchange: dict[str, tuple[float, str | None]] = {}    # symbol -> (decided at, exchange)


def cache_rest_s(headers: dict[str, str]) -> float:
    """How long the copy just received stays the one their cache will serve:
    its allowed age less the age it already has. Pure."""
    m = re.search(r"max-age=(\d+)", headers.get("cache-control") or "")
    allowed = float(m.group(1)) if m else 600.0
    try:
        age = float(headers.get("age") or 0)
    except ValueError:
        age = 0.0
    return max(_TV_MIN_REST_S, allowed - age)


def _tv_items(params: dict[str, str]) -> list[dict]:
    """The items at one address, asked for again only once the copy their
    cache holds has expired — see the module's note on why."""
    url = _TV + "?" + urlencode({"client": "web", "lang": "en", **params})
    now = time.monotonic()
    with _tv_lock:
        held = _tv_copies.get(url)
        if held and now < held[0]:
            return held[1]
    text, headers = _get(url, "application/json")
    try:
        items = json.loads(text).get("items") or []
    except (ValueError, AttributeError) as exc:
        raise ProviderError("scraped source answered something that is not its list") from exc
    items = [i for i in items if isinstance(i, dict)]
    with _tv_lock:
        _tv_copies[url] = (time.monotonic() + cache_rest_s(headers), items)
        if len(_tv_copies) > 800:
            _tv_copies.clear()
    return items


_TV_CRYPTO_EX = frozenset({"CRYPTO", "COINBASE", "BINANCE", "BITSTAMP", "KRAKEN"})
_TV_CRYPTO_PAIRS = {
    "BTCUSD": "BTC-USD", "ETHUSD": "ETH-USD", "SOLUSD": "SOL-USD",
    "XRPUSD": "XRP-USD", "DOGEUSD": "DOGE-USD", "ADAUSD": "ADA-USD",
    "AVAXUSD": "AVAX-USD", "LINKUSD": "LINK-USD", "LTCUSD": "LTC-USD",
    "BCHUSD": "BCH-USD", "DOTUSD": "DOT-USD", "UNIUSD": "UNI-USD",
    "BTCUSDT": "BTC-USD", "ETHUSDT": "ETH-USD", "SOLUSDT": "SOL-USD",
}

#: Market-wide TradingView wire channels fanned out in parallel (2026-12-18).
#: A single `market=stock` call returned 200 items dominated by Reuters and
#: TradingView (only 7 Dow Jones, 0 Benzinga, 0 PR Newswire, 0 GlobeNewswire).
#: Fanning out across the primary wires + crypto lifts coverage ~6x (28–143 ms
#: each, CloudFront-cached, structured US tickers).
_TV_WIRE_QUERIES: tuple[dict[str, str], ...] = (
    {"provider": "dow-jones"},
    {"provider": "benzinga"},
    {"provider": "prnewswire"},
    {"provider": "globenewswire"},
    {"provider": "seekingalpha"},
    {"provider": "reuters"},
    {"market": "crypto"},
)

#: Direct primary wire RSS feeds (`s-maxage=60` — 10x fresher than TradingView's
#: 10-minute CDN cache). Best-effort with a 60s local memo; any single feed
#: blip is silently ignored so TradingView & keyed feeds are never slowed down.
_DIRECT_WIRE_RSS: tuple[tuple[str, str, str], ...] = (
    ("globenewswire", "GlobeNewswire",
     "https://www.globenewswire.com/RssFeed/orgclass/1/feedTitle/GlobeNewswire%20-%20News%20about%20Public%20Companies"),
    ("prnewswire", "PR Newswire",
     "https://www.prnewswire.com/rss/news-releases-list.rss"),
    ("seekingalpha", "Seeking Alpha",
     "https://seekingalpha.com/market_currents.xml"),
)
_DIRECT_RSS_TTL_S = 60.0
_direct_rss_lock = threading.Lock()
_direct_rss_memo: dict[str, tuple[float, list[Article]]] = {}
_EXCH_TICKER_RE = re.compile(
    r"\(\s*(?:NASDAQ|NYSE|NYSE\s+AMERICAN|NYSE\s+ARCA|AMEX|OTCQB|OTCQX)\s*[:\-]\s*([A-Z]{1,5}(?:\.[A-Z])?)\s*\)",
    re.I,
)
_GNW_STOCK_CAT_RE = re.compile(r"^(?:NASDAQ|NYSE|NYSE\s*AMERICAN|AMEX)\s*:\s*([A-Z]{1,5}(?:\.[A-Z])?)$", re.I)


def tv_tickers(related) -> list[str]:
    """The US stock tickers (and major crypto pairs) out of an item's related
    symbols ("NASDAQ:IEP", "CRYPTO:BTCUSD"). Pure."""
    out: list[str] = []
    for r in related or []:
        raw = str((r or {}).get("symbol") if isinstance(r, dict) else r or "")
        exchange, _, ticker = raw.partition(":")
        ex_u = exchange.strip().upper()
        t_clean = ticker.strip().upper()
        if ex_u in _TV_US:
            sym = t_clean.replace(".", "-")
            if sym and sym not in out:
                out.append(sym)
        elif ex_u in _TV_CRYPTO_EX:
            sym = _TV_CRYPTO_PAIRS.get(t_clean)
            if sym and sym not in out:
                out.append(sym)
    return out


def _direct_wire_rss_articles(floor: float) -> list[Article]:
    """Fetch primary press-wire RSS feeds (GlobeNewswire Public Co, PR Newswire,
    Seeking Alpha Market Currents) with a 60s memo. Pure best-effort; never
    raises on network/XML issues."""
    from concurrent.futures import ThreadPoolExecutor
    from email.utils import parsedate_to_datetime
    import xml.etree.ElementTree as ET

    now = time.monotonic()

    def _one(spec: tuple[str, str, str]) -> list[Article]:
        slug, label, url = spec
        with _direct_rss_lock:
            hit = _direct_rss_memo.get(slug)
            if hit and now < hit[0]:
                return hit[1]
        try:
            text, _ = _get(url, "application/rss+xml, application/xml, text/xml, */*", timeout=6.0)
            if not text.lstrip().startswith("<"):
                with _direct_rss_lock:
                    _direct_rss_memo[slug] = (time.monotonic() + _DIRECT_RSS_TTL_S, [])
                return []
            root = ET.fromstring(text)
        except Exception:
            with _direct_rss_lock:
                _direct_rss_memo[slug] = (time.monotonic() + _DIRECT_RSS_TTL_S, [])
            return []
        parsed: list[Article] = []
        for item in root.findall(".//item")[:40]:
            title = _plain(item.findtext("title") or "")
            link = (item.findtext("link") or "").strip()
            guid = (item.findtext("guid") or link or title).strip()
            pub_raw = (item.findtext("pubDate") or "").strip()
            desc = _plain(item.findtext("description") or "")[:360]
            if not title or not pub_raw:
                continue
            try:
                dt = parsedate_to_datetime(pub_raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                ts = dt.timestamp()
            except Exception:
                continue
            syms: list[str] = []
            # 1. Structured <category> stock tags (GlobeNewswire & Seeking Alpha)
            for cat in item.findall("category"):
                ct = (cat.text or "").strip()
                dom = (cat.attrib.get("domain") or "").lower()
                if "stock" in dom or ":" in ct:
                    m = _GNW_STOCK_CAT_RE.match(ct)
                    if m:
                        s = m.group(1).upper().replace(".", "-")
                        if s not in syms:
                            syms.append(s)
                elif slug == "seekingalpha" and re.fullmatch(r"[a-zA-Z]{1,5}", ct):
                    s = ct.upper()
                    if s not in syms:
                        syms.append(s)
            # 2. Exchange-prefixed tickers in title/description (PR Newswire etc.)
            for m in _EXCH_TICKER_RE.finditer(f"{title} {desc}"):
                s = m.group(1).upper().replace(".", "-")
                if s not in syms:
                    syms.append(s)
            if not syms:
                continue
            aid = f"wire-{slug}-{hashlib.sha1(guid.encode('utf-8', 'ignore')).hexdigest()[:16]}"
            parsed.append(Article(
                id=aid,
                title=title,
                summary=desc,
                url=link,
                published_at=_iso(ts),
                symbols=syms[:MAX_STORY_TICKERS],
                source=label,
            ))
        with _direct_rss_lock:
            _direct_rss_memo[slug] = (time.monotonic() + _DIRECT_RSS_TTL_S, parsed)
        return parsed

    out: list[Article] = []
    with ThreadPoolExecutor(max_workers=len(_DIRECT_WIRE_RSS)) as pool:
        for batch in pool.map(_one, _DIRECT_WIRE_RSS):
            for a in batch:
                try:
                    if _epoch(datetime.fromisoformat(a.published_at.replace("Z", "+00:00"))) >= floor:
                        out.append(a)
                except Exception:
                    pass
    return out


def tv_articles(items: list[dict], floor: float, limit: int, symbol: str | None = None) -> list[Article]:
    """Items as stories, newest first, none older than `floor` (epoch). Asked
    for one symbol, every story is about it whether or not its own list kept
    the ticker. Pure."""
    out: list[Article] = []
    for it in items:
        try:
            at = float(it.get("published") or 0)
        except (TypeError, ValueError):
            continue
        title = str(it.get("title") or "").strip()
        ident = str(it.get("id") or "")
        if at < floor or not title or not ident:
            continue
        tickers = tv_tickers(it.get("relatedSymbols"))
        if symbol:
            tickers = [symbol, *(t for t in tickers if t != symbol)]
        if not tickers:
            continue                       # the window groups by symbol
        path, link = str(it.get("storyPath") or ""), str(it.get("link") or "")
        url = link if link.startswith("http") else ("https://www.tradingview.com" + path if path.startswith("/") else "")
        out.append(Article(id=f"tradingview-{ident}", title=title, url=url, published_at=_iso(at),
                           symbols=tickers[:MAX_STORY_TICKERS],
                           source=str(it.get("source") or "TradingView")))
    out.sort(key=lambda a: a.published_at, reverse=True)
    return out[:limit]


class TradingViewNews:
    """Headlines from TradingView's own address. Market-wide for the window,
    or one symbol at a time."""

    name = "tradingview"
    official = False
    capabilities: tuple[str, ...] = ()
    READS_SYMBOL = True
    PAGES_BACK = False
    READS_CRYPTO = True
    MARKET_WIDE = True
    #: Asked about the reader's watch list (ingest/news_watch.py).
    WATCH_EVERY_S = 180.0

    def __init__(self, *, api_key: str | None = None, api_secret: str | None = None) -> None:
        pass

    def fetch(self, since: datetime, limit: int = 200, until: datetime | None = None,
              symbols: list[str] | None = None) -> list[Article]:
        floor = _epoch(since)
        if not symbols:
            from concurrent.futures import ThreadPoolExecutor

            def _fetch_tv(q: dict[str, str]) -> list[dict]:
                try:
                    return _tv_items(q)
                except Exception:
                    return []

            items: list[dict] = []
            seen_ids: set[str] = set()
            with ThreadPoolExecutor(max_workers=len(_TV_WIRE_QUERIES) + 1) as pool:
                f_rss = pool.submit(_direct_wire_rss_articles, floor)
                tv_futs = [pool.submit(_fetch_tv, q) for q in _TV_WIRE_QUERIES]
                for fut in tv_futs:
                    for it in fut.result():
                        ident = str(it.get("id") or "")
                        if ident and ident not in seen_ids:
                            seen_ids.add(ident)
                            items.append(it)
                rss_arts = f_rss.result() or []
            if not items:
                items = _tv_items({"market": "stock", "market_country": "US"})
            arts = tv_articles(items, floor - TV_LAG_S, max(limit, 400))
            # Merge direct 60s-cached press-wire RSS ahead of TradingView duplicates
            merged: list[Article] = []
            seen_url: set[str] = set()
            seen_norm: set[str] = set()
            for a in [*rss_arts, *arts]:
                nk = re.sub(r"[^a-z0-9]+", " ", (a.title or "").lower()).strip()[:90]
                uk = (a.url or "").split("?", 1)[0].rstrip("/").lower()
                if (uk and uk in seen_url) or (len(nk) >= 28 and nk in seen_norm):
                    continue
                if uk:
                    seen_url.add(uk)
                if len(nk) >= 28:
                    seen_norm.add(nk)
                merged.append(a)
            merged.sort(key=lambda a: a.published_at, reverse=True)
            return merged[:max(limit, 300)]
        out: list[Article] = []
        seen: set[str] = set()
        for raw in symbols:
            sym = str(raw or "").strip().upper()
            if not sym:
                continue
            if "-USD" in sym:
                # Crypto symbols use Yahoo Finance per-symbol RSS cleanly
                for a in yahoo_rss_articles(sym, floor, limit):
                    if a.id not in seen:
                        seen.add(a.id)
                        out.append(a)
                continue
            for a in tv_articles(self._symbol_items(sym), floor, limit, sym):
                if a.id not in seen:
                    seen.add(a.id)
                    out.append(a)
        return out[:limit]

    def _symbol_items(self, symbol: str) -> list[dict]:
        """One symbol's items. The exchange has to be named. Where the symbol
        list says exactly which it is, that one is asked and an empty answer
        means no news. Where it does not (the SEC's file writes NYSE, NYSE
        American and NYSE Arca all as "NYSE"; an unlisted symbol has none),
        each candidate is tried once and the one that answered is remembered;
        a symbol none answered for is left alone for six hours."""
        from alphadesk.config import listing_venue
        theirs = symbol.replace("-", ".")
        venue = listing_venue(symbol)
        mapped = _TV_VENUE.get(venue or "")
        if mapped and venue != "NYSE":
            return _tv_items({"symbol": f"{mapped}:{theirs}"})
        now = time.monotonic()
        with _tv_lock:
            known = _tv_exchange.get(symbol)
        if known and (known[1] or now - known[0] < _TV_UNKNOWN_S):
            return _tv_items({"symbol": f"{known[1]}:{theirs}"}) if known[1] else []
        for exchange in (("NYSE", "AMEX") if venue == "NYSE" else TV_EXCHANGES):
            items = _tv_items({"symbol": f"{exchange}:{theirs}"})
            if items:
                with _tv_lock:
                    _tv_exchange[symbol] = (now, exchange)
                return items
        with _tv_lock:
            _tv_exchange[symbol] = (now, None)
        return []


# ── Finviz ────────────────────────────────────────────────────────────────

_FV_STAMP = re.compile(r"^(?:(Today|[A-Z][a-z]{2}-\d{2}-\d{2})\s+)?(\d{1,2}:\d{2}[AP]M)$")


def finviz_rows(html: str, today: date) -> list[tuple[str, str, str, str]]:
    """(published, headline, link, publisher) for each row of a quote page's
    news table, newest first as the page lists them. Pure.

    THE DAY IS STATED ONCE AND CARRIED. The first row of a day reads "Today
    01:59PM" or "Dec-10-26 08:00PM"; the rows under it give the time alone.
    The clock is New York's. A row met before any day has been stated cannot
    be placed and is left out."""
    from bs4 import BeautifulSoup

    table = BeautifulSoup(html or "", "html.parser").find("table", id="news-table")
    if table is None:
        return []
    out: list[tuple[str, str, str, str]] = []
    day: date | None = None
    for tr in table.find_all("tr"):
        cell, link = tr.find("td"), tr.find("a", class_="tab-link-news")
        if cell is None or link is None:
            continue
        m = _FV_STAMP.match(" ".join(cell.get_text(" ").split()))
        if not m:
            continue
        if m.group(1):
            try:
                day = today if m.group(1) == "Today" else datetime.strptime(m.group(1), "%b-%d-%y").date()
            except ValueError:
                day = None
        if day is None:
            continue
        clock = datetime.strptime(m.group(2), "%I:%M%p").time()
        at = datetime.combine(day, clock, tzinfo=NEW_YORK).astimezone(timezone.utc)
        title = " ".join(link.get_text(" ").split())
        href = str(link.get("href") or "").strip()
        if href.startswith("/"):
            href = "https://finviz.com" + href
        if not title or not href.startswith("http"):
            continue
        right = tr.find("div", class_="news-link-right")
        publisher = " ".join((right.get_text(" ") if right else "").split()).strip("() ")
        out.append((at.isoformat(timespec="seconds"), title, href, publisher or "Finviz"))
    return out


class FinvizNews:
    """One company's headlines from its Finviz quote page, with the
    publishers' own links. It cannot fill the window: a page is one symbol."""

    name = "finviz"
    official = False
    capabilities: tuple[str, ...] = ()
    READS_SYMBOL = True
    PAGES_BACK = False
    READS_CRYPTO = False
    #: One page per company — cannot fill the market-wide window, so the poll
    #: skips it and leaves its error state to news_watch and symbol opens.
    MARKET_WIDE = False
    WATCH_EVERY_S = 180.0

    def __init__(self, *, api_key: str | None = None, api_secret: str | None = None) -> None:
        pass

    def fetch(self, since: datetime, limit: int = 200, until: datetime | None = None,
              symbols: list[str] | None = None) -> list[Article]:
        if not symbols:
            return []
        floor = since.astimezone(timezone.utc).isoformat(timespec="seconds") if since.tzinfo \
            else since.replace(tzinfo=timezone.utc).isoformat(timespec="seconds")
        today = datetime.now(NEW_YORK).date()
        out: list[Article] = []
        for raw in symbols:
            sym = str(raw or "").strip().upper()
            if not sym or "-USD" in sym:
                continue
            page, _ = _get(f"https://finviz.com/quote.ashx?t={quote(sym)}&p=d", "text/html")
            for at, title, href, publisher in finviz_rows(page, today):
                if at < floor:
                    continue
                out.append(Article(id="finviz-" + hashlib.sha1(href.encode()).hexdigest()[:16],
                                   title=title, url=href, published_at=at, symbols=[sym],
                                   source=publisher))
                if len(out) >= limit:
                    return out
        return out


# ── a web search, by the company's name ───────────────────────────────────

_JOINING = frozenset({"of", "and", "&", "the", "de", "la"})


def search_phrase(symbol: str) -> str | None:
    """What to search for to find news about a company: the two leading words
    of its name in quotes ("YSX Tech", "Ace Green"), or its one word with
    "stock" beside it (NVIDIA stock). The name is the one its broker lists it
    under where that differs from the SEC's, because that is the name it
    trades under now. None for a symbol with no company name (a coin) and for
    a fund, which a search by name cannot be about."""
    from alphadesk.config import company_names
    from alphadesk.ingest.related_funds import _FUND_WORDS
    from alphadesk.newsquery import _NAME_TAIL
    names = company_names(symbol)
    if not names or "-USD" in symbol.upper() or "/" in symbol:
        return None
    name = names[-1]
    if any(re.search(rf"(?<![a-z]){w}(?![a-z])", name.lower()) for w in _FUND_WORDS):
        return None
    cut = _NAME_TAIL.search(name.upper())
    lead = [w.strip(".,;:()'\"") for w in (name[:cut.start()] if cut else name).split()]
    lead = [w for w in lead if w]
    if not lead:
        return None
    if len(lead) == 1:
        return f"{lead[0]} stock"
    take = 3 if lead[1].lower() in _JOINING and len(lead) > 2 else 2
    return '"' + " ".join(lead[:take]) + '"'


def _search_news(query: str) -> list[dict]:
    """DuckDuckGo's news results for a query from the last day: the page
    gives the token its results address wants, then the results are read."""
    page, _ = _get("https://duckduckgo.com/?" + urlencode({"q": query, "iar": "news", "ia": "news"}), "text/html")
    m = re.search(r"""vqd=["']?([\d-]+)""", page)
    if not m:
        raise ProviderError("the web search gave no token for its results")
    text, _ = _get("https://duckduckgo.com/news.js?" + urlencode(
        {"l": "us-en", "o": "json", "noamp": "1", "q": query, "vqd": m.group(1), "p": "-2", "df": "d"}),
        "application/json")
    try:
        results = json.loads(text).get("results") or []
    except (ValueError, AttributeError) as exc:
        raise ProviderError("the web search answered something that is not its results") from exc
    return [r for r in results if isinstance(r, dict)]


_NON_LATIN = re.compile(r"[\u0400-\u04ff\u0590-\u06ff\u0900-\u097f\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_NON_EN_WORDS = frozenset({
    "der", "die", "das", "und", "für", "mit", "von", "auf", "nach", "über", "aktie", "unternehmen",
    "les", "des", "une", "pour", "dans", "avec", "sur", "par", "est", "sont", "bourse", "résultats",
    "los", "las", "una", "para", "por", "con", "del", "sobre", "acciones", "empresa", "trimestre",
    "uma", "com", "para", "pelo", "ações", "receita", "lucro",
    "della", "degli", "delle", "nella", "azioni", "ricavi",
})


def is_likely_english(title: str, summary: str = "", source: str = "") -> bool:
    """FILTER NON-ENGLISH WEB-SEARCH NOISE (2026-12-13; source check 2026-12-17):
    drop stories carrying non-Latin scripts (in title, summary, or source name)
    or clearly non-English function words. Pure, zero external calls."""
    if source and _NON_LATIN.search(source):
        return False
    text = f"{title} {summary[:200]}".strip()
    if not text:
        return False
    if _NON_LATIN.search(text):
        return False
    words = re.findall(r"[a-zA-Z\u00c0-\u017f]{2,}", text.lower())
    if len(words) >= 4:
        hits = sum(1 for w in words if w in _NON_EN_WORDS)
        if hits >= 2 and hits / len(words) >= 0.18:
            return False
    return True


def search_articles(results: list[dict], floor: float, limit: int, symbol: str) -> list[Article]:
    """Search results as stories about `symbol`, newest first. Pure. Whether
    a headline really names the company is judged where every symbol ask is
    judged (ingest/news.py), not here."""
    out: list[Article] = []
    for r in results:
        try:
            at = float(r.get("date") or 0)
        except (TypeError, ValueError):
            continue
        title, url = _plain(str(r.get("title") or "")), str(r.get("url") or "").strip()
        summary = _plain(str(r.get("excerpt") or ""))[:4000]
        src = str(r.get("source") or "web search")
        if at < floor or not title or not url.startswith("http"):
            continue
        if not is_likely_english(title, summary, src):
            continue
        if is_quote_page(title, url, src):
            continue
        out.append(Article(id="websearch-" + hashlib.sha1(url.encode()).hexdigest()[:16], title=title, url=url,
                           published_at=_iso(at), symbols=[symbol],
                           summary=summary,
                           source=src))
    out.sort(key=lambda a: a.published_at, reverse=True)
    return out[:limit]


_GENERIC_QUOTE_SPAM = re.compile(
    r"(?:stock price,\s*news|stock\s+(?:quote|price)\s+(?:today|forecast|overview|history|chart|&)|"
    r"stock\s+price\s+and\s+(?:chart|quote|forecast|news)|"
    r"stock\s+news\s+today:\s*latest\s+updates|"
    r"price\s+today\s*\|\s*quotes|"
    r"latest\s+stock\s+price,\s*analysis,\s*news|"
    r"share\s+price,\s*news|"
    r"share\s+price.*(?:stock\s+news|&\s*updates)|"
    r"should\s+you\s+buy\b)",
    re.I,
)

_QUOTE_PAGE_URL = re.compile(
    r"(?:marketwatch\.com/investing/(?:stock|fund|etf)/|"
    r"finance\.yahoo\.com/quote/|"
    r"stockanalysis\.com/(?:stocks|etf)/[^/]+/?(?:\?|$)|"
    r"quantisnow\.com/(?:ticker|company)/|"
    r"investing\.com/equities/[^/]+/?(?:\?|$)|"
    r"tradingview\.com/symbols/[^/]+/?(?:\?|$)|"
    r"stocktwits\.com/symbol/|"
    r"tipranks\.com/stocks/[^/]+/?(?:\?|$)|"
    r"marketbeat\.com/stocks/[^/]+/[^/]+/?(?:\?|$)|"
    r"barrons\.com/market-data/stocks/|"
    r"wsj\.com/market-data/quotes/|"
    r"cnbc\.com/quotes/|"
    r"nasdaq\.com/market-activity/stocks/[^/]+/?(?:\?|$))",
    re.I,
)

_BARE_CORP_END = re.compile(
    r"\b(?:cl(?:ass)?\.?\s+[a-z]|common\s+stock|ordinary\s+shares?|"
    r"inc\.?|corp\.?|corporation|ltd\.?|limited|plc|llc|l\.p\.|n\.v\.|s\.a\.|adr|ads)\s*$",
    re.I,
)

_NEWS_SIGNAL_WORDS = re.compile(
    r"\b(?:files?|filed|filing|reports?|reported|announces?|announced|launches?|launched|"
    r"signs?|signed|wins?|won|surges?|surged|jumps?|jumped|drops?|dropped|falls?|fell|"
    r"rises?|rose|cuts?|raises?|raised|buys?|bought|sells?|sold|acquires?|acquired|"
    r"merges?|merged|approves?|approved|plans?|names?|named|appoints?|appointed|"
    r"beats?|misses?|missed|guides?|guided|offers?|offered|prices?|priced|closes?|closed|"
    r"halted|receives?|received|secures?|secured|expands?|partners?|enters?|completes?|"
    r"declares?|issues?|issued|rallies|plunges?|soars?|slides?|sinks?|gains?|loses?|"
    r"to|in|for|with|after|amid|on|from|over|up|down|why|how)\b",
    re.I,
)


def is_quote_page(title: str, url: str = "", source: str = "") -> bool:
    """True when a search result is a static stock-quote/lookup landing page
    rather than an actual news article (2026-12-15, caught on CGTL returning
    MarketWatch 'Creative Global Technology Holdings Ltd. Cl A' and Quantisnow
    'Creative Global Technology (CGTL) stock price, news and earnings'). Pure."""
    t = (title or "").strip()
    u = (url or "").strip()
    if u and _QUOTE_PAGE_URL.search(u):
        return True
    if not t:
        return True
    if _GENERIC_QUOTE_SPAM.search(t):
        return True
    # Bare company-name-only title (e.g. "Creative Global Technology Holdings Ltd. Cl A"):
    # short, no punctuation/figures typical of headlines, ends with a legal/share-class
    # suffix, and contains no news verbs/connectors.
    if (
        len(t) <= 85
        and not any(ch in t for ch in (":", "|", "?", "!", "$", "%", "—", "–"))
        and _BARE_CORP_END.search(t)
        and not _NEWS_SIGNAL_WORDS.search(t)
    ):
        return True
    return False


def _rss_pub_epoch(raw: str | None) -> float:
    if not raw:
        return 0.0
    try:
        dt = email.utils.parsedate_to_datetime(raw.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0


def _tavily_key() -> str:
    return (os.environ.get("TAVILY_API_KEY") or "").strip()


def tavily_articles(query: str, floor: float, limit: int, symbol: str, *, days: int = 7) -> list[Article]:
    """Tier 1 (optional, 1,000 free searches/mo): Tavily news search API over
    plain JSON HTTP. Returns [] when TAVILY_API_KEY is unset."""
    key = _tavily_key()
    if not key or not query.strip():
        return []
    body = json.dumps({
        "api_key": key,
        "query": query.strip(),
        "topic": "news",
        "days": max(1, min(int(days), 14)),
        "max_results": max(1, min(int(limit), 10)),
        "search_depth": "basic",
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.tavily.com/search", data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    out: list[Article] = []
    now_ts = time.time()
    for r in (data.get("results") or []):
        if not isinstance(r, dict):
            continue
        title = _plain(str(r.get("title") or ""))
        url = str(r.get("url") or "").strip()
        summary = _plain(str(r.get("content") or ""))[:4000]
        if not title or not url.startswith("http") or not is_likely_english(title, summary) or is_quote_page(title, url):
            continue
        at = _rss_pub_epoch(r.get("published_date"))
        if not at:
            try:
                raw_d = str(r.get("published_date") or "").strip()
                if raw_d:
                    at = datetime.fromisoformat(raw_d.replace("Z", "+00:00")).timestamp()
            except ValueError:
                at = 0.0
        if at and at < floor:
            continue
        pub_ts = at or now_ts
        host = (urlparse(url).hostname or "").replace("www.", "") or "tavily"
        out.append(Article(
            id="tavily-" + hashlib.sha1(url.encode()).hexdigest()[:16],
            title=title, url=url, published_at=_iso(pub_ts),
            symbols=[symbol], summary=summary, source=host,
        ))
    out.sort(key=lambda a: a.published_at, reverse=True)
    return out[:limit]


def parse_yahoo_rss(xml_text: str | bytes, floor: float, limit: int, symbol: str) -> list[Article]:
    """Parse Yahoo Finance per-symbol RSS XML into Articles. Pure."""
    if not xml_text:
        return []
    root = ET.fromstring(xml_text)
    out: list[Article] = []
    for it in root.findall(".//item"):
        title = _plain(it.findtext("title") or "")
        url = (it.findtext("link") or "").strip()
        summary = _plain(it.findtext("description") or "")[:4000]
        at = _rss_pub_epoch(it.findtext("pubDate"))
        if not title or not url.startswith("http") or (at and at < floor):
            continue
        if not is_likely_english(title, summary):
            continue
        out.append(Article(
            id="yahoorss-" + hashlib.sha1(url.encode()).hexdigest()[:16],
            title=title, url=url, published_at=_iso(at or time.time()),
            symbols=[symbol], summary=summary, source="Yahoo Finance",
        ))
    out.sort(key=lambda a: a.published_at, reverse=True)
    return out[:limit]


def yahoo_rss_articles(symbol: str, floor: float, limit: int) -> list[Article]:
    """Tier 2 ($0, ~150 ms, ~1-5 min freshness, exact ticker): Yahoo Finance
    per-symbol RSS feed over plain HTTP."""
    sym = (symbol or "").upper().strip()
    if not sym:
        return []
    q_sym = f"{sym}=X" if len(sym) == 6 and sym.isalpha() and sym[:3] in ("EUR", "USD", "GBP", "AUD", "NZD", "CAD", "CHF", "JPY") else sym
    url = "https://feeds.finance.yahoo.com/rss/2.0/headline?" + urlencode({"s": q_sym, "region": "US", "lang": "en-US"})
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml,application/xml"})
    with urllib.request.urlopen(req, timeout=8.0) as resp:
        raw = resp.read()
    return parse_yahoo_rss(raw, floor, limit, sym)


def parse_google_news_rss(xml_text: str | bytes, floor: float, limit: int, symbol: str) -> list[Article]:
    """Parse Google News RSS XML into Articles, splitting 'Headline - Source'
    and dropping generic stock-quote/forecast pages. Pure."""
    if not xml_text:
        return []
    root = ET.fromstring(xml_text)
    out: list[Article] = []
    for it in root.findall(".//item"):
        raw_title = _plain(it.findtext("title") or "")
        url = (it.findtext("link") or "").strip()
        src_el = it.find("source")
        src = _plain(src_el.text or "") if src_el is not None else ""
        title = raw_title
        if " - " in raw_title:
            head, tail = raw_title.rsplit(" - ", 1)
            if head and tail:
                title = head.strip()
                if not src:
                    src = tail.strip()
        at = _rss_pub_epoch(it.findtext("pubDate"))
        if not title or not url.startswith("http") or (at and at < floor):
            continue
        if is_quote_page(title, url, src) or not is_likely_english(title, "", src):
            continue
        out.append(Article(
            id="gnrss-" + hashlib.sha1(url.encode()).hexdigest()[:16],
            title=title, url=url, published_at=_iso(at or time.time()),
            symbols=[symbol], summary="", source=src or "Google News",
        ))
    out.sort(key=lambda a: a.published_at, reverse=True)
    return out[:limit]


def google_news_rss_articles(query: str, floor: float, limit: int, symbol: str) -> list[Article]:
    """Tier 3 ($0, ~150 ms, 7-day window): Google News RSS over plain HTTP."""
    if not query.strip():
        return []
    q = f"{query.strip()} when:7d"
    url = "https://news.google.com/rss/search?" + urlencode({"q": q, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml,application/xml"})
    with urllib.request.urlopen(req, timeout=8.0) as resp:
        raw = resp.read()
    return parse_google_news_rss(raw, floor, limit, symbol)


_CORP_TAIL = re.compile(
    r"\b(?:class\s+[a-z]\s+)?(?:common|ordinary|voting|non-voting|depositary|american\s+depositary)\s+"
    r"(?:stock|shares?)\b|\b(?:inc\.?|corp\.?|corporation|ltd\.?|limited|plc|llc|l\.p\.|n\.v\.|s\.a\.|co\.?|holdings?|group)\b",
    re.I,
)


def mentions_subject(title: str, summary: str, symbol: str, company_name: str = "") -> bool:
    """STRICT RELEVANCE FILTER (2026-12-13; ALL-CAPS + possessive fix
    2026-12-17, caught on REED matching 'DANIEL REED', 'Reed Hastings', 'reed
    diffusers'): a web-search article for an equity must mention either the
    uppercase ticker (requiring delimiter on ALL-CAPS headlines) or the cleaned
    company name (preserving possessives like 'Reed's'). Pure."""
    t_str = title or ""
    blob = f"{t_str} {(summary or '')[:300]}"
    sym = (symbol or "").upper().strip()
    if sym and len(sym) >= 2:
        letters = [c for c in t_str if c.isalpha()]
        all_caps = len(letters) >= 12 and sum(1 for c in letters if c.isupper()) / len(letters) >= 0.65
        if all_caps:
            if re.search(rf"(?:[\(\$\>:]\s*|:\s*){re.escape(sym)}(?![A-Z0-9])", blob):
                return True
        elif re.search(rf"(?<![A-Z0-9]){re.escape(sym)}(?![A-Z0-9])", blob):
            return True
    cleaned = re.sub(r"[,.]+", " ", _CORP_TAIL.sub(" ", company_name or ""))
    cleaned = " ".join(cleaned.split()).strip()
    # Possessive brand names like "Reed's" -> accept "Reed's" / "Reeds" when
    # not a hyphenated or two-word person name ("Lou Reed's", "Bronson Reed's").
    m_poss = re.match(r"^([a-z]{3,})['’]s$", cleaned.lower())
    if m_poss:
        from alphadesk.ingest.news import _matches_possessive_brand
        return _matches_possessive_brand(m_poss.group(1), blob)
    if len(cleaned) >= 3 and re.search(rf"\b{re.escape(cleaned)}\b", blob, re.I):
        return True
    # Also check first two words when a name has 3+ words (e.g. "Z Squared Energy")
    words = cleaned.split()
    if len(words) >= 2:
        short = " ".join(words[:2])
        if len(short) >= 4 and re.search(rf"\b{re.escape(short)}\b", blob, re.I):
            return True
    return False


def tiered_web_search(
    query: str,
    symbol: str,
    floor: float,
    limit: int = 8,
    *,
    use_yahoo_ticker: bool = True,
    company_name: str = "",
    require_match: bool = False,
) -> list[Article]:
    """TIERED WEB NEWS FALLBACK (2026-12-13, replacing DuckDuckGo-only):
      1. Tavily news API (when TAVILY_API_KEY is configured — 1,000 free/mo)
      2. Yahoo Finance per-symbol RSS (~150 ms, ~1-5 min freshness, exact ticker)
      3. Google News RSS (7-day window, ~150 ms, broad small-cap coverage)
      4. DuckDuckGo news (last resort)
    When `require_match=True`, web-search hits (Tavily, Google News RSS, DDG)
    are kept only when they actually mention `symbol` or `company_name`."""
    target = min(3, max(1, limit))
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    out: list[Article] = []

    def _add(batch: list[Article], *, verify_subject: bool = False) -> None:
        for a in batch:
            if verify_subject and require_match and not mentions_subject(a.title, a.summary, symbol, company_name):
                continue
            ukey = a.url.split("?", 1)[0].rstrip("/").lower()
            tkey = re.sub(r"[^a-z0-9]+", " ", a.title.lower()).strip()[:80]
            if ukey in seen_urls or (tkey and tkey in seen_titles):
                continue
            seen_urls.add(ukey)
            if tkey:
                seen_titles.add(tkey)
            out.append(a)

    if _tavily_key():
        try:
            _add(tavily_articles(query, floor, limit, symbol), verify_subject=True)
        except Exception as exc:
            log.debug("tavily search failed (%s): %s", symbol, exc)

    if len(out) < target and use_yahoo_ticker and symbol:
        try:
            _add(yahoo_rss_articles(symbol, floor, limit), verify_subject=False)
        except Exception as exc:
            log.debug("yahoo rss failed (%s): %s", symbol, exc)

    if len(out) < target and query:
        try:
            _add(google_news_rss_articles(query, floor, limit, symbol), verify_subject=True)
        except Exception as exc:
            log.debug("google news rss failed (%s): %s", symbol, exc)

    if len(out) < target and query:
        try:
            _add(search_articles(_search_news(query), floor, limit, symbol), verify_subject=True)
        except Exception as exc:
            log.debug("duckduckgo news failed (%s): %s", symbol, exc)

    out.sort(key=lambda a: a.published_at, reverse=True)
    return out[:limit]


class WebSearchNews:
    """Tiered web/RSS news search (Tavily -> Yahoo RSS -> Google News RSS ->
    DuckDuckGo). Asked last when TradingView and Finviz found nothing recent."""

    name = "websearch"
    official = False
    capabilities: tuple[str, ...] = ("summaries",)
    READS_SYMBOL = True
    PAGES_BACK = False
    READS_CRYPTO = False
    MARKET_WIDE = False
    WATCH_EVERY_S = 1800.0
    #: Read by ingest/news.py and ingest/news_watch.py: only when the other
    #: sources left the symbol with no story from the last day.
    LAST_RESORT = True

    def __init__(self, *, api_key: str | None = None, api_secret: str | None = None) -> None:
        pass

    def fetch(self, since: datetime, limit: int = 200, until: datetime | None = None,
              symbols: list[str] | None = None) -> list[Article]:
        if not symbols:
            return []
        floor = _epoch(since)
        out: list[Article] = []
        for raw in symbols:
            sym = str(raw or "").strip().upper()
            phrase = search_phrase(sym) if sym else None
            if not sym:
                continue
            out.extend(tiered_web_search(phrase or f"{sym} stock", sym, floor, limit))
        return out[:limit]


register("news", TradingViewNews.name, TradingViewNews)
register("news", FinvizNews.name, FinvizNews)
register("news", WebSearchNews.name, WebSearchNews)

#: Every scraped NEWS source, by the name the registry knows it by. The
#: Account page reads it to offer a button where a keyed feed has a field.
SCRAPED_NEWS: dict[str, type] = {TradingViewNews.name: TradingViewNews,
                                 FinvizNews.name: FinvizNews,
                                 WebSearchNews.name: WebSearchNews}

#: The switch that is not a feed: reading the linked page when a story is
#: opened (ingest/pagereader.py). Kept with the feeds' switches because it is
#: the same kind of consent, and the same place to give it.
PAGE_READER = "pagereader"

#: What the Account page lists, in this order: the name, what it is called,
#: and what the reader is switching on.
SWITCHES: tuple[tuple[str, str, str], ...] = (
    ("tradingview", "TradingView headlines",
     "Reuters, Dow Jones, Benzinga and the press wires, market-wide and for your watch list. "
     "Up to ten minutes behind: their own cache is left alone."),
    ("finviz", "Finviz headlines",
     "The freshest list for one company at a time, with the publishers' own links: your board, "
     "the day's gainers, losers and most active, and halted stocks."),
    ("websearch", "Web search by company name",
     "A news search (DuckDuckGo), asked only when the two above have nothing from the last day "
     "for a symbol. Wide, and hours behind."),
    (PAGE_READER, "Read the linked page",
     "When you open a story that arrived as a headline alone, its page is fetched once and the "
     "article text kept with the story."),
)


def is_switch(name: str | None) -> bool:
    """True for a scraped news source or the page reader."""
    return bool(name) and (name in SCRAPED_NEWS or name == PAGE_READER)


__all__ = ["FinvizNews", "PAGE_READER", "SCRAPED_NEWS", "SWITCHES", "TradingViewNews", "WebSearchNews",
           "cache_rest_s", "finviz_rows", "is_switch", "search_articles", "search_phrase", "tv_articles",
           "tv_tickers"]
