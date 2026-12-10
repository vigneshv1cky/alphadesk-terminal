"""EODHD's documented payloads, audited without a key on hand (2026-12-08).

Every shape here was measured against the vendor's demo token before the
adapter was written, and the HTTP helper is stubbed throughout: no test in
this file reaches the network.
"""

import json
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from alphadesk.providers import eodhd as eodhd_mod
from alphadesk.providers.base import EntitlementError, ProviderError


def _provider() -> eodhd_mod.EODHD:
    return eodhd_mod.EODHD(api_key="demo")


def _stub(monkeypatch, routes: dict) -> list[str]:
    """Route by URL fragment and record every URL asked for, so a test can
    prove the WINDOW that was sent and not only what came back."""
    calls: list[str] = []

    def fake_get(url: str, timeout: float = 20.0):
        calls.append(url)
        for fragment, payload in routes.items():
            if fragment in url:
                return payload
        raise AssertionError(f"unrouted url {url}")

    monkeypatch.setattr(eodhd_mod, "_get_json", fake_get)
    return calls


def _query(url: str) -> dict[str, list[str]]:
    return parse_qs(urlsplit(url).query)


# ── symbols ────────────────────────────────────────────────────────────────
# The app addresses bare US tickers; EODHD addresses listings.

def test_a_bare_ticker_gains_the_us_suffix_and_a_listing_keeps_its_own():
    assert eodhd_mod.eodhd_symbol("aapl") == "AAPL.US"
    assert eodhd_mod.eodhd_symbol("AAPL.US") == "AAPL.US"
    assert eodhd_mod.eodhd_symbol("AAPL.MI") == "AAPL.MI"


def test_a_suffix_is_stripped_back_to_the_bare_ticker():
    assert eodhd_mod.bare_symbol("AAPL.US") == "AAPL"
    assert eodhd_mod.bare_symbol("AAPL.MI") == "AAPL"
    assert eodhd_mod.bare_symbol("BRK-B.US") == "BRK-B"
    assert eodhd_mod.bare_symbol(" AAPL ") == "AAPL"


def test_it_carries_no_quote_so_a_delayed_price_is_never_drawn_as_the_current_one():
    """Measured on a paid key 2026-12-10: the REST "real-time" price was
    stamped 17:40 while the live print at 17:55 was different. This vendor is
    history, and the router hands quotes to whoever is actually live."""
    provider = _provider()
    assert not hasattr(provider, "quote")
    assert not hasattr(provider, "context")


# ── bars ───────────────────────────────────────────────────────────────────

def test_eod_rows_become_daily_bars_on_one_share_base(monkeypatch):
    """Three rows, oldest first, as the vendor sends them. The first is
    pre-split and its open/high/low are scaled by adjusted/close, so the bar
    body does not straddle two share bases."""
    calls = _stub(monkeypatch, {"/eod/AAPL.US": [
        {"date": "2026-12-04", "open": 198.0, "high": 202.0, "low": 196.0,
         "close": 200.0, "adjusted_close": 100.0, "volume": 1_000},
        {"date": "2026-12-07", "open": 100.5, "high": 102.0, "low": 100.0,
         "close": 101.0, "adjusted_close": 101.0, "volume": 2_000},
    ]})
    out = _provider().chart_series("AAPL", range_key="1M")
    assert out is not None and out["symbol"] == "AAPL"
    assert out["interval"] == "1d"
    assert [b["t"][:10] for b in out["bars"]] == ["2026-12-04", "2026-12-07"]
    old = out["bars"][0]
    assert (old["o"], old["h"], old["l"], old["c"], old["v"]) == (99.0, 101.0, 98.0, 100.0, 1_000)
    assert out["bars"][1]["c"] == 101.0
    # A daily series is complete by construction: it must NOT go through the
    # minute-density gate, which reported 0.1% coverage and hid the panes.
    assert out["coverage"] == 1.0 and out["indicators_reliable"] is True
    q = _query(calls[0])
    assert q["period"] == ["d"]
    # A date window, not an epoch one — the EOD endpoint takes ISO dates. The
    # newest page has no `to`: everything from `from` forward is today's.
    assert q["from"][0].count("-") == 2
    assert "to" not in q
    for k in ("rsi_9", "macd", "macd_signal", "coverage", "indicators_reliable", "intervals"):
        assert k in out


