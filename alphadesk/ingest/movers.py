"""Market movers by CATEGORY, from the user's own vendors (2026-09-13 — the
Yahoo screeners and the fixed Yahoo universes are gone).

Every category answers the same shape so one tile draws all of them:

    {category, label, change_label, source, note, floors, as_of,
     tabs: [{id, label, rows: [{symbol, display, name, price, change_pct,
                                volume, turnover, volatility, liquidity}]}]}

Where the rows come from:

  stocks      the user's screener vendor: Alpaca's most active and day's
              gainers and losers (free key), or Polygon's full snapshot.
  etfs        a broad list of the most traded ETFs priced on the user's
              quote vendor (Alpaca), or Polygon's snapshot.
  indices     market ETFs standing in for the indices — an index level is
              licensed data no free key carries — labelled as the funds.
  crypto      Alpaca's dollar coins, on its own venue's volume.
  currencies  FMP's quotes (paid), or Polygon's forex snapshot (paid).
  commodities the commodity funds the reader's Alpaca account can trade
              (gold, silver, oil, gas, grains, broad indices), priced as funds.
  options     Polygon's option snapshots, busiest contracts (paid).
  bonds       the US Treasury's daily par yield curve — public government
              data, keyless, the change in basis points.

Twenty-session volatility and average dollar volume come from the user's
daily bars (one request for the whole list). The reader's floors apply on
top. A category no connected vendor serves raises NeedsKey and the tile
shows the key that would fill it. Payloads are cached per user — one user's
keyed answer is never served to another — and rebuilt behind the cached
copy once past their lifetime.
"""

from __future__ import annotations

import csv
import io
import logging
import math
import re
import threading
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from alphadesk.config import session_label
from alphadesk.providers.base import NeedsKey

log = logging.getLogger("alphadesk.movers")

_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()
_inflight: dict[str, threading.Event] = {}

CATEGORIES: dict[str, str] = {
    "stocks": "Stocks", "etfs": "ETFs", "indices": "Market ETFs", "crypto": "Crypto",
    "currencies": "Currencies", "commodities": "Commodities", "options": "Options", "bonds": "Treasury yields",
}
CHANGE_LABEL = {"crypto": "24h", "bonds": "1D bp"}

TTL_S = {"stocks": 30, "crypto": 30, "indices": 30, "etfs": 60, "currencies": 120, "commodities": 30, "options": 120, "bonds": 900}
# How long a request past the lifetime waits for the rebuild before it takes
# the old payload (2026-09-15). Handing the old copy back at once and
# rebuilding behind it meant the tile, which asks every 30 seconds, showed a
# list a whole cycle late: measured at 61 seconds old on arrival while
# Alpaca's screener had updated 30 seconds before. A rebuild takes 0.2-1.1s.
# How long a request waits for a stale list's refresh before answering with
# the previous one. It was 2.0: any visit more than a category's TTL after
# the last one sat for the whole refresh — measured 1.5s for stock movers and
# 1.1s for ETFs on every return to Markets (2026-09-16). A list half a
# minute old answers at once; a fast vendor still lands inside this window,
# and a slow one's rebuild is there for the tile's next poll.
REFRESH_WAIT_S = 0.25
# A list the vendor marked as still filling in (Alpaca's gainers and losers
# before the dollar-volume pool is first built, 2026-09-17) is kept this long
# instead of the category's lifetime, so the full list replaces it in seconds.
FILLING_TTL_S = 3

STATS_DAYS = 20
# Reaching a PAST session's twenty sessions means asking for more than twenty,
# because `daily_history` has no end date — it answers the last N ending NOW.
# The stepper the app offers stops two sessions back, but the endpoint takes
# any date and the calendar lists twelve, so this leaves room for all of them.
SESSION_STATS_SLACK = 15
STOCK_MIN_PRICE = 5.0
STOCK_MIN_TURNOVER = 1_000_000
# STOCKS OPEN ON A LOWER FLOOR THAN FUNDS AND COINS (2026-12-12, the owner's
# call). With the paid data plan gone the stock lists are Alpaca's screener's
# own short ones (the top fifty gainers and losers), and $5 and $1M turnover
# left six gainers and three losers on a quiet evening. Measured the same
# evening on the same screener: $2 and $250K left 14 and 4, $1 and $100K left
# 19 and 7, no floor 27 and 26 down to $0.008. Funds and coins keep the
# shared floor, and a floor set on the tile still wins.
STOCKS_DEFAULT_FLOOR = (2.0, 250_000)

DEFAULT_FLOORS: dict[str, tuple[float, float]] = {
    "stocks": STOCKS_DEFAULT_FLOOR, "etfs": (STOCK_MIN_PRICE, STOCK_MIN_TURNOVER),
    "crypto": (0.0, STOCK_MIN_TURNOVER), "options": (0.0, 0.0), "indices": (0.0, 0.0),
    "bonds": (0.0, 0.0), "currencies": (0.0, 0.0),
    # A fixed list of large funds: no floor would remove one, and a reader
    # asking for commodities wants every one the account can trade.
    "commodities": (0.0, 0.0),
}


def _f(v: Any) -> Optional[float]:
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def _row(symbol: str, price, change_pct, volume=None, name: str | None = None, display: str | None = None,
         turnover_is_volume: bool = False) -> dict:
    chg = _f(change_pct)
    p, v = _f(price), int(_f(volume) or 0)
    return {"symbol": symbol, "display": display or symbol, "name": name,
            "price": p, "change_pct": round(chg, 2) if chg is not None else None,
            "volume": v, "turnover": (v if turnover_is_volume else (p or 0) * v),
            "volatility": None, "liquidity": None, "spark": []}


def tabs_from_list(rows: list[dict], with_active: bool = True) -> list[dict]:
    """The list as given, then by volume, then by change either way. Pure."""
    priced = [r for r in rows if r["price"] is not None]
    tabs: list[dict] = [{"id": "all", "label": "All", "rows": priced}]
    if with_active and any(r["volume"] for r in priced):
        tabs.append({"id": "most_active", "label": "Active", "rows": sorted(priced, key=lambda r: -r["volume"])})
    changed = [r for r in priced if r["change_pct"] is not None]
    tabs.append({"id": "gainers", "label": "Gainers", "rows": sorted([r for r in changed if r["change_pct"] > 0], key=lambda r: -r["change_pct"])})
    tabs.append({"id": "losers", "label": "Losers", "rows": sorted([r for r in changed if r["change_pct"] < 0], key=lambda r: r["change_pct"])})
    return tabs


def periods_a_year(dates: list[str]) -> int:
    """How many bars a year a daily series has, read from its own dates:
    currencies trade from Sunday evening to Friday, so a year is neither 252
    sessions nor 365 days. 252 when the dates cannot tell. Pure."""
    ds = sorted(date.fromisoformat(d[:10]) for d in dates if d)
    span = (ds[-1] - ds[0]).days if len(ds) > 1 else 0
    return round(365 * (len(ds) - 1) / span) if span > 0 else 252


def stats_from_bars(closes: list[float], volumes: list[float], periods: int = 252) -> dict:
    """{volatility, liquidity} from daily closes and volumes, oldest first.
    Volatility is the annualised standard deviation of daily log returns
    over the last STATS_DAYS sessions, in percent, None under six returns —
    annualised over `periods` a year: 252 sessions for stocks, 365 days for
    coins, which trade every day;
    liquidity the mean of close × volume over the same window, None when
    there is no volume at all."""
    cs = [c for c in closes if c is not None and c > 0][-(STATS_DAYS + 1):]
    rets = [math.log(cs[i] / cs[i - 1]) for i in range(1, len(cs))]
    vol = None
    if len(rets) >= 6:
        mean = sum(rets) / len(rets)
        var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
        vol = math.sqrt(var) * math.sqrt(periods) * 100
    pairs = [(c, v) for c, v in zip(closes, volumes) if c is not None and v is not None][-STATS_DAYS:]
    dollars = [c * v for c, v in pairs if v > 0]
    liq = (sum(dollars) / len(dollars)) if dollars else None
    return {"volatility": round(vol, 1) if vol is not None else None,
            "liquidity": round(liq) if liq is not None else None}


def _money(v: float) -> str:
    if v >= 1e9:
        return f"${v / 1e9:g}B"
    if v >= 1e6:
        return f"${v / 1e6:g}M"
    if v >= 1e3:
        return f"${v / 1e3:g}K"
    return f"${v:g}"


def floors_note(min_price: float, min_turnover: float, min_liquidity: float = 0.0, min_volatility: float = 0.0) -> Optional[str]:
    parts = []
    if min_price > 0:
        parts.append(f"≥ {_money(min_price)}")
    if min_turnover > 0:
        parts.append(f"≥ {_money(min_turnover)} turnover")
    if min_liquidity > 0:
        parts.append(f"liq ≥ {_money(min_liquidity)}")
    if min_volatility > 0:
        parts.append(f"vol ≥ {min_volatility:g}%")
    return " · ".join(parts) or None


def apply_floors(tabs: list[dict], min_price: float, min_turnover: float,
                 min_liquidity: float = 0.0, min_volatility: float = 0.0) -> None:
    """Drop, in place, every row under the floors. A row with no figure
    passes a floor of zero and fails any other — except a row whose volume
    the vendor sent and was discarded as a data error (`volume_suspect`): the
    turnover floor does not apply to it, so a coin is not dropped for the
    vendor's mistake."""
    if min_price <= 0 and min_turnover <= 0 and min_liquidity <= 0 and min_volatility <= 0:
        return
    for t in tabs:
        t["rows"] = [r for r in t["rows"]
                     if r["price"] is not None and r["price"] >= min_price
                     and (min_turnover <= 0 or r.get("volume_suspect") or (r.get("turnover") or 0) >= min_turnover)
                     and (min_liquidity <= 0 or (r.get("liquidity") or 0) >= min_liquidity)
                     and (min_volatility <= 0 or (r.get("volatility") or 0) >= min_volatility)]


# ── the one keyless category: Treasury yields ─────────────────────────────

_TREASURY_URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
                 "{year}/all?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv")
_TREASURY_TTL_S = 3600
_treasury_cache: tuple[float, list[dict]] = (0.0, [])
_MATURITIES = {"1 Mo": "1-month bill", "2 Mo": "2-month bill", "3 Mo": "3-month bill", "6 Mo": "6-month bill",
               "1 Yr": "1-year", "2 Yr": "2-year note", "3 Yr": "3-year note", "5 Yr": "5-year note",
               "7 Yr": "7-year note", "10 Yr": "10-year note", "20 Yr": "20-year bond", "30 Yr": "30-year bond"}


def yield_volatility(yields: list[float]) -> float | None:
    """A yield's volatility in basis points a year: the standard deviation of
    its last STATS_DAYS daily changes, times the square root of 252 — the
    usual measure for rates, where a percentage of a percentage means
    little. None under six changes. Oldest first. Pure."""
    ys = [y for y in yields if y is not None][-(STATS_DAYS + 1):]
    ch = [(ys[i] - ys[i - 1]) * 100 for i in range(1, len(ys))]
    if len(ch) < 6:
        return None
    mean = sum(ch) / len(ch)
    var = sum((c - mean) ** 2 for c in ch) / (len(ch) - 1)
    return round(math.sqrt(var) * math.sqrt(252), 1)


def treasury_rows(csv_text: str) -> list[dict]:
    """The par yield curve CSV → one row per maturity: the latest yield, its
    change from the day before in basis points, and its volatility in basis
    points a year from the year's daily curve (2026-09-19). A point on the
    curve has no traded volume, so there is no liquidity. Pure."""
    days = list(csv.DictReader(io.StringIO(csv_text)))
    if len(days) < 1:
        return []
    days.sort(key=lambda r: datetime.strptime(r["Date"], "%m/%d/%Y"), reverse=True)
    last, prev = days[0], (days[1] if len(days) > 1 else {})
    out = []
    for col, label in _MATURITIES.items():
        y, p = _f(last.get(col)), _f(prev.get(col))
        if y is None:
            continue
        bp = round((y - p) * 100, 1) if p is not None else None
        history = [_f(d.get(col)) for d in reversed(days)]
        out.append({"symbol": f"UST{col.replace(' ', '').upper()}", "display": col, "name": label, "price": y,
                    "change_pct": bp, "volume": 0, "turnover": 0, "volatility": yield_volatility(history), "liquidity": None,
                    "spark": [], "as_of": datetime.strptime(last["Date"], "%m/%d/%Y").date().isoformat()})
    return out


