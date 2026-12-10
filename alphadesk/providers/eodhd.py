"""EODHD (EOD Historical Data) — a PARTIAL adapter, registered on both the
prices and the news seam.

WHAT IT ANSWERS: end-of-day and intraday bars, a real-time quote, the
dividend and split record, and one symbol's news. Nothing else is written
here, and nothing returns None as a placeholder: the data router offers a
vendor only for a method it actually has (`callable(getattr(..., method,
None))`), so an absent method means "not carried" and the surface falls
through to the next provider instead of this one guessing.

NEWS IS PER SYMBOL, AND THAT IS SAID IN CODE RATHER THAN DISCOVERED LATER.
EODHD's news API is filtered by ticker; it does not publish the
whole-market window this app's poll reads, and asking it once per board
symbol would be N requests a cycle for a feed that would still miss every
company the reader is not watching. So `fetch` with no `symbols` returns an
empty list rather than inventing a window, and `news_for_symbol` answers the
ask a symbol's panel makes. `READS_SYMBOL = True` and `PAGES_BACK = False`
tell ingest/news.py the same thing without it having to sniff a signature —
the same declarations Finnhub added in 2026-12-07.

SYMBOLS: the app is bare-ticker and EODHD wants a market suffix. Anything
leaving here gains `.US`; anything coming back is stripped to the bare
ticker, so a returned field always matches a chip.

THE KEY RIDES IN THE URL because EODHD publishes no header or bearer form.
That is the vendor's shape, not a choice; the error paths raise without
chaining the HTTPError, whose URL carries the token, so a refusal never
drags the key into a log.
"""

from __future__ import annotations

import http.client as _http_client
import logging
from datetime import date, datetime, timedelta, timezone

from alphadesk.providers.base import Article, EntitlementError, ProviderError
from alphadesk.providers.news import MAX_STORY_TICKERS, _strip_html
from alphadesk.providers.registry import register

log = logging.getLogger("alphadesk.providers.eodhd")

_BASE = "https://eodhd.com/api"


# ── symbols ────────────────────────────────────────────────────────────────
# EODHD addresses listings, not companies: AAPL.US, AAPL.MI, AAPL.DE. The app
# addresses bare US tickers, so the suffix is added on the way out and removed
# on the way back.

def eodhd_symbol(symbol: str) -> str:
    """`AAPL` → `AAPL.US`. A symbol that already names a market keeps it, so
    a caller that knows a listing is not overridden."""
    s = str(symbol or "").strip().upper()
    if not s:
        raise ProviderError("no symbol")
    return s if "." in s else f"{s}.US"


def bare_symbol(symbol: str) -> str:
    """`AAPL.US` → `AAPL`, `BRK-B.US` → `BRK-B`. The app's tickers carry no
    market suffix and a returned field with one would not match a chip."""
    return str(symbol or "").strip().upper().rsplit(".", 1)[0]


# ── HTTP ───────────────────────────────────────────────────────────────────

def _get_json(url: str, timeout: float = 20.0):
    """One bounded GET, with the key already in `url` (EODHD's only auth
    form). A 401 is the CREDENTIAL and a 403 is the PLAN, kept apart because
    the router reports them differently: a key refusal is a prompt naming the
    key, a plan refusal is remembered so the next vendor can answer.

    Nothing is chained (`from None`) on purpose: urllib's HTTPError carries
    the request URL, and that URL carries the api_token.
    """
    import json as _json
    from urllib.error import HTTPError, URLError
    from urllib.request import Request, urlopen

    req = Request(url, headers={"User-Agent": "AlphaDesk/1.0",
                                "Accept": "application/json"})
    try:
        with urlopen(req, timeout=timeout) as resp:
            return _json.loads(resp.read().decode("utf-8", "replace"))
    except HTTPError as exc:
        detail = ""
        try:
            raw = exc.read().decode("utf-8", "replace").strip()
            try:
                body = _json.loads(raw)
            except ValueError:
                body = None
            if isinstance(body, dict):
                detail = str(body.get("error") or body.get("message") or "")[:200]
            else:
                detail = raw[:200]
        except Exception:                          # a body we cannot read changes nothing
            pass
        tail = f": {detail}" if detail else ""
        if exc.code == 401:
            raise ProviderError(f"EODHD key refused (HTTP 401{tail})") from None
        if exc.code in (402, 403):
            raise EntitlementError(f"EODHD plan does not include this (HTTP {exc.code}{tail})") from None
        raise ProviderError(f"HTTP {exc.code} {exc.reason}") from None
    except URLError as exc:
        raise ProviderError(f"unreachable: {exc.reason}") from None
    except (OSError, _http_client.HTTPException) as exc:
        # A body cut short, a reset or a timeout mid-read is the vendor's
        # trouble: a ProviderError the callers already handle, not a crash.
        raise ProviderError(f"connection failed: {type(exc).__name__}") from None
    except ValueError:
        raise ProviderError("response was not JSON") from None