def test_a_long_range_is_daily_because_the_minute_feed_is_declared_for_1d_and_5d():
    p = _provider()
    table = p.chart_intervals()
    from alphadesk.ingest.prices import resolve_interval
    assert resolve_interval("1D", None, table) == "1m"
    assert resolve_interval("5D", None, table) == "1m"
    assert resolve_interval("1M", None, table) == "1d"
    assert resolve_interval("1M", "5m", table) == "1d"
    # The intervals EODHD really has, and no 15m/30m it would have to fake.
    assert list(table) == ["1m", "5m", "1h", "1d"]


def test_an_intraday_window_is_sent_as_epoch_seconds(monkeypatch):
    base = 1796700000
    calls = _stub(monkeypatch, {"/intraday/AAPL.US": [
        {"timestamp": base, "gmtoffset": -18000, "datetime": "2026-12-08 09:30:00",
         "open": 275.0, "high": 275.4, "low": 274.9, "close": 275.2, "volume": 900},
        {"timestamp": base + 60, "gmtoffset": -18000, "datetime": "2026-12-08 09:31:00",
         "open": 275.2, "high": 275.6, "low": 275.1, "close": 275.5, "volume": 800},
    ]})
    out = _provider().chart_series("AAPL", range_key="1D")
    assert out is not None and out["interval"] == "1m"
    q = _query(calls[0])
    assert q["interval"] == ["1m"]
    # Epoch SECONDS: a date string here is the trap this pins.
    frm, to = int(q["from"][0]), int(q["to"][0])
    assert frm > 1_000_000_000 and to > 1_000_000_000
    assert "-" not in q["from"][0] and "-" not in q["to"][0]
    # One range span plus the usual three-day pad, ending now.
    assert 345_000 <= to - frm <= 346_000


def test_a_history_page_ends_at_the_cursor_and_drops_bars_after_it(monkeypatch):
    from datetime import datetime, timedelta, timezone
    cursor = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
    stamps = [int((cursor - timedelta(minutes=2)).timestamp()),
              int((cursor - timedelta(minutes=1)).timestamp()),
              int((cursor + timedelta(minutes=1)).timestamp())]
    calls = _stub(monkeypatch, {"/intraday/AAPL.US": [
        {"timestamp": t, "open": 100.0, "high": 101.0, "low": 99.0,
         "close": 100.5, "volume": 10} for t in stamps
    ]})
    out = _provider().chart_series("AAPL", range_key="1D", before=cursor)
    assert out is not None
    q = _query(calls[0])
    assert int(q["to"][0]) == int(cursor.timestamp())
    # The bar AT the cursor and the one after it are the next page's.
    assert len(out["bars"]) == 2
    assert all(datetime.fromisoformat(b["t"]) < cursor for b in out["bars"])


def test_a_partial_last_bar_with_null_volume_is_not_a_bar(monkeypatch):
    base = 1796700000
    _stub(monkeypatch, {"/intraday/AAPL.US": [
        {"timestamp": base, "open": 275.0, "high": 275.4, "low": 274.9,
         "close": 275.2, "volume": 900},
        {"timestamp": base + 60, "open": 275.2, "high": 275.6, "low": 275.1,
         "close": 275.5, "volume": 800},
        # The session's forming bar: the vendor sends volume null.
        {"timestamp": base + 120, "open": 275.5, "high": 275.9, "low": 275.4,
         "close": 275.8, "volume": None},
    ]})
    out = _provider().chart_series("AAPL", range_key="1D")
    assert out is not None and len(out["bars"]) == 2
    assert out["bars"][-1]["c"] == 275.5