def _treasury_csv(year: int) -> str:
    """One year's par yield curve file. Kept in the store (2026-10-07): the
    store's copy while under an hour old, else the Treasury's (kept), else
    the store's copy however old when the Treasury cannot be reached. Public
    data, so one copy serves every reader."""
    from alphadesk.ledger import store
    url = _TREASURY_URL.format(year=year)
    kept = None
    try:
        kept = store.sec_document_get(url)
    except Exception as exc:
        log.debug("kept yield curve unreadable: %s", exc)
    if kept and time.time() - kept[1] < _TREASURY_TTL_S:
        return kept[0].decode("utf-8", "replace")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "AlphaDesk/1.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read()
    except Exception:
        if kept:
            log.info("yield curve from the kept copy (%.0f h old): the Treasury was not reachable",
                     (time.time() - kept[1]) / 3600)
            return kept[0].decode("utf-8", "replace")
        raise
    if treasury_rows(raw.decode("utf-8", "replace")):
        try:
            store.sec_document_put(url, "treasury_curve", raw)
        except Exception as exc:
            log.debug("yield curve not kept: %s", exc)
    return raw.decode("utf-8", "replace")


def _treasury() -> dict:
    global _treasury_cache
    ts, rows = _treasury_cache
    if not rows or time.time() - ts > _TREASURY_TTL_S:
        year = date.today().year
        rows = treasury_rows(_treasury_csv(year))
        if len(rows) < 2 and date.today().month == 1:
            rows = treasury_rows(_treasury_csv(year - 1))
        _treasury_cache = (time.time(), rows)
    return {"tabs": tabs_from_list([dict(r) for r in rows], with_active=False), "source": "treasury"}


# ── assembly ──────────────────────────────────────────────────────────────


def _normalize_tabs(got: dict, category: str) -> list[dict]:
    coin = category == "crypto"
    tabs: list[dict] = []
    for t in got.get("tabs") or []:
        rows = []
        for r in t.get("rows") or []:
            row = _row(r["symbol"], r.get("price"), r.get("change_pct"), r.get("volume"), name=r.get("name"),
                       # A coin's volume is in coins, so its turnover is price × volume.
                       display=r.get("display") or (r["symbol"].split("-")[0] if coin else r["symbol"]))
            # An option row keeps its underlying and expiry: a click opens the
            # chain there, and without them the row opened nothing.
            for k in ("volatility", "liquidity", "open_interest", "underlying", "expiry", "volume_suspect",
                      # A price struck outside the regular session, and the
                      # closed session's own move (2026-09-22).
                      "extended", "regular_pct", "extended_at",
                      # A commodity fund's group, and a token's change window (2026-11-23).
                      "group", "change_basis"):
                if r.get(k) is not None:
                    row[k] = r[k]
            # A vendor's own figure wins: an option's premium, or the dollar
            # volume tab's volume × volume-weighted price.
            if r.get("turnover") is not None:
                row["turnover"] = r["turnover"]
            rows.append(row)
        tabs.append({"id": t["id"], "label": t["label"], "rows": rows})
    return tabs


def _enrich_stats(router, tabs: list[dict], category: str, venue: bool = False) -> None:
    if category == "crypto":
        _enrich_coins(router, tabs, venue)
        return
    if category == "currencies":
        _enrich_currencies(router, tabs)
        return
    if category not in ("stocks", "etfs", "indices", "commodities"):
        return
    syms = sorted({r["symbol"] for t in tabs for r in t["rows"] if r.get("volatility") is None})
    if category == "commodities":
        # A gold token rides the commodity list (2026-11-23): its twenty days
        # are coin bars, a year of them 365 (it trades every day). Never sent
        # to the stock bars, where one coin symbol fails the whole request.
        coins = [s for s in syms if s.endswith("-USD")]
        syms = [s for s in syms if not s.endswith("-USD")]
        if coins:
            try:
                cbars = router.get("crypto_daily_history", coins, STATS_DAYS + 1) or {}
            except Exception as exc:
                log.debug("commodity tokens: no daily bars (%s)", exc)
                cbars = {}
            for t in tabs:
                for r in t["rows"]:
                    b = cbars.get(r["symbol"])
                    if b and r.get("volatility") is None:
                        r["volatility"] = stats_from_bars([x["close"] for x in b], [x["volume"] for x in b],
                                                          periods=365)["volatility"]
    if not syms:
        return
    bars = adjust_for_spin_offs(router, router.get("daily_history", syms, STATS_DAYS + 1) or {})
    for t in tabs:
        for r in t["rows"]:
            b = bars.get(r["symbol"])
            if b and r.get("volatility") is None:
                st = stats_from_bars([x["close"] for x in b], [x["volume"] for x in b])
                r["volatility"], r["liquidity"] = st["volatility"], st["liquidity"]


def _enrich_session_stats(router, tabs: list[dict], day: str) -> None:
    """Volatility and liquidity AS OF a past session, not as of now.

    Both figures describe the twenty sessions ENDING on the day being read,
    which is the only window that means anything beside that day's move.
    The live figures end today; hanging them on a row from the 24th would
    date the number to a window that row never lived in — which is why this
    column was left empty when a past session shipped (#87). Empty was the
    wrong answer: this project's own rule is that a column which cannot be
    filled is DROPPED, and one that can be filled should be.

    `daily_history` takes a COUNT and answers the sessions ending now, with
    no end date, so this asks for enough of them to still hold twenty that
    end on `day` and drops every bar after it. No provider change: the seam
    is untouched, at the cost of a slightly wider window on one request.

    A symbol left with too few closes gets None back from stats_from_bars
    and its row shows a dash — the honest answer for a listing that had
    barely traded by then, and the same one the live column gives.
    """
    syms = sorted({r["symbol"] for t in tabs for r in t["rows"] if r.get("volatility") is None})
    if not syms:
        return
    try:
        # Fully adjusted first, so a spin-off inside the twenty sessions is not
        # read as a crash (Corteva's volatility read 644%); split-only otherwise.
        bars = (_adjusted_history(router, syms, STATS_DAYS + 1 + SESSION_STATS_SLACK)
                or router.get("daily_history", syms, STATS_DAYS + 1 + SESSION_STATS_SLACK) or {})
    except Exception as exc:
        # A FIGURE WE CANNOT COMPUTE IS A DASH, NEVER A FAILED LIST. The
        # reader asked for the day's movers; the two statistics columns ride
        # along, and a vendor refusing them must not take the movers with it.
        log.debug("session movers: no daily history for the statistics columns (%s)", exc)
        return
    bars = adjust_for_spin_offs(router, bars)
    ny = ZoneInfo("America/New_York")
    for t in tabs:
        for r in t["rows"]:
            # The stamps are UTC and the session is a New York day, so the
            # comparison converts first — the same trap the agent's one-day
            # chart filter hit (mcp_server.price_chart).
            kept = [b for b in (bars.get(r["symbol"]) or [])
                    if b.get("ts") and b["ts"].astimezone(ny).date().isoformat() <= day]
            if not kept:
                continue
            st = stats_from_bars([b["close"] for b in kept], [b["volume"] for b in kept])
            r["volatility"], r["liquidity"] = st["volatility"], st["liquidity"]

def _enrich_currencies(router, tabs: list[dict]) -> None:
    """A pair's volatility from its last twenty daily closes (2026-09-19),
    annualised by the bars a year its own dates show. No liquidity: currency
    trading has no consolidated volume, and a vendor's figure is its own
    feed's tick count."""
    pairs = sorted({r["symbol"] for t in tabs for r in t["rows"]})
    bars = (router.get("fx_daily_history", pairs, STATS_DAYS + 1) or {}) if pairs else {}
    for t in tabs:
        for r in t["rows"]:
            b = bars.get(r["symbol"])
            if b and r.get("volatility") is None:
                r["volatility"] = stats_from_bars([x["close"] for x in b], [None] * len(b),
                                                  periods=periods_a_year([x["date"] for x in b]))["volatility"]


def _enrich_coins(router, tabs: list[dict], venue: bool) -> None:
    """Coins' volatility and liquidity (2026-09-19, the owner's request).
    Volatility from the last twenty DAILY closes, annualised over 365 days.
    Liquidity: the twenty-day mean of close × volume ON ALPACA'S VENUE — Bitcoin about $1.2M a day there against
    tens of billions worldwide, so the payload marks it and the column says
    so (the owner's pick of three, 2026-09-19: fill it, labelled)."""
    syms = sorted({r["symbol"] for t in tabs for r in t["rows"]})
    bars = (router.get("crypto_daily_history", syms, STATS_DAYS + 1) or {}) if syms else {}
    for t in tabs:
        for r in t["rows"]:
            b = bars.get(r["symbol"])
            st = stats_from_bars([x["close"] for x in b], [x["volume"] for x in b], periods=365) if b else {}
            if r.get("volatility") is None:
                r["volatility"] = st.get("volatility")
            if venue:
                r["liquidity"] = st.get("liquidity")
            elif r.get("liquidity") is None:
                r["liquidity"] = r["turnover"] or None


# ── funds and stocks ──────────────────────────────────────────────────────

# Words a fund's own name carries when no fund list is at hand. The list is
# FMP's (etf_symbols); this is the fallback for a reader without it, and it
# errs toward calling a fund a stock: "Invesco QQQ Trust, Series 1" says
# neither ETF nor fund, so the fund families are named too.
_FUND_NAME = re.compile(
    r"\b(ETF|ETN|ETP)s?\b|\bTrust,? Series\b|^(iShares|SPDR|State Street SPDR|Vanguard|ProShares|Direxion|"
    r"GraniteShares|Tradr|Defiance|T-Rex|Leverage Shares|YieldMax|Roundhill|Grayscale|MicroSectors)\b",
    re.IGNORECASE)

_fund_lists: dict[str, tuple[float, Optional[frozenset[str]]]] = {}
FUND_LIST_KEEP_S = 86400
FUND_LIST_RETRY_S = 600


def fund_list(router) -> Optional[frozenset[str]]:
    """The reader's vendor's list of fund symbols, or None when no connected
    vendor carries one. Kept a day per reader; a missing list is asked
    again after ten minutes, so a key added later is noticed."""
    owner = router.owner or ""
    with _lock:
        hit = _fund_lists.get(owner)
    if hit and time.time() - hit[0] < (FUND_LIST_KEEP_S if hit[1] is not None else FUND_LIST_RETRY_S):
        return hit[1]
    try:
        got = router.get("etf_symbols")
    except Exception as exc:                 # a vendor failure is not a verdict
        log.debug("fund list: %s", exc)
        return hit[1] if hit else None
    got = frozenset(got) if got else None
    with _lock:
        _fund_lists[owner] = (time.time(), got)
    return got


def is_fund(row: dict, funds: Optional[frozenset[str]]) -> bool:
    """Whether a movers row is a fund: by the vendor's list when there is
    one, by its name otherwise."""
    if funds is not None:
        return row["symbol"].upper() in funds
    return bool(_FUND_NAME.search(row.get("name") or ""))


def split_funds(tabs: list[dict], keep: str, funds: Optional[frozenset[str]]) -> None:
    """In place: `keep` "only" leaves the funds, "exclude" the rest (2026-09-15
    — Alpaca's most-active list mixed leveraged ETFs in with stocks, about
    half its rows). Order is kept. Pure given `funds`."""
    for t in tabs:
        t["rows"] = [r for r in t["rows"] if is_fund(r, funds) == (keep == "only")]