# ── pure value helpers ─────────────────────────────────────────────────────

def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None                     # a NaN is not a figure


def _rows(payload, what: str) -> list:
    """A list answer, or the vendor's own error sentence. EODHD answers a
    refused or unknown listing with a 200 and an `{"error": …}` body on some
    routes, which would otherwise read as an empty series."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict) and payload.get("error"):
        raise ProviderError(f"EODHD {what}: {str(payload['error'])[:200]}")
    return []


def _scale(value, ratio: float) -> float | None:
    """A price restated onto another share base, or None where the vendor
    sent no figure (build_series_payload drops a bar with no OHLC anyway)."""
    x = _num(value)
    return None if x is None else round(x * ratio, 6)


def _day_ts(day: date) -> datetime:
    """A daily bar is stamped at New York midnight, like every other daily
    source here, so a bar dated the 10th does not render as the 9th."""
    from alphadesk.config import ET
    return datetime(day.year, day.month, day.day, tzinfo=ET)


def _epoch(when: datetime) -> int:
    """EODHD's intraday window is epoch SECONDS, not a date. A naive instant
    is taken as UTC, the same reading the chart route gives one."""
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return int(when.timestamp())


def _published(raw) -> datetime | None:
    """EODHD stamps news with an offset. Kept in UTC so a window compares and
    sorts against every other feed's articles."""
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        at = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at.replace(tzinfo=timezone.utc) if at.tzinfo is None else at.astimezone(timezone.utc)


def _dividend_rows(rows) -> list[dict]:
    """EODHD's dividends → the corporate_actions shape, NEWEST FIRST.

    `value` is restated for splits and `unadjustedValue` is the cash the
    holder was paid, so they are the adjusted and declared figures the shape
    already carries — nothing is derived. A payload with only `value` states
    the same number as both, which is true of a company that never split.
    """
    out: list[dict] = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        ex = str(r.get("date") or "")[:10]
        if not ex:
            continue
        paid = _num(r.get("unadjustedValue"))
        adjusted = _num(r.get("value"))
        out.append({
            "ex_date": ex,
            "amount": paid if paid is not None else adjusted,
            "adjusted_amount": adjusted if adjusted is not None else paid,
            "currency": r.get("currency"),
            "declaration_date": str(r.get("declarationDate") or "")[:10] or None,
            "record_date": str(r.get("recordDate") or "")[:10] or None,
            "payment_date": str(r.get("paymentDate") or "")[:10] or None,
        })
    out.sort(key=lambda r: r["ex_date"], reverse=True)
    return out


def _split_rows(rows) -> list[dict]:
    """EODHD's splits → the corporate_actions shape, NEWEST FIRST.

    The vendor writes a ratio as a string, "2.000000/1.000000", numerator
    first: two new shares for one old. The app's shape is `{from, to}` in the
    same order Polygon and Alpha Vantage use. A ratio that does not parse is
    dropped rather than guessed at.
    """
    out: list[dict] = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        day = str(r.get("date") or "")[:10]
        try:
            numerator, denominator = (float(p) for p in str(r.get("split") or "").split("/", 1))
        except (TypeError, ValueError):
            continue
        if day and numerator > 0 and denominator > 0:
            out.append({"date": day, "from": denominator, "to": numerator})
    out.sort(key=lambda r: r["date"], reverse=True)
    return out