def test_an_intraday_series_is_whole_sessions_and_stops_at_the_newest_one(monkeypatch):
    """EODHD's REST intraday ends at the previous completed session, so a 1D
    window must not draw three hours of yesterday evening as today."""
    from datetime import datetime, timezone
    def row(day, hour, close):
        ts = int(datetime(2026, 12, day, hour, tzinfo=timezone.utc).timestamp())
        return {"timestamp": ts, "open": close, "high": close, "low": close,
                "close": close, "volume": 100}
    _stub(monkeypatch, {"/intraday/AAPL.US": [
        row(8, 18, 1.0), row(9, 18, 2.0), row(9, 21, 3.0),
        row(10, 14, 4.0), row(10, 15, 5.0),
    ]})
    one = _provider().chart_series("AAPL", range_key="1D")
    assert [b["c"] for b in one["bars"]] == [4.0, 5.0]
    five = _provider().chart_series("AAPL", range_key="5D")
    assert len(five["bars"]) == 5


# ── dividends and splits ───────────────────────────────────────────────────

def test_dividends_and_splits_are_parsed_and_sorted_newest_first(monkeypatch):
    calls = _stub(monkeypatch, {
        "/div/AAPL.US": [
            {"date": "2025-11-07", "declarationDate": "2025-10-30", "recordDate": "2025-11-10",
             "paymentDate": "2025-11-14", "value": 0.26, "unadjustedValue": 0.26, "currency": "USD"},
            {"date": "2026-02-06", "declarationDate": "2026-01-29", "recordDate": "2026-02-09",
             "paymentDate": "2026-02-13", "value": 0.27, "unadjustedValue": 0.27, "currency": "USD"},
        ],
        "/splits/AAPL.US": [
            {"date": "2014-06-09", "split": "7.000000/1.000000"},
            {"date": "2020-08-31", "split": "4.000000/1.000000"},
        ],
    })
    out = _provider().corporate_actions("aapl")
    assert out["symbol"] == "AAPL"
    assert [d["ex_date"] for d in out["dividends"]] == ["2026-02-06", "2025-11-07"]
    newest = out["dividends"][0]
    assert (newest["amount"], newest["adjusted_amount"], newest["currency"]) == (0.27, 0.27, "USD")
    assert newest["payment_date"] == "2026-02-13"
    assert out["splits"] == [{"date": "2020-08-31", "from": 1.0, "to": 4.0},
                             {"date": "2014-06-09", "from": 1.0, "to": 7.0}]
    # Newest first is OURS: the vendor answers oldest-first.
    assert "/div/AAPL.US" in calls[0] and "/splits/AAPL.US" in calls[1]


def test_a_split_ratio_that_does_not_parse_is_dropped_not_guessed():
    assert eodhd_mod._split_rows([{"date": "2020-08-31", "split": "not-a-ratio"},
                                  {"date": "2020-08-31", "split": "2/1"}]) == [
        {"date": "2020-08-31", "from": 1.0, "to": 2.0}]


def test_no_record_answers_none_so_the_next_vendor_is_asked(monkeypatch):
    _stub(monkeypatch, {"/div/NODIV.US": [], "/splits/NODIV.US": []})
    assert _provider().corporate_actions("NODIV") is None


# ── news ───────────────────────────────────────────────────────────────────

def test_news_keeps_the_bare_us_listing_only(monkeypatch):
    calls = _stub(monkeypatch, {"/news": [
        {"date": "2026-12-08T13:05:00+00:00", "title": "Apple ships",
         "content": "<p>First.</p><script>alert(1)</script><p>Second &amp; third.</p>",
         "link": "https://example.test/story-1",
         "symbols": ["AAPL.US", "AAPL.MI"], "tags": [], "sentiment": {"polarity": 0.2}},
    ]})
    arts = _provider().news_for_symbol("AAPL", limit=5)
    assert len(arts) == 1
    a = arts[0]
    assert a.symbols == ["AAPL"]                       # the US line, bare
    assert a.title == "Apple ships"
    assert "Second & third." in a.body and "<" not in a.body and "alert" not in a.body
    assert a.summary == a.body[:4000]
    assert a.published_at.startswith("2026-12-08T13:05:00")
    assert "s=AAPL.US" in calls[0] and "limit=5" in calls[0]