def _build(router, key: str, cat: str, top: int, mp: float, ml_floor: tuple[Optional[float], float, float]) -> dict:
    from alphadesk.providers.catalogue import MOVER_SURFACE
    mt_asked, ml, mv = ml_floor
    d_price, d_turn = DEFAULT_FLOORS.get(cat, (0.0, 0.0))
    if cat == "bonds":
        got = _treasury()
        source = "treasury"
        tabs = got["tabs"]
    else:
        got = router.ask("category_movers", cat, max(top, 50), surface=MOVER_SURFACE[cat])
        source = got.get("source") or router.answered_by
        tabs = _normalize_tabs(got, cat)
        if got.get("funds") in ("only", "exclude"):
            split_funds(tabs, got["funds"], fund_list(router))
        if cat in LIVE_CHECKED:
            _verify_live_extremes(router, tabs)
    # A vendor whose volume is one venue's (Alpaca's crypto: Bitcoin about
    # $1.2M a day there, 2026-09-15) cannot meet a market-wide turnover
    # floor — the default $1M left Crypto movers one row. Its default is
    # none. Its liquidity is the venue's own twenty-day figure, marked as
    # such (`liquidity_scope`, 2026-09-19) — not its one-day turnover.
    venue = bool(isinstance(got, dict) and got.get("venue_volume"))
    if venue:
        d_turn = 0.0
    mt = d_turn if mt_asked is None else mt_asked
    apply_floors(tabs, mp, mt)
    # SUPPLEMENT SHORT STOCK MOVERS WITH TRADINGVIEW (2026-12-14, the owner):
    # on a free Alpaca IEX key, Alpaca's dollar pool is off and its raw ~28-row
    # screener leaves only ~14 gainers and ~4 losers above $2/$250K. When the
    # reader switched on the `tradingview` source, fill gainers/losers from
    # TradingView's US stock scanner (keeping the primary vendor's row on clash).
    if cat == "stocks" and getattr(router, "uid", None):
        by_id = {t["id"]: t for t in tabs}
        g_tab, l_tab = by_id.get("gainers"), by_id.get("losers")
        need_g = g_tab is not None and len(g_tab["rows"]) < top
        need_l = l_tab is not None and len(l_tab["rows"]) < top
        if need_g or need_l:
            try:
                from alphadesk.ledger import store
                from alphadesk.providers.scraped import tradingview_stock_movers
                has_tv = any(k.get("provider") == "tradingview" for k in store.get_user_keys(router.uid, "news"))
                if has_tv:
                    tv = tradingview_stock_movers(limit=max(top, 50), min_price=mp, min_turnover=mt)
                    if tv:
                        funds = fund_list(router) if got.get("funds") == "exclude" else None
                        for tab, key_id, reverse in ((g_tab, "gainers", True), (l_tab, "losers", False)):
                            if tab is None:
                                continue
                            seen = {r["symbol"] for r in tab["rows"]}
                            added = []
                            for r in tv.get(key_id) or []:
                                sym = r["symbol"]
                                if sym in seen or (funds and sym in funds):
                                    continue
                                seen.add(sym)
                                row = _row(
                                    sym, r["price"], r["change_pct"], r.get("volume"),
                                    name=r.get("name"),
                                )
                                if r.get("turnover") is not None:
                                    row["turnover"] = r["turnover"]
                                added.append(row)
                            if added:
                                merged = [*tab["rows"], *added]
                                merged.sort(key=lambda x: x.get("change_pct") or 0.0, reverse=reverse)
                                tab["rows"] = merged
                        apply_floors(tabs, mp, mt)
            except Exception as exc:
                log.debug("tradingview movers supplement skipped: %s", exc)
    for t in tabs:
        t["rows"] = t["rows"][:max(top, 50) if (ml > 0 or mv > 0) else top]
    _enrich_stats(router, tabs, cat, venue)
    apply_floors(tabs, 0.0, 0.0, ml, mv)
    for t in tabs:
        t["rows"] = t["rows"][:top]
    # Which session the prices on this list were struck in (2026-09-22). The
    # figures move outside the regular session now, so the tile has to say
    # so: the change is measured from the last close, while the volume and
    # dollars traded beside it are still that closed session's.
    moment = session_label()
    extended = moment != "Open" and any(r.get("extended") for t in tabs for r in t["rows"])
    from alphadesk.providers.scraped import is_scraped
    result = {"category": cat, "label": CATEGORIES[cat], "change_label": CHANGE_LABEL.get(cat, "1D"),
              "extended": extended, "session_label": moment if extended else None,
              # Whether the vendor that answered is a keyed one or a scraped
              # source (2026-09-22): the tile says so, and so does the agent
              # tool, because a figure read off a public page must never pass
              # for one delivered under a licence.
              "official": not is_scraped(source),
              "source": source, "filling": bool(isinstance(got, dict) and got.get("filling")), "note": got.get("note") if isinstance(got, dict) else None,
              "floors": {"min_price": mp, "min_turnover": mt, "min_liquidity": ml, "min_volatility": mv,
                         "default_min_price": d_price, "default_min_turnover": d_turn},
              "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tabs": tabs}
    if venue:
        result["liquidity_scope"] = "venue"
    if result["note"] is None:
        result["note"] = floors_note(mp, mt, ml, mv)
    with _lock:
        if len(_cache) > 2048:
            _cache.clear()
        _cache[key] = (time.time(), result)
    # Event-triggered catalyst briefing on top >= 8% stock movers (2026-12-17).
    if cat == "stocks" and getattr(router, "uid", None):
        try:
            from alphadesk.ingest import mover_triggers
            cand = []
            for t in tabs:
                if t.get("id") in ("gainers", "losers"):
                    k_lbl = "gainer" if t["id"] == "gainers" else "loser"
                    for r in (t.get("rows") or [])[:20]:
                        cand.append({"symbol": r["symbol"], "category": "stocks", "kind": k_lbl, "change_pct": r.get("change_pct")})
            if cand:
                mover_triggers.trigger_for_rows(router.uid, cand)
        except Exception:
            pass
    return result


def _refresh_async(router, key: str, cat: str, top: int, mp: float,
                   floors: tuple[float, float, float]) -> threading.Event:
    """Rebuild `key` on a thread; the event is set when it is done, whether
    it succeeded or not. A rebuild already running is joined, not repeated."""
    with _lock:
        running = _inflight.get(key)
        if running is not None:
            return running
        done = _inflight[key] = threading.Event()

    def run() -> None:
        try:
            _build(router, key, cat, top, mp, floors)
        except Exception as exc:          # a failed rebuild keeps the stale payload
            log.warning("%s movers refresh failed: %s", cat, exc)
        finally:
            with _lock:
                _inflight.pop(key, None)
            done.set()

    threading.Thread(target=run, name=f"movers-{cat}", daemon=True).start()
    return done


def category_movers(category: str, top: int = 20, min_price: Optional[float] = None,
                    min_turnover: Optional[float] = None, min_liquidity: Optional[float] = None,
                    min_volatility: Optional[float] = None) -> dict:
    """KeyError for an unknown category; NeedsKey when no connected vendor
    serves it. The router is resolved on the request and handed to any
    background rebuild — a thread does not inherit the request's user."""
    from alphadesk.providers import get_prices
    cat = (category or "").strip().lower()
    if cat not in CATEGORIES:
        raise KeyError(cat)
    router = get_prices()
    top = max(1, min(int(top), 50))
    d_price, d_turn = DEFAULT_FLOORS.get(cat, (0.0, 0.0))
    mp = max(0.0, float(min_price)) if min_price is not None else d_price
    # None = the category's default, settled in _build: a vendor whose volume
    # is one venue's gets none (see _build).
    mt: Optional[float] = max(0.0, float(min_turnover)) if min_turnover is not None else None
    ml = max(0.0, float(min_liquidity or 0.0))
    mv = max(0.0, float(min_volatility or 0.0))
    owner = "public" if cat == "bonds" else router.owner
    key = f"{owner}|{','.join(router.connected)}|{cat}:{top}:{mp:g}:{'d' if mt is None else f'{mt:g}'}:{ml:g}:{mv:g}"
    with _lock:
        hit = _cache.get(key)
    if hit:
        ttl = TTL_S.get(cat, 60)
        if hit[1].get("filling"):
            ttl = FILLING_TTL_S
        if time.time() - hit[0] >= ttl:
            # Wait briefly for the fresh list; a slow vendor still gets the
            # old one, and the rebuild lands for the next ask.
            if _refresh_async(router, key, cat, top, mp, (mt, ml, mv)).wait(REFRESH_WAIT_S):
                with _lock:
                    hit = _cache.get(key, hit)
        return hit[1]
    return _build(router, key, cat, top, mp, (mt, ml, mv))


def reset_cache() -> None:
    global _treasury_cache
    with _lock:
        _cache.clear()
        _fund_lists.clear()
    _treasury_cache = (0.0, [])


__all__ = ["CATEGORIES", "DEFAULT_FLOORS", "NeedsKey", "apply_floors", "category_movers", "floors_note",
           "stats_from_bars", "tabs_from_list", "treasury_rows"]


# ── a past session's movers (2026-09-26, #87) ─────────────────────────────
#
# WHY THIS IS A SEPARATE PATH. Every vendor's movers endpoint answers "what
# is moving", present tense — Alpaca's screener and Polygon's snapshot both
# describe today and cannot be asked about the 24th. A past session has to
# be COMPUTED, from the whole market on that day against the session before
# it, which is why it needs `market_day` and why only a vendor that
# publishes a whole-market day can serve it at all.
#
# It is deliberately NOT threaded through category_movers(): that path is
# built for a 30-second cache and an async refresh because today's list
# changes under you. A past session cannot change, so it wants the opposite
# — fetch once, keep it for a long time, and never refresh in the
# background.
SESSION_CATEGORIES = ("stocks", "etfs", "options", "crypto")
#: The ones whose past days exist ONLY as recorded (2026-10-05): an option
#: movers list is built from live chain snapshots, and no vendor keeps which
#: contracts were busiest on a past day, so a day before recording began has
#: no answer at all.
RECORDED_ONLY = ("options",)
#: When a session's option list is final enough to keep: a quarter of an hour
#: after the 4pm close, so the closing prints are in the day's volume.
OPTIONS_RECORD_AFTER = (16, 15)

# EXCHANGE TEST SYMBOLS. They print real prices and real volume and are not
# securities: ZVZZT closed at 25.12 with a 89% "gain" in the first list this
# produced, sitting third among the day's gainers. Nasdaq's test tickers all
# take the form Z?ZZT; the rest are named because they do not follow a rule.
_TEST_SYMBOL = re.compile(r"^Z[A-Z]ZZT$|^(ZEXIT|ZIEXT|ZTEST|ATEST|CTEST|CBO|CBX|IGZZT|LZZZT|NTEST)$")

# A move this big is either real or a basis error, and the difference is
# worth one market-wide lookup. Below it, nothing is fetched — the same
# rule keystats.py follows: pay for the explanation only where the
# arithmetic found a conflict.
_SPLIT_CHECK_PCT = 50.0
#: A finished session is finished. The only reason to re-read one is a
#: vendor restating it, which is rare enough to wait a day for.
SESSION_TTL_S = 21600
#: How many calendar days back to step looking for an open session before
#: giving up — a long weekend with a holiday either side is four.
_SESSION_LOOKBACK = 6


class VendorRefused(Exception):
    """The vendor was asked and would not answer — NOT an absence.

    Polygon's free plan allows five requests a minute and answers the sixth
    with 429. That arrived here as a None, which the router reads as "this
    vendor does not carry the surface", which became a NeedsKey, which this
    module printed as "the market did not open on 2026-09-23" — a Wednesday.
    A rate limit dressed as a public holiday is the same fault as a switched
    -on source reported as off (#63), and it is worse here because the
    reader concluded there was a limit on how far back the data went.
    """


def _market_day(router, day: str) -> dict:
    """One session's whole market. Empty dict when the market did not open.

    Raises VendorRefused when the vendor was asked and failed, and NeedsKey
    when no connected vendor carries a whole-market day at all. A FAILURE IS
    NEVER CACHED: a minute's rate limit must not turn into six hours of a
    day that looks shut.
    """
    from alphadesk.providers.base import NeedsKey
    key = f"marketday|{router.owner}|{day}"
    with _lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < SESSION_TTL_S:
        return hit[1]
    # THE RECORDED CLOSE COMES FIRST (2026-10-05). A finished session never
    # changes, so one saved on an earlier visit, or by the nightly recorder,
    # is the answer — no vendor asked, nothing to refuse, nothing to rate-limit.
    finished = session_finished(day)
    if finished and router.owner:
        saved = _recorded(router.owner, day)
        if saved:
            _day_vendor[(router.owner, day)] = _recorded_vendor(router.owner, day)
            with _lock:
                _cache[key] = (time.time(), saved)
            return saved
    try:
        got = router.ask("market_day", day)
    except NeedsKey as exc:
        if getattr(exc, "failed", None):
            raise VendorRefused("; ".join(exc.failed.values())) from exc
        raise
    got = got if isinstance(got, dict) else {}
    _day_vendor[(router.owner, day)] = getattr(router, "answered_by", None) or "unknown"
    if got and finished and router.owner:
        _record(router, day, got)
    with _lock:
        _cache[key] = (time.time(), got)
    return got