def _article(row: dict, asked: str | None) -> Article | None:
    """One EODHD news row → `Article`. Only a US LISTING is kept: a story
    tagged `AAPL.US` and `AAPL.MI` is about the company, and the app's
    tickers are the US line. A row the feed filed under no US listing still
    came from an ask about one, so the ask names it."""
    if not isinstance(row, dict):
        return None
    published = _published(row.get("date"))
    title = str(row.get("title") or "").strip()
    url = str(row.get("link") or "").strip()
    if published is None or not title:
        return None
    tickers: list[str] = []
    for tag in row.get("symbols") or []:
        text = str(tag or "").strip().upper()
        if text.endswith(".US"):
            bare = bare_symbol(text)
            if bare and bare not in tickers:
                tickers.append(bare)
    if not tickers and asked:
        tickers = [asked]
    if not tickers:
        return None
    body = _strip_html(str(row.get("content") or ""))
    return Article(
        id=f"eodhd-{url or f'{published.isoformat()}|{title}'}",
        title=title,
        url=url,
        published_at=published.isoformat(),
        symbols=tickers[:MAX_STORY_TICKERS],
        # EODHD sends one text field and no teaser; the list shows the opening
        # of the same prose the reader holds, never a summary of it.
        summary=body[:4000],
        source=str(row.get("source") or "EODHD"),
        body=body,
    )