def test_a_story_filed_under_no_us_listing_is_tagged_by_the_ask(monkeypatch):
    _stub(monkeypatch, {"/news": [
        {"date": "2026-12-08T13:05:00+00:00", "title": "Apple in Milan",
         "content": "text", "link": "https://example.test/story-2", "symbols": ["AAPL.MI"]},
    ]})
    assert _provider().news_for_symbol("AAPL", limit=5)[0].symbols == ["AAPL"]


def test_the_symbol_ask_filters_the_window_and_sorts_newest_first(monkeypatch):
    _stub(monkeypatch, {"/news": [
        {"date": "2026-12-08T13:05:00+00:00", "title": "Newer", "content": "b",
         "link": "https://example.test/newer", "symbols": ["AAPL.US"]},
        {"date": "2026-01-02T13:05:00+00:00", "title": "Older", "content": "b",
         "link": "https://example.test/older", "symbols": ["AAPL.US"]},
    ]})
    from datetime import datetime, timezone
    since = datetime(2026, 12, 1, tzinfo=timezone.utc)
    got = _provider().fetch(since, limit=10, symbols=["AAPL"])
    assert [a.title for a in got] == ["Newer"]


def test_the_whole_feed_is_not_invented(monkeypatch):
    """No symbols: EODHD has no mixed window to poll, and the answer says so
    by returning nothing rather than by asking once per board symbol."""
    calls = _stub(monkeypatch, {})
    from datetime import datetime, timezone
    assert _provider().fetch(datetime(2026, 12, 1, tzinfo=timezone.utc), limit=20) == []
    assert calls == []


# ── refusals ───────────────────────────────────────────────────────────────

class _Body:
    def __init__(self, b: bytes):
        self.b = b

    def read(self) -> bytes:
        return self.b

    def close(self) -> None:
        pass


def _http_error(code: int, reason: str, body: bytes):
    def fake_open(req, timeout=20.0):
        raise HTTPError(req.full_url, code, reason, {}, _Body(body))
    return fake_open


def test_a_403_is_a_plan_refusal(monkeypatch):
    monkeypatch.setattr("urllib.request.urlopen", _http_error(
        403, "Forbidden", json.dumps({"error": "You are trying to request data from the API with an expired token"}).encode()))
    with pytest.raises(EntitlementError):
        eodhd_mod._get_json("https://eodhd.com/api/eod/AAPL.US?api_token=demo")


def test_a_401_is_a_refused_key(monkeypatch):
    monkeypatch.setattr("urllib.request.urlopen", _http_error(
        401, "Unauthorized", b"Unauthorized"))
    with pytest.raises(ProviderError) as exc:
        eodhd_mod._get_json("https://eodhd.com/api/eod/AAPL.US?api_token=wrong")
    assert "key refused" in str(exc.value)


def test_a_missing_key_never_asks_the_vendor(monkeypatch):
    calls = _stub(monkeypatch, {})
    with pytest.raises(ProviderError):
        eodhd_mod.EODHD(api_key="").chart_series("AAPL", range_key="1D")
    assert calls == []


# ── registration ───────────────────────────────────────────────────────────

def test_eodhd_registers_on_both_seams():
    from alphadesk.providers import registry
    got = registry.available()
    assert "eodhd" in got["prices"]
    assert "eodhd" in got["news"]
    assert registry.build("prices", "eodhd", api_key="k").name == "eodhd"
    assert registry.build("news", "eodhd", api_key="k").name == "eodhd"