def session_finished(day: str) -> bool:
    """True once `day` is before today's date in New York: its bars, extended
    hours included, can no longer change. Today's session is never recorded."""
    return day < datetime.now(ZoneInfo("America/New_York")).date().isoformat()


#: Which vendor's bars a session's market came from, by (reader, day), so the
#: list names its real source (2026-10-05: every past list said Polygon, the
#: label written in by hand, while Alpaca served most of them).
_day_vendor: dict[tuple, str] = {}


def _recorded_vendor(owner: str, day: str) -> str:
    try:
        from alphadesk.ledger import store
        return store.session_day_vendor(owner, day) or "unknown"
    except Exception:
        return "unknown"


def _recorded(owner: str, day: str) -> Optional[dict]:
    try:
        from alphadesk.ledger import store
        return store.get_session_day(owner, day) or None
    except Exception as exc:
        log.debug("recorded close %s unreadable: %s", day, exc)
        return None


def _record(router, day: str, bars: dict) -> None:
    """Save a finished session's market. A session with no usable bars is not
    saved (an empty answer is a closed day or a thin read, not a close)."""
    try:
        from alphadesk.ledger import store
        vendor = getattr(router, "answered_by", None) or "unknown"
        store.save_session_day(router.owner, day, vendor, bars)
    except Exception as exc:                      # an unsaved close is asked again next time
        log.warning("recording the close of %s failed: %s", day, exc)


def record_closes(router, count: int = 15) -> int:
    """Record every finished session among the last `count` that is not saved
    yet, oldest first. Returns how many were saved. Run daily by the recorder
    (ingest/closes.py) and safe to run any time."""
    if not router.owner:
        return 0
    try:
        router.vendor_for("market_day", "market_day")
    except NeedsKey:
        return 0
    from alphadesk.ledger import store
    have = store.recorded_session_days(router.owner)
    saved = 0
    for day in sorted(d for d in trading_sessions(router, count) if session_finished(d) and d not in have):
        try:
            got = router.ask("market_day", day)
        except Exception as exc:
            log.info("close of %s not recorded: %s", day, exc)
            break
        if got:
            _record(router, day, got)
            saved += 1
    return saved


#: One symbol liquid enough to have traded on every session there is. Its
#: bars ARE the trading calendar.
_CALENDAR_SYMBOL = "SPY"


def trading_sessions(router, count: int = 15) -> list[str]:
    """The last `count` sessions that actually opened, newest first.

    READ FROM A SYMBOL'S OWN BARS, not by asking the vendor day by day. The
    first version probed the whole-market endpoint once per candidate day,
    so offering fifteen sessions cost fifteen requests against a plan that
    allows five a minute — the stepper exhausted the budget before the
    reader pressed anything. A daily bar exists only on a session, so one
    request for one liquid symbol is the same answer for one five-hundredth
    of the cost.
    """
    key = f"sessions|{router.owner}|{count}"
    with _lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < SESSION_TTL_S:
        return hit[1]
    try:
        bars = router.get("daily_history", [_CALENDAR_SYMBOL], max(count + 5, 20)) or {}
    except Exception as exc:
        log.debug("trading sessions: %s", exc)
        return hit[1] if hit else []
    days = sorted({b["ts"].date().isoformat() for b in (bars.get(_CALENDAR_SYMBOL) or [])}, reverse=True)
    out = days[:count]
    if out:
        with _lock:
            _cache[key] = (time.time(), out)
    return out


def previous_session(router, before: str) -> Optional[str]:
    """The last session that actually opened before `before`."""
    for d in trading_sessions(router, 40):
        if d < before:
            return d
    return None


def session_movers(category: str, day: str, top: int = 20,
                   min_price: Optional[float] = None,
                   min_turnover: Optional[float] = None,
                   min_liquidity: Optional[float] = None,
                   min_volatility: Optional[float] = None) -> dict:
    """One PAST session's movers, computed from the whole market.

    The change is measured close-to-close against the session before it,
    which is what a vendor's own gainer list means by "change" — not the
    day's open-to-close, which would call a stock that gapped up and drifted
    down a loser.
    """
    from alphadesk.providers import get_prices
    from alphadesk.providers.alpaca import common_stock_symbol
    from alphadesk.providers.base import NeedsKey
    cat = (category or "").strip().lower()
    if cat not in SESSION_CATEGORIES:
        raise KeyError(cat)
    router = get_prices()
    top = max(1, min(int(top), 50))
    if cat == "options":
        return _options_session(router, day, top, min_price, min_turnover, min_liquidity, min_volatility)
    if cat == "crypto":
        return _crypto_session(router, day, top, min_price, min_turnover, min_liquidity, min_volatility)
    d_price, d_turn = DEFAULT_FLOORS.get(cat, (0.0, 0.0))
    mp = max(0.0, float(min_price)) if min_price is not None else d_price
    mt = max(0.0, float(min_turnover)) if min_turnover is not None else d_turn
    # THE FILTER MENU ALWAYS OFFERED THESE TWO AND THIS FUNCTION USED TO DROP
    # THEM, so a reader who set a liquidity floor on a past session got the
    # unfiltered list back and nothing said otherwise. They were unreachable
    # in practice while both columns were blank; filling the columns is what
    # makes a dead control a lie.
    ml = max(0.0, float(min_liquidity or 0.0))
    mv = max(0.0, float(min_volatility or 0.0))

    key = (f"session|{router.owner}|{','.join(router.connected)}|"
           f"{cat}:{day}:{top}:{mp:g}:{mt:g}:{ml:g}:{mv:g}")
    with _lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < SESSION_TTL_S:
        return hit[1]
    finished = session_finished(day)
    fkey = _finished_key(day, top, mp, mt, ml, mv)
    if finished:
        saved = _finished_get(router, cat, fkey)
        if saved:
            with _lock:
                _cache[key] = (time.time(), saved)
            return saved

    # WHETHER ANYONE CARRIES THIS IS A DIFFERENT QUESTION FROM WHETHER THE
    # MARKET OPENED. A provider returning nothing means "I do not carry this
    # surface" to the router, so without asking first, a public holiday and
    # a reader with no Polygon key would give the same answer — and the one
    # that needs a key prompt would get "the market was shut" instead.
    # A recorded close needs no vendor, so a reader whose key was later
    # removed still reads every day already saved.
    if not (router.owner and session_finished(day) and _recorded(router.owner, day)):
        if not router.vendor_for("market_day", "market_day"):
            raise NeedsKey("market_day")
    try:
        today = _market_day(router, day)
        prev_day = previous_session(router, day)
        prev = _market_day(router, prev_day) if prev_day else {}
    except VendorRefused as exc:
        # SAID PLAINLY, and never cached. "The market did not open" would be
        # a lie about a Wednesday, and the reader would conclude the history
        # simply stops there.
        return _unavailable(cat, day, str(exc))
    if not today or not prev:
        # Not an error and not an empty list: the market was shut that day.
        return _closed(cat, day)

    funds = fund_list(router) or frozenset()
    rows: list[dict] = []
    for sym, bar in today.items():
        if not common_stock_symbol(sym) or _TEST_SYMBOL.match(sym):
            continue
        is_fund = sym in funds or bool(_FUND_NAME.search(sym))
        if (cat == "etfs") != is_fund:
            continue
        was = (prev.get(sym) or {}).get("close")
        close, vol = bar.get("close"), bar.get("volume") or 0
        if not was or not close:
            continue
        rows.append(_row(sym, close, (close - was) / was * 100.0, vol))

    rows, unverified = _verify_extremes(router, rows, prev_day, day, closes=today)
    events = sum(1 for r in rows if r.get("corporate_action"))
    maybe = sum(1 for r in rows if r.get("possible_corporate_event"))
    # NO "ALL" TAB HERE, deliberately. On the live list that tab is the
    # VENDOR'S curated set of what is moving; here the input is every symbol
    # that traded — twelve thousand of them — so "All" would be an arbitrary
    # slice of the market in dictionary order, presented as though someone
    # chose it. The three the reader asked for are the three that mean
    # something: active, gainers, losers.
    tabs = [t for t in tabs_from_list(rows) if t["id"] != "all"]
    # The live path's order, and for its reasons: the cheap floors cut the
    # market down first, the survivors are measured, and only then can a
    # floor that reads one of those measurements be applied. A wider cut
    # when such a floor was asked for, because a row has to be measured
    # before it can be dropped for its measurement.
    apply_floors(tabs, mp, mt)
    for t in tabs:
        t["rows"] = t["rows"][:max(top, 50) if (ml > 0 or mv > 0) else top]
    _enrich_session_stats(router, tabs, day)
    apply_floors(tabs, 0.0, 0.0, ml, mv)
    for t in tabs:
        t["rows"] = t["rows"][:top]
    _fill_names(router, tabs)

    result = {"category": cat, "label": CATEGORIES[cat], "change_label": "1D",
              "session": day, "previous_session": prev_day, "historical": True,
              "extended": False, "session_label": None,
              "official": True, "source": _day_vendor.get((router.owner, day), "unknown"),
              "filling": False,
              "note": (f"{day} close against {prev_day}. Volatility and liquidity are the "
                       f"twenty sessions ending {day}, not today's."
                       + (f" {unverified} large move{'s' if unverified != 1 else ''} left out: "
                          f"no second source to check it against." if unverified else "")
                       + (f" {events} move{'s' if events != 1 else ''} with a corporate action that day, marked." if events else "")
                       + (f" {maybe} move{'s' if maybe != 1 else ''} marked as a possible corporate event: volume ten times "
                          f"its average and the new price held the next session; no source names one." if maybe else "")),
              "floors": {"min_price": mp, "min_turnover": mt, "min_liquidity": ml, "min_volatility": mv,
                         "default_min_price": d_price, "default_min_turnover": d_turn},
              "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tabs": tabs}
    if finished:
        _finished_put(router, cat, fkey, result)
    with _lock:
        if len(_cache) > 2048:
            _cache.clear()
        _cache[key] = (time.time(), result)
    return result



#: The periods a list can span, in sessions back from the latest one: the
#: change is measured from the close that many sessions earlier.
PERIODS: dict[str, int] = {"1W": 5, "1M": 21, "3M": 63, "6M": 126, "1Y": 252}
#: Periods that are not a count of sessions: the year so far (from the last
#: close of the year before) and a reader's own dates (2026-11-23).
PERIOD_SPANS = ("YTD", "CUSTOM")
PERIOD_LABELS = {"1W": "1 week", "1M": "1 month", "3M": "3 months", "6M": "6 months", "1Y": "1 year",
                 "YTD": "the year so far", "CUSTOM": "your dates"}
PERIOD_CATEGORIES = ("stocks", "etfs")
#: How far back a reader's own start date may reach. The calendar and the
#: large-move check each read a symbol's daily bars back to it, so a decade
#: would be thousands of bars per symbol checked.
CUSTOM_MAX_YEARS = 5
#: A list ending in a session still trading is rebuilt this often; one
#: ending in a finished session is settled until the next one opens.
PERIOD_LIVE_TTL_S = 120