class EODHD:
    """EOD Historical Data. Config: the user's EODHD key, passed in — the
    environment is never read here.

    PARTIAL BY CONSTRUCTION (see the module docstring): bars, a real-time
    quote, corporate actions and per-symbol news. Fundamentals, ownership,
    analyst consensus, movers, options and calendars are other vendors'
    surfaces and are simply absent, so the router asks the next one.

    Charts go through `ingest.prices.build_series_payload` with the interval
    resolved against THIS provider's table, so a series carries the same
    indicator math and the same coverage verdict as every other vendor's.
    """

    name = "eodhd"
    capabilities = ("full_bodies",)

    #: Read by ingest/news.py instead of inspecting `fetch` (2026-12-07): the
    #: signature accepts `symbols` and `until`, but the vendor answers only
    #: the newest slice for ONE ticker — there is no whole-feed page to walk
    #: backwards, and no coin pairs.
    READS_SYMBOL = True
    PAGES_BACK = False
    READS_CRYPTO = False

    _BASE = _BASE

    def __init__(self, *, api_key: str | None = None, api_secret: str | None = None) -> None:
        # Explicit config wins; the key vault builds per-user instances this
        # way. api_secret is accepted for interface symmetry and unused —
        # EODHD auths with one key.
        self.api_key = (api_key or "").strip()

    def _need_key(self) -> None:
        if not self.api_key:
            raise ProviderError("no EODHD key")

    def _api(self, path: str, **params):
        from urllib.parse import urlencode
        self._need_key()
        query = urlencode({"api_token": self.api_key, "fmt": "json", **params})
        return _get_json(f"{self._BASE}{path}?{query}")

    # ── bars ───────────────────────────────────────────────────────────────

    # EODHD's intraday endpoint serves 1m, 5m and 1h — 15m and 30m are not
    # intervals it has, so they are NOT declared and a saved preference for
    # one is resolved down to a bar this feed really carries. `max_days` is
    # what keeps a long range off the minute feed: intraday is for 1D and 5D,
    # daily for 1M and beyond, and `resolve_interval` reads this table to do
    # the stepping, which is why the numbers are five.
    _INTERVALS: dict[str, dict] = {
        "1m": {"n": 1, "unit": "Min", "max_days": 5, "label": "1 min"},
        "5m": {"n": 5, "unit": "Min", "max_days": 5, "label": "5 mins"},
        "1h": {"n": 1, "unit": "Hour", "max_days": 5, "label": "1 hour"},
        "1d": {"n": 1, "unit": "Day", "max_days": None, "label": "1 day"},
    }

    def chart_intervals(self) -> dict[str, dict]:
        return self._INTERVALS

    def _eod_bars(self, sym: str, start: date | None, end: date | None) -> list[dict]:
        params: dict = {"period": "d"}
        if start is not None:
            params["from"] = start.isoformat()
        if end is not None:
            params["to"] = end.isoformat()
        rows = _rows(self._api(f"/eod/{sym}", **params), "eod")
        bars: list[dict] = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            try:
                day = date.fromisoformat(str(r.get("date") or "")[:10])
            except ValueError:
                continue
            close = _num(r.get("close"))
            adjusted = _num(r.get("adjusted_close"))
            # EODHD restates the CLOSE for splits and dividends and leaves
            # open/high/low as traded. Scaling the other three by the same
            # ratio keeps one bar on one share base; using them raw would
            # draw a split as a 50% day inside the candle body.
            ratio = (adjusted / close) if (close and adjusted is not None) else 1.0
            bars.append({
                "ts": _day_ts(day),
                "open": _scale(r.get("open"), ratio),
                "high": _scale(r.get("high"), ratio),
                "low": _scale(r.get("low"), ratio),
                "close": adjusted if adjusted is not None else close,
                "volume": _num(r.get("volume")) or 0.0,
            })
        bars.sort(key=lambda b: b["ts"])
        return bars

    def _intraday_bars(self, sym: str, interval: str, start: datetime,
                       end: datetime | None) -> list[dict]:
        frm = _epoch(start)
        to = _epoch(end or datetime.now(timezone.utc))
        if to <= frm:
            return []
        rows = _rows(self._api(f"/intraday/{sym}", interval=interval, **{"from": frm, "to": to}),
                     "intraday")
        bars: list[dict] = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            # The session's last bar carries a null volume while it is still
            # forming: it is not a finished bar, and a zeroed one would move
            # the day's volume and the indicator warm-up.
            if r.get("volume") is None:
                continue
            ts = _num(r.get("timestamp"))
            if ts is None:
                continue
            bars.append({
                "ts": datetime.fromtimestamp(ts, tz=timezone.utc),
                "open": _num(r.get("open")), "high": _num(r.get("high")),
                "low": _num(r.get("low")), "close": _num(r.get("close")),
                "volume": _num(r.get("volume")) or 0.0,
            })
        bars.sort(key=lambda b: b["ts"])
        return bars

    def chart_series(self, symbol: str, days: int = 2, range_key: str | None = None,
                     interval: str | None = None, before=None, need: int | None = None) -> dict | None:
        self._need_key()
        from alphadesk.config import ET, now_et
        from alphadesk.ingest import prices as ip

        sym = bare_symbol(symbol)
        rk = (range_key or "1D").upper()
        table = self.chart_intervals()
        used = ip.resolve_interval(rk, interval, table)
        spec = table.get(used) or table["1d"]
        intraday = str(spec.get("unit") or "Day") in ("Min", "Hour")
        vendor_sym = eodhd_symbol(sym)
        now = now_et()

        # A history page reaches one range-span back, and twice as far again
        # each time the page came back too thin to fill the chart's blank
        # left side — the same widening every bar source here uses.
        windows: list[tuple[datetime | None, datetime | None]] = []
        if before is not None:
            floor = ip.history_floor(used, now)
            windows = [(w[0], before) for w in ip.page_attempts(rk, before, floor)]
            if not windows:
                return None
        elif rk == "YTD":
            windows = [(datetime(now.year, 1, 1, tzinfo=ET), None)]
        elif rk == "MAX":
            windows = [(None, None)]                  # the vendor's whole record
        else:
            span_days = ip.RANGE_DAYS.get(rk, days)
            windows = [(now - timedelta(days=span_days + 3), None)]

        bars: list[dict] = []
        for start, end in windows:
            if intraday:
                got = self._intraday_bars(vendor_sym, used, start or now, end)
            else:
                got = self._eod_bars(vendor_sym, start.date() if start else None,
                                     end.date() if end else None)
            if before is not None:
                got = [b for b in got if b["ts"] < before]
            # A wider window that brought nothing new is the vendor's floor at
            # this interval, not a reason to ask again.
            if bars and len(got) <= len(bars):
                break
            bars = got
            if before is None or not ip.page_is_thin(bars, need):
                break
        # A widened window can overshoot; the page keeps the bars nearest the
        # cursor, which are the ones that join what the chart already holds.
        if before is not None:
            bars = ip.page_trim(bars, need)
        # Minute bars answer to the minute-density gate; everything coarser is
        # complete by construction — the split every vendor here makes. A
        # daily series sent through the minute gate reads as 0.1% coverage and
        # hides its own indicators.
        stats = None if used in ("1m", "2m") else ip._daily_coverage(bars)
        return ip.build_series_payload(sym, bars, used, range_key=rk,
                                       interval=interval, stats=stats, table=table)

    # ── quote ──────────────────────────────────────────────────────────────

    def _realtime(self, symbol: str) -> dict | None:
        sym = bare_symbol(symbol)
        data = self._api(f"/real-time/{eodhd_symbol(sym)}")
        price = _num(data.get("close")) if isinstance(data, dict) else None
        # A zero is not a quote: the endpoint answers one for a listing it
        # cannot price, and a 0.00 row reads as a crashed stock.
        if price is None or price <= 0:
            return None
        return data

    def context(self, symbol: str) -> dict | None:
        self._need_key()
        data = self._realtime(symbol)
        if not data:
            return None
        return {
            "symbol": bare_symbol(symbol),
            "price": _num(data.get("close")),
            "change_pct": _num(data.get("change_p")),
            "prev_close": _num(data.get("previousClose")),
            "day_low": _num(data.get("low")), "day_high": _num(data.get("high")),
        }

    def quote(self, symbol: str) -> dict | None:
        """The equity-overview readout, as far as this endpoint goes: last
        price, the day's range and the previous close. EODHD's real-time
        answer carries no volume, no 52-week range and no valuation multiple,
        so those rows are absent rather than filled with a zero — the
        overview renders the rows it has."""
        self._need_key()
        data = self._realtime(symbol)
        if not data:
            return None
        return {
            "symbol": bare_symbol(symbol),
            "price": _num(data.get("close")),
            "change_pct": _num(data.get("change_p")),
            "previous_close": _num(data.get("previousClose")),
            "open": _num(data.get("open")),
            "day_low": _num(data.get("low")), "day_high": _num(data.get("high")),
            "currency": "USD",
            "source": "EODHD",
        }

    # ── dividends and splits ───────────────────────────────────────────────

    def corporate_actions(self, symbol: str) -> dict | None:
        """The dividend and split record, newest first. Both endpoints answer
        oldest-first, so the ordering the chart and the panels expect is put
        on here rather than left to each reader."""
        self._need_key()
        sym = bare_symbol(symbol)
        vendor_sym = eodhd_symbol(sym)
        dividends = _dividend_rows(_rows(self._api(f"/div/{vendor_sym}"), "dividends"))
        splits = _split_rows(_rows(self._api(f"/splits/{vendor_sym}"), "splits"))
        if not dividends and not splits:
            return None                               # "not carried", so the next vendor is asked
        return {"symbol": sym, "dividends": dividends, "splits": splits}

    # ── news ───────────────────────────────────────────────────────────────

    def news_for_symbol(self, symbol: str, limit: int = 50) -> list[Article]:
        """One symbol's own stories, NEWEST FIRST.

        The only shape this feed answers. `limit` bounds what is asked for,
        and the vendor answers its newest slice — there is no date filter in
        the endpoint this adapter uses, so an old window is served from
        whatever of that slice falls inside it, never by inventing stories.
        """
        self._need_key()
        asked = bare_symbol(symbol)
        page = max(1, min(int(limit), 1000))
        rows = _rows(self._api("/news", s=eodhd_symbol(asked), limit=page), "news")
        out = [a for a in (_article(r, asked) for r in rows) if a is not None]
        out.sort(key=lambda a: a.published_at, reverse=True)
        return out

    def fetch(self, since: datetime, limit: int = 200, until: datetime | None = None,
              symbols: list[str] | None = None) -> list[Article]:
        """Articles at or after `since`, newest first.

        WITH NO SYMBOLS THIS RETURNS NOTHING, deliberately. EODHD publishes
        no whole-market window to poll — its news API is filtered by ticker —
        and one request per board symbol every cycle is not a feed, it is a
        fan-out that still cannot discover a company the reader is not
        watching. `news_for_symbol` is the half that works, and this method
        is where ingest/news.py reaches it for a symbol's panel.
        """
        self._need_key()
        if not symbols:
            return []
        floor = since if since.tzinfo else since.replace(tzinfo=timezone.utc)
        edge = None
        if until is not None:
            edge = until if until.tzinfo else until.replace(tzinfo=timezone.utc)
        # The endpoint has no date range here, so a wider slice is the only
        # way a month-old `since` is reached at all; 100 keeps one ask to a
        # payload a panel can wait for.
        page = max(1, min(1000, max(int(limit), 100)))
        out: list[Article] = []
        seen: set[str] = set()
        for raw in symbols:
            sym = bare_symbol(raw)
            if not sym:
                continue
            for a in self.news_for_symbol(sym, page):
                if a.id in seen:
                    continue
                published = datetime.fromisoformat(a.published_at)
                if published < floor or (edge is not None and published > edge):
                    continue
                seen.add(a.id)
                out.append(a)
        out.sort(key=lambda a: a.published_at, reverse=True)
        return out[:max(1, int(limit))]


register("prices", EODHD.name, EODHD)
register("news", EODHD.name, EODHD)