def period_span(period: str, sessions: list[str], latest: str, from_day: Optional[str] = None,
                to_day: Optional[str] = None) -> tuple[str, str]:
    """(base session, end session) for a period, from `sessions` (the
    sessions that opened, newest first) and `latest` (the session now or
    last trading). Raises ValueError, in words, when it cannot be measured.
    Pure.

    * 1W/1M/3M/6M/1Y: the close that many sessions before the end.
    * YTD: the last close of the year before the end's year.
    * CUSTOM: the close of the last session ON OR BEFORE `from_day`, to the
      last session on or before `to_day` (or now). A start on a weekend or
      holiday therefore measures from the Friday before it."""
    per = (period or "").strip().upper()
    end = latest
    if per == "CUSTOM" and to_day and to_day < latest:
        if to_day < (from_day or ""):
            raise ValueError("the end date is before the start date")
        end = next((d for d in sessions if d <= to_day), "")
        if not end:
            raise ValueError(f"no session on or before {to_day} in the calendar")
    earlier = [d for d in sessions if d < end]
    if per in PERIODS:
        if len(earlier) < PERIODS[per]:
            raise ValueError(f"the session calendar does not reach {PERIODS[per]} sessions back")
        return earlier[PERIODS[per] - 1], end
    if per == "YTD":
        base = next((d for d in earlier if d < f"{end[:4]}-01-01"), None)
        if not base:
            raise ValueError("the session calendar does not reach the end of last year")
        return base, end
    if per == "CUSTOM":
        if not from_day:
            raise ValueError("a custom period needs a start date")
        base = next((d for d in sessions if d <= from_day), None)
        if not base:
            raise ValueError(f"the session calendar does not reach {from_day}")
        if base >= end:
            raise ValueError("the start date must be before the end of the period")
        return base, end
    raise ValueError(f"period must be one of {', '.join([*PERIODS, *PERIOD_SPANS])}")


def _sessions_needed(per: str, today: date, from_day: Optional[str]) -> int:
    """How many sessions back the calendar must reach for a period."""
    if per in PERIODS:
        return PERIODS[per] + 10
    since = date(today.year - 1, 12, 20) if per == "YTD" else date.fromisoformat(from_day) - timedelta(days=7)
    return int((today - since).days * 0.72) + 15


def period_movers(category: str, period: str, top: int = 20,
                  min_price: Optional[float] = None,
                  min_turnover: Optional[float] = None,
                  min_liquidity: Optional[float] = None,
                  min_volatility: Optional[float] = None,
                  from_day: Optional[str] = None, to_day: Optional[str] = None) -> dict:
    """The gainers and losers over a WEEK or a MONTH (2026-11-10, the owner:
    "we are able to only look at daily gainer or loosers"), and since
    2026-11-23 over 3 or 6 months, a year, the year so far or the reader's
    own dates (`period` "CUSTOM" with `from_day`, optionally `to_day`, both
    YYYY-MM-DD). A past end means both ends are finished sessions, cached as
    settled; volatility and liquidity are still the twenty sessions ending
    now, and the note says so.

    ONE POINT-TO-POINT CHANGE, NEVER AN AVERAGE: the latest price (the
    session still trading, or the last close) against the close `PERIODS`
    sessions earlier — five for a week, twenty-one for a month — which is
    the compounded daily changes, whatever path the price took between.

    BOTH ENDS ARE READ FRESH from the vendor's whole-market day, never from
    the recorded closes. Alpaca adjusts a past day for splits AS OF THE
    MOMENT IT IS ASKED, and a close recorded a month ago was adjusted only to
    that day, so pairing it with today would put every split of the month on
    the list — CASK's false +2,861.67% (#158) once per split. Moves of
    _SPLIT_CHECK_PCT or more are re-checked against each symbol's own
    split-adjusted daily bars as well, the same check the live list runs.
    A spin-off is not a split and adjusting for splits does not restate it,
    so a parent shows the business it handed out as a loss; the feed names
    it where it lists one.

    The dollar-volume floor reads the AVERAGE dollar volume of the two
    sessions read — reading every session between would cost a whole-market
    read each. Volatility and liquidity are the usual twenty sessions ending
    now. Stocks and ETFs only: no other category has a whole-market day."""
    from alphadesk.config import now_et
    from alphadesk.desk import sessions as cal
    from alphadesk.providers import get_prices
    from alphadesk.providers.alpaca import common_stock_symbol
    cat = (category or "").strip().lower()
    if cat not in PERIOD_CATEGORIES:
        raise KeyError(cat)
    per = (period or "").strip().upper()
    if from_day and per not in PERIOD_SPANS:
        per = "CUSTOM"
    if per not in PERIODS and per not in PERIOD_SPANS:
        raise ValueError(f"period must be one of {', '.join([*PERIODS, *PERIOD_SPANS])}")
    today = now_et().date()
    for name, value in (("start", from_day), ("end", to_day)):
        if value:
            try:
                date.fromisoformat(value)
            except ValueError:
                raise ValueError(f"the {name} date must be YYYY-MM-DD") from None
    if per == "CUSTOM":
        if not from_day:
            raise ValueError("a custom period needs a start date")
        if from_day < date(today.year - CUSTOM_MAX_YEARS, today.month, min(today.day, 28)).isoformat():
            raise ValueError(f"a start date reaches back at most {CUSTOM_MAX_YEARS} years")
        if from_day > today.isoformat():
            raise ValueError("the start date is in the future")
    router = get_prices()
    top = max(1, min(int(top), 50))
    d_price, d_turn = DEFAULT_FLOORS.get(cat, (0.0, 0.0))
    mp = max(0.0, float(min_price)) if min_price is not None else d_price
    mt = max(0.0, float(min_turnover)) if min_turnover is not None else d_turn
    ml = max(0.0, float(min_liquidity or 0.0))
    mv = max(0.0, float(min_volatility or 0.0))
    latest = cal.latest_session(now_et()).isoformat()
    key = (f"period|{router.owner}|{','.join(router.connected)}|"
           f"{cat}:{per}:{from_day or ''}:{to_day or ''}:{latest}:{top}:{mp:g}:{mt:g}:{ml:g}:{mv:g}")
    live = not session_finished(latest) and not (per == "CUSTOM" and to_day and to_day < latest)
    with _lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < (PERIOD_LIVE_TTL_S if live else SESSION_TTL_S):
        return hit[1]
    if not router.vendor_for("market_day", "market_day"):
        raise NeedsKey("market_day")
    try:
        calendar = trading_sessions(router, _sessions_needed(per, today, from_day))
        base, end = period_span(per, calendar, latest, from_day, to_day if per == "CUSTOM" else None)
    except ValueError as exc:                  # the dates, not the vendor
        return {**_period_unavailable(cat, per, latest, str(exc)), "note": f"{str(exc)[:1].upper()}{str(exc)[1:]}."}
    live = live and end == latest
    try:
        now_bars = _fresh_market_day(router, end, PERIOD_LIVE_TTL_S if live else SESSION_TTL_S)
        base_bars = _fresh_market_day(router, base, SESSION_TTL_S, as_of=end)
    except VendorRefused as exc:
        return _period_unavailable(cat, per, end, str(exc))
    if not now_bars or not base_bars:
        return _period_unavailable(cat, per, end, f"the vendor returned no market for {end if not now_bars else base}")

    funds = fund_list(router) or frozenset()
    rows: list[dict] = []
    for sym, bar in now_bars.items():
        if not common_stock_symbol(sym) or _TEST_SYMBOL.match(sym):
            continue
        if (cat == "etfs") != (sym in funds or bool(_FUND_NAME.search(sym))):
            continue
        was_bar = base_bars.get(sym) or {}
        was, close = was_bar.get("close"), bar.get("close")
        if not was or not close:
            continue
        r = _row(sym, close, (close - was) / was * 100.0, bar.get("volume") or 0)
        r["turnover"] = (close * (bar.get("volume") or 0) + was * (was_bar.get("volume") or 0)) / 2.0
        rows.append(r)
    tabs = [t for t in tabs_from_list(rows) if t["id"] != "all"]
    apply_floors(tabs, mp, mt)
    # A later floor on volatility or liquidity keeps up to fifty rows to
    # measure, so every one of those must have been checked too.
    checked = _check_ranked(router, tabs, base, end, 60 if (ml > 0 or mv > 0) else top + 10)
    for t in tabs:
        t["rows"] = t["rows"][:max(top, 50) if (ml > 0 or mv > 0) else top]
    _enrich_stats(router, tabs, cat)
    apply_floors(tabs, 0.0, 0.0, ml, mv)
    for t in tabs:
        t["rows"] = t["rows"][:top]
    _fill_names(router, tabs)
    corrected = sum(1 for r in checked.values() if r is not None)
    dropped = sum(1 for r in checked.values() if r is None)
    result = {"category": cat, "label": CATEGORIES[cat], "change_label": per if per in PERIODS or per == "YTD" else "Change",
              "period": per, "period_label": PERIOD_LABELS[per], "period_from": base, "period_to": end,
              "sessions": calendar.index(base) - calendar.index(end) if end in calendar else None,
              "live": live, "historical": False, "extended": False, "session_label": None,
              "official": True, "source": _day_vendor.get((router.owner, end), "unknown"), "filling": False,
              "note": (f"{'Latest price' if live else f'{end} close'} against the {base} close, both adjusted "
                       f"for splits. Dollar-volume floor on the average of those two sessions; volatility and "
                       f"liquidity are the twenty sessions ending now"
                       + (", not the period's." if not live and end != latest else ".")
                       + (f" {corrected} large move{'s' if corrected != 1 else ''} re-measured from adjusted "
                          f"closes." if corrected else "")
                       + (f" {dropped} large move{'s' if dropped != 1 else ''} left out: no adjusted close to "
                          f"check against." if dropped else "")),
              "floors": {"min_price": mp, "min_turnover": mt, "min_liquidity": ml, "min_volatility": mv,
                         "default_min_price": d_price, "default_min_turnover": d_turn},
              "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tabs": tabs}
    with _lock:
        _cache[key] = (time.time(), result)
    return result


def _check_ranked(router, tabs: list[dict], base: str, end: str, want: int) -> dict[str, Optional[dict]]:
    """The large-move check for a period list, in place on `tabs`, IN RANK
    ORDER: only rows that could reach the shown list are looked up, a round
    at a time, until the top of each side has been checked (2026-11-23).
    The check reads at most sixty symbols a call and took them
    alphabetically, which over a year — hundreds of moves past 50% — would
    have checked the A's and left the rest of the list as the vendor sent
    it. Returns everything checked, for the note."""
    looked: set[str] = set()
    checked: dict[str, Optional[dict]] = {}
    for _ in range(4):
        pending = [r for t in tabs if t["id"] in ("gainers", "losers")
                   for r in t["rows"][:want]
                   if r["symbol"] not in looked and abs(r.get("change_pct") or 0) >= _SPLIT_CHECK_PCT]
        if not pending:
            break
        for i in range(0, len(pending), 60):
            chunk = pending[i:i + 60]
            looked.update(r["symbol"] for r in chunk)
            found = _check_base_closes(router, chunk, lambda r: base, end)
            checked.update(found)
            _apply_checked(tabs, found)
    return checked


def _period_unavailable(cat: str, per: str, end: str, why: str) -> dict:
    """The refusal payload, marked as the period list it was asked for
    rather than a past session."""
    return {**_unavailable(cat, end, why), "period": per, "period_label": PERIOD_LABELS[per],
            "change_label": per, "historical": False, "session": None}


def _fresh_market_day(router, day: str, ttl: float, as_of: str = "") -> dict:
    """One session's whole market read FROM THE VENDOR, never the recorded
    copy, so its split adjustment is as of now rather than as of the day it
    was saved; kept `ttl` seconds per (reader, day, as_of). Raises
    VendorRefused when asked and refused; a refusal is never cached."""
    key = f"freshday|{router.owner}|{day}|{as_of}"
    with _lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    try:
        got = router.ask("market_day", day)
    except NeedsKey as exc:
        if getattr(exc, "failed", None):
            raise VendorRefused("; ".join(exc.failed.values())) from exc
        raise
    got = got if isinstance(got, dict) else {}
    _day_vendor[(router.owner, day)] = getattr(router, "answered_by", None) or "unknown"
    if got:
        with _lock:
            _cache[key] = (time.time(), got)
    return got


def _closed(cat: str, day: str) -> dict:
    """A day the market did not open, said plainly."""
    return {"category": cat, "label": CATEGORIES[cat], "change_label": "1D",
            "session": day, "previous_session": None, "historical": True, "closed": True,
            "extended": False, "session_label": None, "official": True, "source": "unknown",
            "filling": False, "note": f"the market did not open on {day}",
            "floors": {"min_price": 0.0, "min_turnover": 0.0, "min_liquidity": 0.0, "min_volatility": 0.0,
                       "default_min_price": 0.0, "default_min_turnover": 0.0},
            "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tabs": []}


#: How far a holder's move (all corporate actions adjusted) may sit from the
#: chart's move (splits only) before the day is called a corporate event.
CORPORATE_GAP_PCT = 5.0


def _adjusted_history(router, syms: list[str], want: int) -> dict:
    """Daily bars adjusted for every corporate action, or {} when no vendor
    the reader has carries them."""
    try:
        return router.get("adjusted_daily_history", syms, want) or {}
    except Exception as exc:
        log.debug("session movers: no fully adjusted history (%s)", exc)
        return {}


def _corporate_event(r: dict, adjusted: list[dict], prev_day: str, day: str) -> dict:
    """A STOCK STILL TRADES THROUGH A SPIN-OFF (2026-10-05), so the row stays.
    Its ranked change becomes what a holder made — the price drop of a
    spin-off is value handed out, not lost — and the chart's own move is kept
    beside it as `price_change_pct`, with `corporate_action` set so the tile
    says why the two differ. Unchanged when the fully adjusted bars are
    missing or agree with the chart."""
    series = {b["ts"].date().isoformat(): b for b in adjusted if b.get("ts")}
    was, now = series.get(prev_day), series.get(day)
    if not was or not now or not was.get("close") or r.get("change_pct") is None:
        return r
    held = (now["close"] - was["close"]) / was["close"] * 100.0
    if abs(held - r["change_pct"]) <= CORPORATE_GAP_PCT:
        return r
    return {**r, "price_change_pct": r["change_pct"], "change_pct": round(held, 2), "corporate_action": True}


def adjust_for_spin_offs(router, bars: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """Daily bars with every close BEFORE a spin-off scaled to the business
    that remained, so volatility and liquidity measure what a holder of
    either share lived through (2026-10-06, the owner's call). Corteva's
    77.65 to 12.57 on 2026-10-01 was the VYLR business leaving, one share per
    share, not an 84% swing, and it read as 644% volatility for twenty
    sessions on the live tile and the past ones alike.

    Cheap by construction: only a symbol with a day that moved 50 percent or
    more is looked up, in one corporate-actions request for all of them, and
    the new companies' closes in one history request. A symbol with no
    spin-off listed keeps its bars untouched — a real crash stays a crash."""
    jumps: dict[str, list[str]] = {}
    for sym, rows in bars.items():
        seq = sorted((b for b in rows if b.get("ts") and b.get("close")), key=lambda b: b["ts"])
        for a, b in zip(seq, seq[1:]):
            if abs(b["close"] / a["close"] - 1) * 100.0 >= _SPLIT_CHECK_PCT:
                jumps.setdefault(sym, []).append(b["ts"].date().isoformat())
    if not jumps:
        return bars
    first = min(d for ds in jumps.values() for d in ds)
    last = max(d for ds in jumps.values() for d in ds)
    try:
        events = router.get("corporate_action_events", sorted(jumps),
                            (date.fromisoformat(first) - timedelta(days=1)).isoformat(), last) or []
    except Exception as exc:
        log.info("spin-off adjustment: corporate-actions feed unavailable (%s)", exc)
        return bars
    spins = []
    for e in events:
        d = e.get("detail") or {}
        parent, new = str(d.get("source_symbol") or "").upper(), str(d.get("new_symbol") or "").upper()
        ex = str(d.get("ex_date") or "")[:10]
        try:
            ratio = float(d.get("new_rate")) / float(d.get("source_rate"))
        except (TypeError, ValueError, ZeroDivisionError):
            continue
        if e.get("type") == "spin_offs" and parent in jumps and ex in jumps[parent] and new and ratio > 0:
            spins.append((parent, new, ex, ratio))
    if not spins:
        return bars
    try:
        newbars = router.get("daily_history", sorted({s[1] for s in spins}), STATS_DAYS + SESSION_STATS_SLACK + 40) or {}
    except Exception as exc:
        log.info("spin-off adjustment: no history for the new companies (%s)", exc)
        return bars
    out = dict(bars)
    for parent, new, ex, ratio in spins:
        p_close = next((b["close"] for b in bars[parent] if b.get("ts") and b["ts"].date().isoformat() == ex), None)
        n_close = next((b["close"] for b in newbars.get(new) or [] if b.get("ts") and b["ts"].date().isoformat() == ex), None)
        if not p_close or not n_close:
            continue
        factor = p_close / (p_close + ratio * n_close)
        out[parent] = [({**b, "close": b["close"] * factor, "open": (b.get("open") or 0) * factor,
                         "high": (b.get("high") or 0) * factor, "low": (b.get("low") or 0) * factor}
                        if b.get("ts") and b["ts"].date().isoformat() < ex else b) for b in bars[parent]]
        log.info("spin-off adjustment: %s before %s scaled by %.4f (%s %.4f per share at %.2f)",
                 parent, ex, factor, new, ratio, n_close)
    return out


def _feed_events(router, syms: list[str], prev_day: str, day: str) -> list[dict]:
    """The corporate actions a vendor's feed lists for these symbols around
    the day, or [] when none carries the feed or it fails."""
    try:
        got = router.get("corporate_action_events", syms, prev_day, day) or []
        log.info("corporate-actions feed: %d action(s) for %d symbol(s), %s to %s: %s", len(got), len(syms),
                 prev_day, day, sorted({e.get("type") for e in got}))
        return got
    except Exception as exc:
        log.info("session movers: corporate-actions feed unavailable (%s)", exc)
        return []


#: Plain names for the feed's groups.
_EVENT_NAMES = {"spin_offs": "spin-off", "name_changes": "name change", "stock_mergers": "merger",
                "cash_mergers": "cash merger", "stock_and_cash_mergers": "merger", "forward_splits": "split",
                "reverse_splits": "reverse split", "unit_splits": "unit split", "stock_dividends": "stock dividend",
                "cash_dividends": "dividend", "redemptions": "redemption", "worthless_removals": "delisting",
                "rights_distributions": "rights distribution"}


def _named_event(r: dict, events: list[dict], prev_day: str, day: str, closes: dict) -> dict:
    """OPTION 1 (2026-10-06): the vendor's corporate-actions feed lists an
    action for this symbol dated after the previous session and on or before
    the day. The row is marked with what it was. For a spin-off whose new
    company traded that day, the ranked change becomes the holder's move
    (_spin_off_move); otherwise the numbers stay as the chart has them."""
    for e in events:
        if r["symbol"] in e.get("symbols", []) and any(prev_day < d <= day for d in e.get("dates", [])):
            if e.get("type") == "cash_dividends":
                continue                              # a dividend cannot explain a move this size
            out = {**r, "corporate_action": True,
                   "corporate_action_type": _EVENT_NAMES.get(e.get("type"), str(e.get("type", "")).replace("_", " "))}
            out.setdefault("price_change_pct", r.get("change_pct"))
            if e.get("type") == "spin_offs":
                log.info("spin-off entry for %s: %s", r["symbol"], e.get("detail"))
                held = _spin_off_move(r, e.get("detail") or {}, closes)
                if held:
                    out.update(held)
            return out
    return r


def _spin_off_move(r: dict, d: dict, closes: dict) -> Optional[dict]:
    """A holder's move through a spin-off: the parent's close plus the new
    company's close times the shares of it handed out per parent share,
    against the parent's previous close (2026-10-06). The field names are
    Alpaca's (source/new symbol and rate). None when the entry lacks them,
    names a different parent, or the new company has no close that day."""
    try:
        parent = str(d.get("source_symbol") or "").upper()
        new = str(d.get("new_symbol") or "").upper()
        ratio = float(d.get("new_rate")) / float(d.get("source_rate"))
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if parent != r["symbol"] or not new or new == parent or not (ratio > 0):
        return None
    new_close = (closes.get(new) or {}).get("close")
    close, chg = r.get("price"), r.get("change_pct")
    if not new_close or not close or chg is None or chg <= -100:
        return None
    was = close / (1 + chg / 100.0)
    held = ((close + ratio * float(new_close)) / was - 1) * 100.0
    return {"change_pct": round(held, 2), "spin_off": {"new_symbol": new, "shares_per_share": round(ratio, 6),
                                                       "new_close": float(new_close)}}


#: The pattern that marks a likely corporate event no source names: volume this
#: many times its twenty-session average, and a new price level that holds.
EVENT_VOLUME_MULTIPLE = 10.0
EVENT_LEVEL_HOLDS_PCT = 15.0


def _possible_event(r: dict, bars: list[dict], day: str) -> dict:
    """OPTION 2 (2026-10-06): a move this size on volume at least ten times its
    twenty-session average, with the next session's close within 15 percent of
    the day's, looks like a separation or a share change rather than trading —
    Corteva, 2026-10-01: 77.65 to 12.57 on 88M shares against about 4M a day,
    then 11.92. Flagged as POSSIBLE, numbers unchanged: a real crash on huge
    volume that does not bounce fits the pattern too."""
    ordered = sorted((b for b in bars if b.get("ts")), key=lambda b: b["ts"])
    dates = [b["ts"].date().isoformat() for b in ordered]
    if day not in dates:
        return r
    i = dates.index(day)
    before = [b.get("volume") or 0 for b in ordered[max(0, i - STATS_DAYS):i]]
    if len(before) < 5 or i + 1 >= len(ordered):
        return r
    avg = sum(before) / len(before)
    vol, close, nxt = ordered[i].get("volume") or 0, ordered[i].get("close"), ordered[i + 1].get("close")
    if not avg or not close or not nxt or vol < EVENT_VOLUME_MULTIPLE * avg:
        return r
    if abs(nxt - close) / close * 100.0 > EVENT_LEVEL_HOLDS_PCT:
        return r
    return {**r, "possible_corporate_event": True, "volume_multiple": round(vol / avg, 1)}


def _verify_extremes(router, rows: list[dict], prev_day: str, day: str,
                     closes: Optional[dict] = None) -> tuple[list[dict], int]:
    """Check the biggest moves against a SECOND source, and correct them.

    MEASURED, not assumed (2026-09-26): asked for 2026-09-25, this list put
    Tutor Perini top of the gainers at +406.45% on 224,651 shares. Its real
    move was +0.78% — 83.32 to 83.97. Polygon's whole-market day does not
    restate the session BEFORE a split the way its own per-symbol bars do,
    so a stock that split between the two sessions shows a move that never
    happened, and it lands at the top of the list where it does the most
    damage.

    THE CORROBORATED SPLIT CALENDAR WAS TRIED FIRST AND DID NOT CATCH IT —
    the split was not listed by two vendors for that window. Dropping every
    large move instead would have deleted the day's real ones: WidePoint
    genuinely fell 50.6% and Masonglory genuinely rose 309.6%, both
    confirmed against per-symbol bars.

    So the extremes are re-measured from the reader's own daily bars, which
    are split-adjusted per symbol. Only rows past the threshold are checked,
    so a normal session costs nothing, and a row that cannot be checked at
    all is dropped: an unverifiable 400% belongs nowhere near the top of a
    list someone reads for what moved.
    """
    suspicious = [r for r in rows if abs(r.get("change_pct") or 0) >= _SPLIT_CHECK_PCT]
    if not suspicious:
        return rows, 0
    syms = [r["symbol"] for r in suspicious][:60]
    # Enough sessions to reach back to the day asked for, with room for
    # holidays. Roughly five sessions a week, plus a week of slack.
    try:
        back = (date.today() - date.fromisoformat(day)).days
    except ValueError:
        back = 0
    # Twenty more before the day, for the volume pattern (_possible_event).
    want = min(280, int(back * 0.72) + 8 + STATS_DAYS)
    try:
        bars = router.get("daily_history", syms, want) or {}
    except Exception as exc:                  # no second vendor is not a verdict
        log.debug("session movers: cannot verify extremes (%s)", exc)
        return rows, 0
    if not bars:
        return rows, 0
    adjusted = _adjusted_history(router, syms, want)
    events = _feed_events(router, syms, prev_day, day)
    dropped = 0
    out: list[dict] = []
    for r in rows:
        if abs(r.get("change_pct") or 0) < _SPLIT_CHECK_PCT:
            out.append(r)
            continue
        series = {b["ts"].date().isoformat(): b for b in (bars.get(r["symbol"]) or [])}
        was, now = series.get(prev_day), series.get(day)
        if not was or not now or not was.get("close"):
            dropped += 1
            continue
        truth = (now["close"] - was["close"]) / was["close"] * 100.0
        if abs(truth - (r["change_pct"] or 0)) > 5.0:
            r = {**r, "price": now["close"], "change_pct": round(truth, 2)}
        r = _corporate_event(r, adjusted.get(r["symbol"]) or [], prev_day, day)
        r = _named_event(r, events, prev_day, day, closes or {})
        if not r.get("corporate_action"):
            r = _possible_event(r, bars.get(r["symbol"]) or [], day)
        out.append(r)
    return out, dropped


#: The live categories whose rows are company shares with per-symbol daily
#: bars to check against.
LIVE_CHECKED = ("stocks", "etfs")
#: How far the close a live change was measured from may sit from the
#: split-adjusted close of the same session before the change is called a
#: basis error. A real close and its adjusted copy agree to the cent unless
#: the shares changed in between.
LIVE_BASE_GAP_PCT = 5.0


def _bar_day(b: dict) -> str:
    ts = b.get("ts")
    return ts.date().isoformat() if hasattr(ts, "date") else str(ts or "")[:10]


def _fill_names(router, tabs: list[dict]) -> None:
    """Company and fund names for the rows on screen, in place: the SEC's
    ticker file first, then one batched quote request for what it lacks."""
    # Names only for the rows that survived — the SEC's ticker file is one
    # cached lookup, so twenty of them cost nothing, and ten thousand would.
    from alphadesk.ingest import edgar
    for t in tabs:
        for r in t["rows"]:
            r["name"] = edgar.company_title(r["symbol"])
    # THE SEC'S LIST DOES NOT CARRY MOST FUNDS. SOXS, HYG, QQQ and TQQQ all
    # come back with nothing from it, so an ETF list showed a column of
    # dashes where the names should be. A quote carries the fund's own name
    # — one batched request for the twenty rows on screen, and a name does
    # not change with the session being viewed.
    nameless = sorted({r["symbol"] for t in tabs for r in t["rows"] if not r.get("name")})
    quotes: dict = {}
    # ASK FOR ALL OF THEM, IN CHUNKS — never a slice of a sorted list. The
    # first version capped at 120 symbols taken from an ALPHABETICAL set, so
    # with three tabs of fifty rows everything past the letter T was simply
    # never asked about: TSLG, TSLL, USHY, VTEB, XLE, XLF and XLU all showed
    # a dash while the vendor knew every one of them. A cap that silently
    # drops the end of the alphabet is worse than no cap, because it looks
    # like missing data rather than an unasked question.
    for i in range(0, len(nameless), 100):
        try:
            quotes.update(router.get("quotes", nameless[i:i + 100]) or {})
        except Exception as exc:
            log.debug("movers: no names from quotes (%s)", exc)
            break
        for t in tabs:
            for r in t["rows"]:
                if not r.get("name"):
                    r["name"] = (quotes.get(r["symbol"]) or {}).get("name")


def _check_base_closes(router, rows: list[dict], base_day_of, end_day: str) -> dict[str, Optional[dict]]:
    """For each row of _SPLIT_CHECK_PCT or more, the close its change was
    measured from — backed out of the row's own price and change — against
    the split-adjusted close of the session `base_day_of(row)` names.

    Returns {symbol: corrected row, or None to drop}; a symbol absent from
    the answer stands as it was. Over LIVE_BASE_GAP_PCT apart, the change is
    re-measured from the adjusted close with the vendor's own figure kept
    beside it and the feed's corporate action named; no adjusted close for a
    symbol the vendor answered for, the row is dropped; no vendor carrying
    daily bars at all, nothing changes. Only rows past the threshold are
    looked up, so an ordinary list costs nothing."""
    suspicious = {r["symbol"]: r for r in rows if abs(r.get("change_pct") or 0) >= _SPLIT_CHECK_PCT}
    if not suspicious:
        return {}
    syms = sorted(suspicious)[:60]
    bases = {s: base_day_of(suspicious[s]) for s in syms}
    try:
        back = (date.today() - date.fromisoformat(min(bases.values()))).days
    except ValueError:
        back = 0
    try:
        bars = router.get("daily_history", syms, max(10, int(back * 0.72) + 8))
    except Exception as exc:                   # no second source is not a verdict
        log.info("movers: cannot check %d large move(s) (%s)", len(syms), exc)
        return {}
    if bars is None:                           # no vendor carries daily bars: leave the list as it came
        return {}
    checked: dict[str, Optional[dict]] = {}
    corrected: list[str] = []
    for sym in syms:
        r = suspicious[sym]
        price, chg = r.get("price"), r.get("change_pct")
        if not price or chg is None or chg <= -100:
            continue
        close = next((b.get("close") for b in bars.get(sym) or [] if _bar_day(b) == bases[sym]), None)
        if not close:
            checked[sym] = None
            continue
        quoted = price / (1 + chg / 100.0)
        if abs(quoted / close - 1) * 100.0 <= LIVE_BASE_GAP_PCT:
            continue
        checked[sym] = {**r, "change_pct": round((price / close - 1) * 100.0, 2), "vendor_change_pct": chg,
                        "previous_close": round(close, 4), "vendor_previous_close": round(quoted, 4),
                        "change_corrected": True}
        corrected.append(sym)
    if corrected:
        since = (date.fromisoformat(min(bases[s] for s in corrected)) - timedelta(days=7)).isoformat()
        events = _feed_events(router, corrected, since, end_day)
        for sym in corrected:
            checked[sym] = _named_event(checked[sym], events, since, end_day, {})
    dropped = sorted(s for s, r in checked.items() if r is None)
    if checked:
        log.info("movers: %d large move(s) re-measured %s, %d dropped as unverifiable %s",
                 len(corrected), corrected, len(dropped), dropped)
    return checked


def _apply_checked(tabs: list[dict], checked: dict[str, Optional[dict]]) -> None:
    """Swap corrected rows in and drop unverifiable ones, in place. Gainers
    and losers keep only rows still on their side, re-sorted; a corrected row
    is never ADDED to a list it was not on."""
    if not checked:
        return
    for t in tabs:
        rows = [checked[r["symbol"]] if r["symbol"] in checked else r for r in t["rows"]]
        rows = [r for r in rows if r is not None]
        if t["id"] == "gainers":
            rows = sorted((r for r in rows if (r.get("change_pct") or 0) > 0), key=lambda r: -r["change_pct"])
        elif t["id"] == "losers":
            rows = sorted((r for r in rows if (r.get("change_pct") or 0) < 0), key=lambda r: r["change_pct"])
        t["rows"] = rows


def _verify_live_extremes(router, tabs: list[dict]) -> None:
    """THE LIVE LIST'S CHECK FOR A CLOSE THAT IS NOT THE SAME SHARE'S
    (2026-11-02), in place.

    Sempreon, renamed from Heritage Distilling, opened on CASK at $17.78
    against a previous close of $0.60 and sat first among the gainers at
    +2,861.67% — a reverse split of about one for thirty, measured against
    the unadjusted close the vendor's live snapshot carries. The past-session
    list has re-measured moves this large against split-adjusted bars since
    Tutor Perini's false +406% (_verify_extremes); the live list never did.

    Today's bar is still forming, so this checks the OTHER side of the
    change: the close it was measured from, backed out of the row's own price
    and change, against the split-adjusted close of that same session — the
    session just closed for a print struck after its bell (a row's
    `extended`, providers/alpaca), the one before it otherwise. Where they
    disagree the change is re-measured from the adjusted close and the
    vendor's own figure kept beside it; a corporate action the feed lists is
    named; a row with no adjusted close to check against is DROPPED, because
    an unverifiable 2,862% belongs nowhere near the top of the list. Gainers
    and losers keep only rows still on their side, re-sorted; a corrected row
    is never ADDED to a list the vendor did not put it on, because CASK's
    -1.2% is no top loser. Only rows past _SPLIT_CHECK_PCT are looked up,
    so an ordinary minute costs nothing."""
    from alphadesk.config import now_et
    from alphadesk.desk import sessions as cal
    day = cal.latest_session(now_et())
    prev = cal.previous_session(day)
    rows = list({r["symbol"]: r for t in tabs for r in t["rows"]}.values())
    checked = _check_base_closes(router, rows, lambda r: (day if r.get("extended") else prev).isoformat(),
                                 day.isoformat())
    _apply_checked(tabs, checked)


def _unavailable(cat: str, day: str, why: str) -> dict:
    """The vendor was asked and refused. Not a closed market, not an empty
    day, and not a key prompt — all three would be lies."""
    return {"category": cat, "label": CATEGORIES[cat], "change_label": "1D",
            "session": day, "previous_session": None, "historical": True,
            "unavailable": True,
            "extended": False, "session_label": None, "official": True, "source": "unknown",
            "filling": False,
            # Said in words. "HTTP 429 Too Many Requests" is true and tells a
            # reader nothing about what to do, and the answer here is simply
            # to wait — Polygon's free plan allows five requests a minute.
            "note": (f"{day} is a trading session, but the data vendor's rate limit was reached. "
                     f"It answers a few requests a minute; try again shortly."
                     if ("429" in why or "too many requests" in why.lower())
                     else f"the data vendor would not answer for {day}: {why}"),
            "rate_limited": "429" in why or "too many requests" in why.lower(),
            "floors": {"min_price": 0.0, "min_turnover": 0.0, "min_liquidity": 0.0, "min_volatility": 0.0,
                       "default_min_price": 0.0, "default_min_turnover": 0.0},
            "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tabs": []}


# ── recorded options and crypto days (2026-10-05) ─────────────────────────

def _floors_asked(cat: str, min_price, min_turnover, min_liquidity, min_volatility,
                  venue: bool = False) -> tuple[float, float, float, float, float, float]:
    d_price, d_turn = DEFAULT_FLOORS.get(cat, (0.0, 0.0))
    if venue:                        # one venue's volume cannot meet a market-wide floor (see _build)
        d_turn = 0.0
    mp = max(0.0, float(min_price)) if min_price is not None else d_price
    mt = max(0.0, float(min_turnover)) if min_turnover is not None else d_turn
    return mp, mt, max(0.0, float(min_liquidity or 0.0)), max(0.0, float(min_volatility or 0.0)), d_price, d_turn


def _past_result(cat: str, day: str, prev_day: Optional[str], source: str, note: str, tabs: list[dict],
                 floors: tuple, **extra: Any) -> dict:
    mp, mt, ml, mv, d_price, d_turn = floors
    out = {"category": cat, "label": CATEGORIES[cat], "change_label": "1D",
           "session": day, "previous_session": prev_day, "historical": True,
           "extended": False, "session_label": None, "official": True, "source": source,
           "filling": False, "note": note,
           "floors": {"min_price": mp, "min_turnover": mt, "min_liquidity": ml, "min_volatility": mv,
                      "default_min_price": d_price, "default_min_turnover": d_turn},
           "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tabs": tabs}
    out.update(extra)
    return out


def _recorded_movers(owner: Optional[str], cat: str, day: str) -> Any:
    if not owner:
        return None
    try:
        from alphadesk.ledger import store
        return store.get_movers_day(owner, cat, day)
    except Exception as exc:
        log.debug("recorded %s day %s unreadable: %s", cat, day, exc)
        return None


def _save_movers(router, cat: str, day: str, vendor: str, payload: Any) -> None:
    try:
        from alphadesk.ledger import store
        store.save_movers_day(router.owner, cat, day, vendor or "unknown", payload)
    except Exception as exc:                      # an unsaved day is asked again next time
        log.warning("recording %s for %s failed: %s", cat, day, exc)


def _options_session(router, day: str, top: int, min_price, min_turnover, min_liquidity, min_volatility) -> dict:
    """A past session's option movers: the list as it stood after that close,
    read back from the record. Nothing else can answer it."""
    floors = _floors_asked("options", min_price, min_turnover, min_liquidity, min_volatility)
    saved = _recorded_movers(router.owner, "options", day)
    if not saved or not saved.get("tabs"):
        return _past_result("options", day, None, "recorded",
                            f"no option movers were recorded for {day}. Options lists exist only from the "
                            f"evenings AlphaDesk recorded them; no vendor keeps a past day's busiest contracts.",
                            [], floors, not_recorded=True)
    tabs = [{"id": t["id"], "label": t["label"], "rows": [dict(r) for r in t.get("rows") or []]}
            for t in saved["tabs"]]
    apply_floors(tabs, floors[0], floors[1], floors[2], floors[3])
    for t in tabs:
        t["rows"] = t["rows"][:top]
    when = saved.get("as_of") or ""
    return _past_result("options", day, None, saved.get("source") or "recorded",
                        f"The option movers as recorded after the {day} close"
                        + (f" ({when[11:16]} UTC)" if len(when) >= 16 else "") + ".", tabs, floors)


def record_options_close(router, now: Optional[datetime] = None) -> bool:
    """Keep today's option movers list once the session has closed. True when
    a list was saved. Only between 4:15pm and midnight New York on a trading
    day: before that the day is not over, after it the next day's list starts."""
    from alphadesk.desk.sessions import is_session
    if not router.owner:
        return False
    now = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/New_York"))
    day = now.date()
    if not is_session(day) or (now.hour, now.minute) < OPTIONS_RECORD_AFTER:
        return False
    if _recorded_movers(router.owner, "options", day.isoformat()):
        return False
    try:
        got = _build(router, f"record|{router.owner}|options", "options", 50, 0.0, (None, 0.0, 0.0))
    except NeedsKey:
        return False
    if not any(t.get("rows") for t in got.get("tabs") or []):
        return False
    _save_movers(router, "options", day.isoformat(), got.get("source") or "unknown",
                 {"tabs": got["tabs"], "source": got.get("source"), "as_of": got.get("as_of")})
    return True


#: A coin day is final some hours after midnight UTC, whichever midnight the
#: vendor's daily bar is aligned to.
CRYPTO_DAY_SETTLE_H = 6


def crypto_day_finished(day: str, now: Optional[datetime] = None) -> bool:
    now = now or datetime.now(timezone.utc)
    return day < (now - timedelta(hours=CRYPTO_DAY_SETTLE_H)).date().isoformat()


def crypto_days(count: int, before: Optional[str] = None) -> list[str]:
    """The last `count` finished coin days, newest first. Coins trade every
    day, so every finished calendar day is one."""
    now = datetime.now(timezone.utc)
    out: list[str] = []
    d = now.date()
    while len(out) < count:
        d -= timedelta(days=1)
        iso = d.isoformat()
        if crypto_day_finished(iso, now) and (before is None or iso < before):
            out.append(iso)
    return out


def _crypto_day(router, day: str) -> tuple[dict, str]:
    """(bars, vendor) for one coin day: the record first, then the vendor,
    recording a finished day it answered."""
    finished = crypto_day_finished(day)
    if finished:
        saved = _recorded_movers(router.owner, "crypto", day)
        if saved:
            return saved.get("bars") or {}, saved.get("vendor") or "recorded"
    key = f"cryptoday|{router.owner}|{day}"
    with _lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < SESSION_TTL_S:
        return hit[1], "alpaca"
    try:
        got = router.ask("crypto_market_day", day)
    except NeedsKey as exc:
        if getattr(exc, "failed", None):
            raise VendorRefused("; ".join(exc.failed.values())) from exc
        raise
    got = got if isinstance(got, dict) else {}
    vendor = router.answered_by or "alpaca"
    if got and finished and router.owner:
        _save_movers(router, "crypto", day, vendor, {"bars": got, "vendor": vendor})
    with _lock:
        _cache[key] = (time.time(), got)
    return got, vendor


def _crypto_session(router, day: str, top: int, min_price, min_turnover, min_liquidity, min_volatility) -> dict:
    """One past day's coin movers: that day's close against the day before,
    on Alpaca's dollar pairs, stablecoins out of Active, Gainers and Losers.
    A finished day's finished list is kept and read back whole."""
    floors = _floors_asked("crypto", min_price, min_turnover, min_liquidity, min_volatility, venue=True)
    finished = crypto_day_finished(day)
    fkey = _finished_key(day, top, *floors[:4])
    # The memory step the stock and ETF days have (2026-10-06): a finished
    # day's list is held here once read, so a second open does not go back to
    # the store (measured 107 ms each open without it, ~60 ms for stocks with
    # it). A finished day never changes, so the copy cannot go stale.
    mkey = f"cryptosession|{router.owner}|{fkey}"
    if finished:
        with _lock:
            hit = _cache.get(mkey)
        if hit and time.time() - hit[0] < SESSION_TTL_S:
            return hit[1]
        saved = _finished_get(router, "crypto", fkey)
        if saved:
            _remember(mkey, saved)
            return saved
    out = _build_crypto_session(router, day, top, floors)
    if finished:
        _finished_put(router, "crypto", fkey, out)
        _remember(mkey, out)
    return out


def _remember(key: str, value: dict) -> None:
    with _lock:
        if len(_cache) > 2048:
            _cache.clear()
        _cache[key] = (time.time(), value)


def _build_crypto_session(router, day: str, top: int, floors: tuple) -> dict:
    from alphadesk.providers.alpaca import crypto_tabs
    prev_day = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    try:
        bars, vendor = _crypto_day(router, day)
    except VendorRefused as exc:
        return _unavailable("crypto", day, str(exc))
    rows = []
    for sym, b in bars.items():
        close, was = b.get("close"), b.get("prev_close")
        if not close or not was:
            continue
        r = _row(sym, close, (close - was) / was * 100.0, b.get("volume"), name=sym.split("-")[0],
                 display=sym.split("-")[0])
        r["turnover"] = float(close) * float(b.get("volume") or 0)     # coins trade in fractions
        rows.append(r)
    lists = crypto_tabs(rows, 50)
    tabs = [{"id": ("most_active" if k == "active" else k), "label": lbl, "rows": lists.get(k) or []}
            for k, lbl in (("all", "All"), ("active", "Active"), ("gainers", "Gainers"), ("losers", "Losers"))]
    # The live order: the cheap floors first, the survivors measured, then the
    # floors that read a measurement (a wider cut when one was asked for).
    mp, mt, ml, mv = floors[0], floors[1], floors[2], floors[3]
    apply_floors(tabs, mp, mt)
    for t in tabs:
        t["rows"] = t["rows"][:max(top, 50) if (ml > 0 or mv > 0) else top]
    _enrich_coin_day_stats(router, tabs, day)
    apply_floors(tabs, 0.0, 0.0, ml, mv)
    for t in tabs:
        t["rows"] = t["rows"][:top]
    return _past_result("crypto", day, prev_day, vendor,
                        f"{day} close against {prev_day}, as {SOURCE_NAMES.get(vendor, vendor)}'s daily bars date them (UTC). "
                        f"Volume is that exchange's alone. Volatility and liquidity are the twenty days ending {day}.",
                        tabs, floors, liquidity_scope="venue")


def _enrich_coin_day_stats(router, tabs: list[dict], day: str) -> None:
    """A past coin day's volatility and liquidity over the twenty days ENDING
    THAT DAY (2026-10-05, the reader: the columns showed a dash). The coins'
    daily history is asked from now back far enough to hold twenty days
    before `day`, and every bar after it is dropped. A vendor that refuses
    leaves dashes, never a failed list."""
    syms = sorted({r["symbol"] for t in tabs for r in t["rows"]})
    if not syms:
        return
    try:
        back = (datetime.now(timezone.utc).date() - date.fromisoformat(day)).days
    except ValueError:
        return
    try:
        bars = router.get("crypto_daily_history", syms, back + STATS_DAYS + 3) or {}
    except Exception as exc:
        log.debug("coin day statistics: no daily history (%s)", exc)
        return
    for t in tabs:
        for r in t["rows"]:
            kept = [b for b in (bars.get(r["symbol"]) or [])
                    if b.get("ts") and b["ts"].astimezone(timezone.utc).date().isoformat() <= day]
            if kept:
                st = stats_from_bars([b["close"] for b in kept], [b["volume"] for b in kept], periods=365)
                r["volatility"], r["liquidity"] = st["volatility"], st["liquidity"]


SOURCE_NAMES = {"alpaca": "Alpaca", "recorded": "the recorded"}


def record_crypto_days(router, count: int = 15) -> int:
    """Record every finished coin day among the last `count` not saved yet."""
    if not router.owner:
        return 0
    from alphadesk.ledger import store
    have = set(store.recorded_movers_days(router.owner, "crypto"))
    saved = 0
    for day in sorted(d for d in crypto_days(count) if d not in have):
        try:
            bars, _vendor = _crypto_day(router, day)
        except (NeedsKey, VendorRefused) as exc:
            log.info("coin day %s not recorded: %s", day, exc)
            break
        saved += 1 if bars else 0
    return saved


def past_days(router, category: str, count: int, before: Optional[str] = None) -> list[str]:
    """The past days a category's stepper can offer, newest first."""
    if category == "crypto":
        return crypto_days(count, before)
    if category == "options":
        if not router.owner:
            return []
        from alphadesk.ledger import store
        return [d for d in store.recorded_movers_days(router.owner, "options") if before is None or d < before][:count]
    days = trading_sessions(router, count + 5)
    return [d for d in days if before is None or d < before][:count]


# ── finished lists (2026-10-05) ──────────────────────────────────────────
# A finished day's list as the tile shows it — floors applied, big moves
# checked, volatility, liquidity and names filled — kept per set of floors, so
# opening a recorded day again (after a restart too) asks no vendor anything.
# The raw bars stay recorded beside it, so a new floor or a fix to the
# calculation can still be worked out from them.

#: Below this share of rows with a volatility figure, a list is taken to have
#: met a vendor failure in its statistics and is not kept: it is worked out
#: again on the next open rather than frozen with dashes.
FINISHED_MIN_MEASURED = 0.8


#: Bumped when the calculation changes, so lists kept under an older one are
#: worked out again instead of read back (v2, 2026-10-05: the real source
#: named, corporate events measured as a holder's move; v3: a recorded day
#: saved before the source was kept says "unknown" rather than Polygon).
FINISHED_VERSION = "v6"


def _finished_key(day: str, top: int, mp: float, mt: float, ml: float, mv: float) -> str:
    return f"{FINISHED_VERSION}|{day}|{top}|{mp:g}|{mt:g}|{ml:g}|{mv:g}"


def _finished_get(router, cat: str, fkey: str) -> Optional[dict]:
    return _recorded_movers(router.owner, f"list:{cat}", fkey) or None


def finished_list_complete(result: dict) -> bool:
    """Whether a past day's list is worth keeping: not a refusal, not a closed
    day, and its statistics columns mostly filled."""
    if not isinstance(result, dict) or result.get("unavailable") or result.get("closed") or result.get("not_recorded"):
        return False
    rows = [r for t in result.get("tabs") or [] for r in t.get("rows") or []]
    if not rows:
        return False
    measured = sum(1 for r in rows if r.get("volatility") is not None)
    return measured >= FINISHED_MIN_MEASURED * len(rows)


def _finished_put(router, cat: str, fkey: str, result: dict) -> None:
    if router.owner and finished_list_complete(result):
        _save_movers(router, f"list:{cat}", fkey, result.get("source") or "unknown", result)


def prebuild_finished_lists(router, days: int = 5, top: int = 50) -> int:
    """Work out the default-floor lists of the last `days` finished days for
    stocks, ETFs and crypto, so the first open of one is already kept. Runs
    on the recorder's thread; a list already kept costs one read. Returns
    how many were built."""
    if not router.owner:
        return 0
    built = 0
    for cat in ("stocks", "etfs", "crypto"):
        for day in past_days(router, cat, days):
            if cat == "crypto":
                done = crypto_day_finished(day)
                floors = _floors_asked(cat, None, None, None, None, venue=True)
            else:
                done = session_finished(day)
                floors = _floors_asked(cat, None, None, None, None)
            if not done or _finished_get(router, cat, _finished_key(day, top, *floors[:4])):
                continue
            try:
                session_movers(cat, day, top=top)
                built += 1
            except Exception as exc:              # the reader's open works it out instead
                log.info("%s list for %s not built: %s", cat, day, exc)
    return built
