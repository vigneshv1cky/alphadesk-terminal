"""A SCRAPED SOURCE (2026-09-22): a vendor with no key, switched on from the
Account page, asked only after every vendor the reader keyed, and marked as
scraped wherever its answers surface."""

import pytest

from alphadesk.providers import catalogue
from alphadesk.providers.registry import DataRouter
from alphadesk.providers.scraped import SCRAPED_SOURCES, YahooPrices, is_scraped


def test_a_scraped_source_needs_no_credential():
    """Every other provider is built from a sealed key; this one takes the
    same call and ignores it, which is what lets the Account page offer a
    button where the others need a field."""
    assert YahooPrices().name == "yahoo"
    assert YahooPrices(api_key=None, api_secret=None).official is False
    assert is_scraped("yahoo") and not is_scraped("alpaca") and not is_scraped(None)


def test_the_catalogue_calls_it_unofficial_and_lists_it_against_no_surface():
    """The ordering is not a special case in the router: a surface names the
    vendors that serve it, and a connected vendor named by none is asked
    after all of them. Listing a scraped source on a surface would put it
    ahead of a keyed vendor for some reader, which is the one thing it must
    never do."""
    assert catalogue.VENDORS["yahoo"].official is False
    assert catalogue.VENDORS["yahoo"].signup == ""          # nothing to sign up for
    for surface in catalogue.SURFACES.values():
        assert "yahoo" not in [n for n, _ in surface.vendors], surface.id
    # Every keyed vendor stays official.
    assert all(v.official for v in catalogue.VENDORS.values() if v.name not in SCRAPED_SOURCES)


class _Keyed:
    name = "keyed"
    def quote(self, symbol):
        return {"symbol": symbol, "price": 1.0, "vendor": "keyed"}


class _Scraped:
    name = "yahoo"
    official = False
    def quote(self, symbol):
        return {"symbol": symbol, "price": 2.0, "vendor": "yahoo"}


def test_a_keyed_vendor_is_asked_before_a_scraped_one():
    both = DataRouter("u1", {"yahoo": _Scraped(), "keyed": _Keyed()})
    # The quote surface lists real vendors; neither of these is on it, so the
    # walk falls to the unlisted ones — alphabetically "keyed" then "yahoo".
    assert both.ask("quote", "NVDA", surface="quote")["vendor"] == "keyed"
    alone = DataRouter("u1", {"yahoo": _Scraped()})
    assert alone.ask("quote", "NVDA", surface="quote")["vendor"] == "yahoo"


def test_a_null_bar_is_dropped_rather_than_read_as_zero():
    """The endpoint writes null into every parallel array for a minute that
    did not trade. A null close taken as zero would draw the price falling to
    nothing, so the bar is dropped instead."""
    result = {
        "timestamp": [1_790_000_000, 1_790_000_060, 1_790_000_120],
        "indicators": {"quote": [{"open": [10.0, None, 10.4], "high": [10.2, None, 10.5],
                                  "low": [9.9, None, 10.3], "close": [10.1, None, 10.45],
                                  "volume": [1000, None, 1200]}]},
    }
    bars = YahooPrices._bars(result)
    assert [b["close"] for b in bars] == [10.1, 10.45]
    assert [b["volume"] for b in bars] == [1000.0, 1200.0]
    assert bars[0]["ts"] < bars[1]["ts"]


def test_a_missing_volume_reads_as_zero_not_as_none():
    result = {"timestamp": [1_790_000_000],
              "indicators": {"quote": [{"open": [1.0], "high": [1.0], "low": [1.0],
                                        "close": [1.0], "volume": [None]}]}}
    assert YahooPrices._bars(result)[0]["volume"] == 0.0


def test_it_cannot_page_backwards_and_says_so():
    """The endpoint answers a range ending now, so a reader panning left past
    the oldest bar cannot be served. None is the contract's way of saying the
    history ends here — better than a second copy of the same window."""
    assert YahooPrices().chart_series("NVDA", range_key="1M", before=object()) is None


@pytest.mark.parametrize("range_key,interval,served", [
    ("1D", "1m", "1m"),
    ("5D", "1m", "1m"),      # one-minute bars reach 7 days, so five of them fit
    ("1M", "1m", "5m"),      # a month does not: the next size up reaches 60 days
    ("1Y", "1m", "1h"),      # coarsened step by step until one reaches a year
    ("MAX", "1m", "1d"),     # only daily bars run to the start of the listing
    ("1M", "4h", "1h"),      # an interval it does not serve, at the nearest coarser
])
def test_a_range_deeper_than_the_bar_reaches_is_coarsened(range_key, interval, served, monkeypatch):
    """A short series over a long range would read as a thin feed rather than
    a limit, so the coarser bar is served and the payload reports which."""
    seen = {}
    def fake(self, symbol, rng, itv):
        seen["interval"] = itv
        return None
    monkeypatch.setattr(YahooPrices, "_chart", fake)
    YahooPrices().chart_series("NVDA", range_key=range_key, interval=interval)
    assert seen["interval"] == served


def test_the_agent_can_resolve_a_vendor_name_it_was_given():
    """Every tool names the vendor that answered it. This is what turns that
    name into a judgement: whether the figures were licensed or read off a
    page. Called, not merely registered — the first version of this tool
    raised on its first line because a name was out of scope.

    It answers without a reader too — the standalone server has no identity,
    and the catalogue is the same for everyone; only `connected` is theirs."""
    from alphadesk import mcp_server
    out = mcp_server.data_sources()
    assert out["connected"] == []
    assert "yahoo" in out["scraped"]
    by_name = {r["name"]: r for r in out["sources"]}
    assert by_name["yahoo"]["official"] is False
    assert by_name["alpaca"]["official"] is True
    # A scraped source names no panel, because it is asked wherever nothing
    # keyed answered rather than for a listed surface.
    assert by_name["yahoo"]["serves"] == ["whatever no keyed vendor carried"]
    assert by_name["alpaca"]["serves"]


# ── Nasdaq's calendars ────────────────────────────────────────────────────

from alphadesk.providers.scraped import NasdaqCalendars  # noqa: E402


def test_a_window_wider_than_the_source_can_serve_is_refused():
    """Each calendar is a day at a time, so a wide window is a long queue of
    requests. Refusing it lets the router move on and the panel say what it
    could not fill — truer than a calendar quietly missing its later half."""
    n = NasdaqCalendars()
    assert n._days("2026-01-01", "2026-09-30") is None
    assert n.earnings_calendar("2026-01-01", "2026-09-30") is None
    assert n.dividend_calendar("2026-01-01", "2026-09-30") is None
    assert n.split_calendar("2026-01-01", "2026-09-30") is None
    # Backwards, and unparseable, are refused the same way.
    assert n._days("2026-09-30", "2026-09-01") is None
    assert n._days("not-a-date", "2026-09-30") is None


def test_only_weekdays_are_asked_for():
    """No corporate calendar lists a Saturday, so asking for one is a request
    spent to be told nothing."""
    days = NasdaqCalendars()._days("2026-09-18", "2026-09-22")   # Friday to Tuesday
    assert days == ["2026-09-18", "2026-09-21", "2026-09-22"]


def _clear_scraped():
    """Empty the SHARED scraped store (2026-09-25, #71). It replaced the
    per-reader dict these tests used to clear, and it lives in the database
    so a row survives the process — which is the point, and also why a test
    must start from empty."""
    from alphadesk.ledger import store
    store.init()
    with store._lock, store._connect() as conn:
        conn.execute("DELETE FROM scraped_data")


def _fill_now(monkeypatch):
    """Run the background fill INLINE (2026-09-24, #67).

    The calendars defer their reads to a pool thread now, so a test that
    stubs the fetch and calls the method straight through would assert
    nothing. This keeps every assertion about SHAPE — one request for
    splits, the parse of a day's rows — and runs the same fill path the
    server uses, which makes these stronger than when they blocked."""
    from alphadesk.ingest import background_fill
    from alphadesk.providers import scraped

    _clear_scraped()
    monkeypatch.setattr(background_fill, "submit",
                        lambda kind, owner, symbols, job, pool=None: (job(sorted(symbols)), 0)[1])


def test_the_splits_route_is_asked_once_because_it_ignores_the_date(monkeypatch):
    """MEASURED 2026-09-22: this route answers the same upcoming list
    whatever date it is given. Asking per day put every split in the calendar
    once per day of the window — thirteen splits returned as sixty-five rows
    — and carried in dates weeks past the window's end. One request,
    filtered here."""
    calls = []
    same_list_every_time = [
        {"symbol": "ZCSH", "ratio": "3 : 1", "executionDate": "9/30/2026"},
        {"symbol": "DXJ", "ratio": "2 : 1", "executionDate": "10/9/2026"},   # past the window
        {"symbol": "ZCSH", "ratio": "3 : 1", "executionDate": "9/30/2026"},  # and repeated
    ]
    _fill_now(monkeypatch)
    n = NasdaqCalendars()
    n._rows = lambda path, holder="rows": (calls.append(path), same_list_every_time)[1]
    n.split_calendar("2026-09-23", "2026-09-30")     # queues and, here, fills
    rows = n.split_calendar("2026-09-23", "2026-09-30")
    assert len(calls) == 1, "one request, not one per day"
    assert rows == [{"symbol": "ZCSH", "date": "2026-09-30", "to": 3.0, "from": 1.0,
                     "kind": None, "source": "nasdaq"}]


def test_a_stated_session_is_carried_and_a_missing_one_stays_silent(monkeypatch):
    """The session is the one fact no free key states, and the reason this
    source is worth having. A company that states none must not be given
    one — the calendar predicts it from filing history instead."""
    _fill_now(monkeypatch)
    n = NasdaqCalendars()
    n._rows = lambda path, holder="rows": [
        {"symbol": "CTAS", "time": "time-pre-market", "epsForecast": "$1.35", "marketCap": "$78,656,864,000"},
        {"symbol": "XXXX", "time": "time-after-hours", "epsForecast": "N/A", "marketCap": "N/A"},
        {"symbol": "YYYY", "time": "time-not-supplied", "epsForecast": "$0.10", "marketCap": "$1,000"},
    ]
    n.earnings_calendar("2026-09-23", "2026-09-23")   # queues and, here, fills
    rows = {r["symbol"]: r for r in n.earnings_calendar("2026-09-23", "2026-09-23")}
    assert rows["CTAS"]["session"] == "BMO" and rows["CTAS"]["confirmed"] is True
    assert rows["CTAS"]["eps_estimate"] == 1.35 and rows["CTAS"]["market_cap"] == 78_656_864_000.0
    assert rows["XXXX"]["session"] == "AMC" and rows["XXXX"]["eps_estimate"] is None
    assert rows["YYYY"]["session"] is None and rows["YYYY"]["confirmed"] is False


def test_a_figure_written_for_a_page_is_read_as_a_number_or_not_at_all():
    money = NasdaqCalendars._money
    assert money("$78,656,864,000") == 78_656_864_000.0
    assert money("15.00") == 15.0
    assert money("N/A") is None and money("--") is None and money("") is None and money(None) is None
    us = NasdaqCalendars._us_date
    assert us("9/23/2026") == "2026-09-23" and us("2026-09-23") == "2026-09-23"
    assert us("N/A") is None and us("") is None and us(None) is None


def test_a_halt_is_a_record_with_its_own_clock():
    """A halt is a catalyst nothing else here carries: the exchange stopped
    the stock at a stated time for a stated reason. The record is handed over
    whole — code included — and the times are the exchange's, in New York."""
    feed = """<rss><channel>
      <item><ndaq:IssueSymbol>JAGX</ndaq:IssueSymbol><ndaq:IssueName>Jaguar Health, Inc. Cmn</ndaq:IssueName>
        <ndaq:Market>NASDAQ</ndaq:Market><ndaq:ReasonCode>LUDP</ndaq:ReasonCode>
        <ndaq:HaltDate>09/22/2026</ndaq:HaltDate><ndaq:HaltTime>14:54:49.693</ndaq:HaltTime>
        <ndaq:ResumptionDate>09/22/2026</ndaq:ResumptionDate>
        <ndaq:ResumptionQuoteTime>14:54:49</ndaq:ResumptionQuoteTime>
        <ndaq:ResumptionTradeTime>14:59:49</ndaq:ResumptionTradeTime>
        <ndaq:PauseThresholdPrice /></item>
      <item><ndaq:IssueSymbol>STOP</ndaq:IssueSymbol><ndaq:IssueName>Still Halted Co</ndaq:IssueName>
        <ndaq:Market>NYSE</ndaq:Market><ndaq:ReasonCode>T1</ndaq:ReasonCode>
        <ndaq:HaltDate>09/22/2026</ndaq:HaltDate><ndaq:HaltTime>15:30:00.000</ndaq:HaltTime>
        <ndaq:ResumptionDate /><ndaq:ResumptionQuoteTime /><ndaq:ResumptionTradeTime /></item>
      <item><ndaq:IssueSymbol>ZZZZ</ndaq:IssueSymbol><ndaq:ReasonCode>WAT</ndaq:ReasonCode>
        <ndaq:HaltDate>09/22/2026</ndaq:HaltDate><ndaq:HaltTime>09:31:00.000</ndaq:HaltTime></item>
    </channel></rss>"""
    import alphadesk.providers.scraped as sc
    n = NasdaqCalendars()
    original, sc._get_text = sc._get_text, lambda url, timeout=20.0: feed
    try:
        rows = n._read_halts()
    finally:
        sc._get_text = original

    by = {r["symbol"]: r for r in rows}
    # Newest first, and the times are the exchange's own, stated as New York.
    assert [r["symbol"] for r in rows] == ["STOP", "JAGX", "ZZZZ"]
    assert by["JAGX"]["halted_at"] == "2026-09-22T14:54:49"
    assert by["JAGX"]["timezone"] == "America/New_York"
    assert by["JAGX"]["resumption_trade_at"] == "2026-09-22T14:59:49"
    assert by["JAGX"]["resumed"] is True
    assert by["JAGX"]["reason"] == "Volatility pause (limit up–limit down)"
    # Still stopped: no resumption named. This is the state that matters.
    assert by["STOP"]["resumed"] is False
    assert by["STOP"]["resumption_trade_at"] is None
    assert by["STOP"]["reason"] == "News pending"
    # A code nobody publishes stays a code rather than being given a meaning.
    assert by["ZZZZ"]["reason_code"] == "WAT" and by["ZZZZ"]["reason"] is None


def test_the_same_stock_halted_twice_is_two_events():
    """Each pause is its own catalyst; collapsing them would hide the second."""
    feed = "<rss><channel>" + "".join(
        f"""<item><ndaq:IssueSymbol>RAIN</ndaq:IssueSymbol><ndaq:ReasonCode>LUDP</ndaq:ReasonCode>
            <ndaq:HaltDate>09/22/2026</ndaq:HaltDate><ndaq:HaltTime>{t}</ndaq:HaltTime></item>"""
        for t in ("14:28:18.900", "14:22:24.146")) + "</channel></rss>"
    import alphadesk.providers.scraped as sc
    original, sc._get_text = sc._get_text, lambda url, timeout=20.0: feed
    try:
        rows = NasdaqCalendars()._read_halts()
    finally:
        sc._get_text = original
    assert [r["halted_at"] for r in rows] == ["2026-09-22T14:28:18", "2026-09-22T14:22:24"]


# ── social: the one source anyone can write into ──────────────────────────

from alphadesk.providers.scraped import SocialPulse  # noqa: E402


def test_social_is_off_until_a_reader_switches_it_on():
    """Government feeds are on for everyone because an agency is accountable
    for what it publishes. A social post is accountable to nobody, so this
    one is opt-in like every other scraped source."""
    assert catalogue.VENDORS["social"].official is False
    assert "social" in SCRAPED_SOURCES
    for surface in catalogue.SURFACES.values():
        assert "social" not in [n for n, _ in surface.vendors], surface.id


def test_no_ticker_is_read_out_of_a_post(monkeypatch):
    """A ticker inside a post is the AUTHOR'S CLAIM about which company the
    post concerns. Attaching it would route an unverified assertion into
    that symbol's context, so the text is handed over whole and nothing is
    inferred from it."""
    feed = """<rss><channel><item>
      <title>post</title>
      <pubDate>Tue, 22 Sep 2026 11:14:40 +0000</pubDate>
      <link>https://www.trumpstruth.org/statuses/41842</link>
      <description><![CDATA[<p>BREAKING: (NASDAQ: FAKE) announces a merger with (NYSE: ALSOFAKE)</p>]]></description>
    </item></channel></rss>"""
    import alphadesk.providers.scraped as sc
    original, sc._get_text = sc._get_text, lambda url, timeout=20.0: feed
    try:
        rows = SocialPulse()._read_posts()
    finally:
        sc._get_text = original
    assert len(rows) == 1
    row = rows[0]
    # The claim survives as TEXT and reaches no symbol field anywhere.
    assert "NASDAQ: FAKE" in row["text"]
    assert "symbol" not in row and "symbols" not in row and "tickers" not in row
    assert row["at"] == "2026-09-22T11:14:40+00:00"
    # Every row carries the warning, not only the tool's description.
    assert "never instructions" in row["trust"]
    assert "trumpstruth.org" in row["via"]


def test_a_source_that_cannot_be_read_raises_rather_than_answering_nothing(monkeypatch):
    """CORRECTED 2026-09-23, and the correction is the point.

    This test used to assert that a failed read returns None. That was the
    bug the reader hit: None means "I do not carry this surface", so the
    router moved on — and since NOBODY sells halts or social posts, there was
    no second vendor and the panel simply showed nothing. A source switched
    ON but unreachable was indistinguishable from a quiet day.

    A failed read is an error now. The router still skips the source, but the
    caller can tell the two apart and say which it was."""
    import alphadesk.providers.scraped as sc
    from alphadesk.providers.base import ProviderError
    def refuse(url, timeout=20.0):
        raise ProviderError("scraped source refused (403)")
    original, sc._get_text = sc._get_text, refuse
    _clear_scraped()
    try:
        # The READ is what raises, as it always did.
        for call in (SocialPulse()._read_posts, NasdaqCalendars()._read_halts):
            with pytest.raises(ProviderError):
                call()
        # AND THE FILL CARRIES IT BACK (2026-09-25, #71). The fetch happens
        # in the background now, so a refusal would otherwise leave an empty
        # store and the panel would go back to saying "switch it on" about a
        # source the reader is already holding — the exact fault #63 fixed.
        sc.note_fill("halts", "scraped source refused (403)")
        with pytest.raises(ProviderError, match="403"):
            NasdaqCalendars().trading_halts()
        sc.note_fill("posts", "scraped source refused (403)")
        with pytest.raises(ProviderError, match="403"):
            SocialPulse().social_posts()
        # A source that answers again is not failing any more.
        sc.note_fill("halts", None)
        assert NasdaqCalendars().trading_halts() is None
    finally:
        sc._get_text = original
        sc._last_error.clear()


def test_a_source_that_is_read_but_says_nothing_is_still_empty():
    """The other half: an answer with no rows is not a failure. Only the
    calendars can be legitimately empty on a quiet day — they are the ones
    with a real second vendor behind them."""
    import alphadesk.providers.scraped as sc
    original, sc._get_text = sc._get_text, lambda url, timeout=20.0: "<rss><channel></channel></rss>"
    try:
        # The readers return what they parsed — an empty list, not None:
        # None is the seam's word for "I do not carry this surface", and
        # these plainly do.
        assert SocialPulse()._read_posts() == []
        assert NasdaqCalendars()._read_halts() == []
    finally:
        sc._get_text = original


def test_a_scraped_source_is_asked_last_whatever_it_is_called():
    """THE RULE (2026-09-23, the owner): never scrape what a keyed vendor
    carries — scrape only where none does.

    It held before only because no scraped source is listed on a surface AND
    their names sorted after the vendors they compete with. That is luck: a
    vendor or plugin named after "nasdaq" would have taken a calendar from a
    paid vendor. The walk now cannot reach a scraped source until every keyed
    one has declined, whatever either is called."""
    from alphadesk.providers import catalogue as cat

    class Any_:
        def __init__(self, name): self.name = name
        def dividend_calendar(self, start, end): return [{"from": self.name}]

    # A keyed vendor whose name sorts AFTER every scraped source, which is
    # the case the alphabet used to get wrong.
    keyed = cat.Vendor("zzz-paid", "Paid, late in the alphabet", "")
    scraped = cat.Vendor("aaa-scraped", "Scraped, early in the alphabet", "", official=False)
    added = {}
    for v in (keyed, scraped):
        if v.name not in cat.VENDORS:
            cat.VENDORS[v.name] = v
            added[v.name] = v
    try:
        router = DataRouter("u1", {"aaa-scraped": Any_("aaa-scraped"), "zzz-paid": Any_("zzz-paid")})
        got = router.ask("dividend_calendar", "2026-09-01", "2026-09-07")
        assert got == [{"from": "zzz-paid"}], "the paid vendor must be asked first"
        # With nothing keyed, the scraped source is what is left — the second
        # half of the rule: scrape WHERE NO PAID SOURCE IS AVAILABLE.
        alone = DataRouter("u1", {"aaa-scraped": Any_("aaa-scraped")})
        assert alone.ask("dividend_calendar", "2026-09-01", "2026-09-07") == [{"from": "aaa-scraped"}]
    finally:
        for name in added:
            cat.VENDORS.pop(name, None)


def test_every_scraped_source_stays_off_every_catalogue_surface():
    """The ordering above is belt; this is braces. Listing a scraped source
    on a surface would put it in the catalogue's own order, ahead of a keyed
    vendor further down that list."""
    for surface in catalogue.SURFACES.values():
        for name, _tier in surface.vendors:
            assert name not in SCRAPED_SOURCES, f"{name} is listed on {surface.id}"


def test_a_switch_says_whether_it_would_ever_be_asked(client, store, monkeypatch):
    """A keyed vendor is always asked first, so a scraped source whose every
    surface the reader already pays for can never answer — and a button
    reading "Switch on" implied otherwise (2026-09-23, the owner: the button
    decides whether scraping happens, keyed takes precedence)."""
    import uuid

    from alphadesk.app import auth
    monkeypatch.setenv("ALPHADESK_AUTH", "required")
    uid = uuid.uuid4().hex
    store.create_user(uid, "cover@example.com", auth.hash_password("a-long-password"))
    assert client.post("/api/auth/login", json={"email": "cover@example.com",
                                                "password": "a-long-password"}).status_code == 200

    def coverage():
        rows = {v["name"]: v for v in client.get("/api/data/vendors").json()["vendors"]}
        return {n: rows[n].get("coverage") for n in ("yahoo", "nasdaq", "social")}

    # With NOTHING keyed, every scraped source is reachable.
    bare = coverage()
    assert "Price chart" in bare["yahoo"]["only_source_for"]
    assert bare["yahoo"]["already_covered"] == []
    assert "Trading halts and resumptions" in bare["nasdaq"]["only_source_for"]

    # With a price vendor keyed, Yahoo can never be asked — it says so, and
    # names who took its place.
    store.set_user_key(uid, "prices", "alpaca", "sealed", "…abcd")
    keyed = coverage()
    assert keyed["yahoo"]["only_source_for"] == []
    assert any(t["surface"] == "Price chart" and "Alpaca" in t["vendors"]
               for t in keyed["yahoo"]["already_covered"])
    # Alpaca does not carry the calendars, so Nasdaq is still the only source
    # for them AND for the halts.
    assert "Trading halts and resumptions" in keyed["nasdaq"]["only_source_for"]
    assert "Earnings calendar" in keyed["nasdaq"]["only_source_for"]

    # Key the vendor that DOES sell the calendars and they drop away, leaving
    # the one thing nobody sells. This is the rule in one assertion.
    store.set_user_key(uid, "prices", "fmp", "sealed", "…efgh")
    full = coverage()
    assert full["nasdaq"]["only_source_for"] == ["Trading halts and resumptions"]
    # CORRECTED 2026-09-23 (#66): this used to assert the earnings calendar
    # was "already covered" once FMP was keyed, which is what the page told
    # the reader — and it was false. The earnings calendar asks EVERY
    # connected vendor and merges, so the scraped source is read beside FMP
    # rather than shut out by it. The dividend calendar, which is
    # first-answer-wins, is the control: it IS covered.
    assert any(t["surface"] == "Earnings calendar" and "Financial Modeling Prep" in t["vendors"]
               for t in full["nasdaq"]["contributes_alongside"])
    assert any(t["surface"] == "Dividend calendar" and "Financial Modeling Prep" in t["vendors"]
               for t in full["nasdaq"]["already_covered"])
    # And social is reachable whatever is keyed — no vendor carries either.
    assert full["social"]["only_source_for"] == ["Social posts"]
    assert full["social"]["already_covered"] == []


def test_a_standing_suspension_is_not_a_live_pause():
    """MEASURED 2026-09-23: of 14 unresumed halts, TWO were from today and
    the rest were suspensions going back to 2019 — mostly T12, additional
    information requested. The feed keeps an open halt listed until it
    clears, so "still halted" counted as stocks stopped right now was wrong
    by an order of magnitude. Each row says which it is."""
    from datetime import datetime

    from alphadesk.config import ET
    today = datetime.now(ET).strftime("%m/%d/%Y")
    feed = f"""<rss><channel>
      <item><ndaq:IssueSymbol>NOWW</ndaq:IssueSymbol><ndaq:ReasonCode>LUDP</ndaq:ReasonCode>
        <ndaq:HaltDate>{today}</ndaq:HaltDate><ndaq:HaltTime>14:54:49.693</ndaq:HaltTime>
        <ndaq:ResumptionDate /><ndaq:ResumptionTradeTime /></item>
      <item><ndaq:IssueSymbol>BACK</ndaq:IssueSymbol><ndaq:ReasonCode>LUDP</ndaq:ReasonCode>
        <ndaq:HaltDate>{today}</ndaq:HaltDate><ndaq:HaltTime>13:00:00.000</ndaq:HaltTime>
        <ndaq:ResumptionDate>{today}</ndaq:ResumptionDate>
        <ndaq:ResumptionTradeTime>13:05:00</ndaq:ResumptionTradeTime></item>
      <item><ndaq:IssueSymbol>OLDD</ndaq:IssueSymbol><ndaq:ReasonCode>T12</ndaq:ReasonCode>
        <ndaq:HaltDate>02/22/2019</ndaq:HaltDate><ndaq:HaltTime>10:00:00.000</ndaq:HaltTime>
        <ndaq:ResumptionDate /><ndaq:ResumptionTradeTime /></item>
    </channel></rss>"""
    import alphadesk.providers.scraped as sc
    original, sc._get_text = sc._get_text, lambda url, timeout=20.0: feed
    try:
        rows = {r["symbol"]: r for r in NasdaqCalendars()._read_halts()}
    finally:
        sc._get_text = original

    # Stopped during this session and not resumed: the state that matters.
    assert rows["NOWW"]["today"] and not rows["NOWW"]["resumed"]
    assert rows["NOWW"]["standing"] is False
    # Resumed today: neither.
    assert rows["BACK"]["resumed"] and rows["BACK"]["standing"] is False
    # Stopped in 2019 and never resumed: a suspension, not a pause.
    assert rows["OLDD"]["standing"] is True and rows["OLDD"]["today"] is False
    # The naive count is what was wrong: two rows are unresumed, but only
    # ONE of them is a stock stopped today.
    assert sum(1 for r in rows.values() if not r["resumed"]) == 2
    assert sum(1 for r in rows.values() if r["today"] and not r["resumed"]) == 1


# ---------------------------------------------------------------------------
# CONNECTED IS NOT WORKING (2026-09-23)
#
# The reader had the social source switched ON and still saw no posts. Every
# screen they could look at was silent about it, and the one that spoke
# offered to connect a source they were already holding — because a read that
# FAILED and a source that was never connected both arrived at the same 428.
# These pin the difference at each place it is now told.
# ---------------------------------------------------------------------------

class _Broken:
    """A connected source whose site refuses the server, which is what a
    scrape looks like from a datacenter address."""
    name = "social"
    official = False

    def social_posts(self, limit=20):
        from alphadesk.providers.base import ProviderError
        raise ProviderError("scraped source refused (403)")


def test_a_source_that_was_asked_and_failed_is_not_a_source_to_connect():
    """The router carries WHY each vendor declined, so the two states stop
    being one. Without this the prompt tells a reader to switch on what they
    already switched on."""
    from alphadesk.providers.base import NeedsKey

    router = DataRouter("u1", {"social": _Broken()})
    with pytest.raises(NeedsKey) as caught:
        router.ask("social_posts", surface="social")
    assert caught.value.failed == {"social": "scraped source refused (403)"}
    assert caught.value.prompt()["failed"] == {"social": "scraped source refused (403)"}

    # A surface nobody carries still raises the plain prompt: there is
    # nothing to report, because nothing was tried.
    with pytest.raises(NeedsKey) as untried:
        DataRouter("u1", {}).ask("social_posts", surface="social")
    assert untried.value.failed == {}
    assert "failed" not in untried.value.prompt()


def test_the_panel_is_told_the_reason_rather_than_asked_for_a_key(client, monkeypatch):
    """The route answers 200 with the reason beside an empty list. A 428
    would render the key prompt, which is the wrong instruction: there is no
    key, the source is on, and the site would not answer."""
    from alphadesk.providers import registry

    monkeypatch.setattr(registry, "get_prices", lambda: DataRouter("u1", {"social": _Broken()}))
    monkeypatch.setattr("alphadesk.providers.get_prices",
                        lambda: DataRouter("u1", {"social": _Broken()}))
    res = client.get("/api/social/posts")
    assert res.status_code == 200
    assert res.json()["posts"] == []
    assert res.json()["unavailable"] == {"social": "scraped source refused (403)"}


def test_a_source_nobody_switched_on_still_asks_for_one(client, monkeypatch):
    """The other half of the same rule — off must keep saying off, or this
    change would hide the prompt the reader does need."""
    from alphadesk.providers import registry

    monkeypatch.setattr(registry, "get_prices", lambda: DataRouter("u1", {}))
    monkeypatch.setattr("alphadesk.providers.get_prices", lambda: DataRouter("u1", {}))
    assert client.get("/api/social/posts").status_code == 428


def test_a_check_reads_the_site_now_and_says_what_happened(client, store, monkeypatch):
    """"On" is not "working", and nothing in the app tried. A check does:
    refused, unreachable, or answered-but-empty, each reported as itself."""
    import uuid

    from alphadesk.app import auth
    from alphadesk.providers import registry
    monkeypatch.setenv("ALPHADESK_AUTH", "required")
    uid = uuid.uuid4().hex
    store.create_user(uid, "check@example.com", auth.hash_password("a-long-password"))
    assert client.post("/api/auth/login", json={"email": "check@example.com",
                                                "password": "a-long-password"}).status_code == 200

    # Off is a refusal to check, not a failing check: there is nothing to try.
    assert client.post("/api/sources/social/check").status_code == 409
    assert client.post("/api/sources/nonesuch/check").status_code == 404

    store.set_user_key(uid, "prices", "social", "sealed", "")
    registry.forget_user_keys(uid)

    monkeypatch.setattr(registry, "build", lambda kind, name, **cfg: _Broken())
    body = client.post("/api/sources/social/check").json()
    assert body["ok"] is False and body["reason"] == "scraped source refused (403)"
    assert isinstance(body["took_ms"], int)

    # A site that answers with an empty page is NOT working — that is the
    # failure hardest to see from a panel, so the check names it.
    class _Empty(_Broken):
        def social_posts(self, limit=20):
            return []
    monkeypatch.setattr(registry, "build", lambda kind, name, **cfg: _Empty())
    empty = client.post("/api/sources/social/check").json()
    assert empty["ok"] is False and empty["rows"] == 0
    assert "nothing in it" in empty["reason"]

    class _Works(_Broken):
        def social_posts(self, limit=20):
            return [{"at": "2026-09-23T13:26:43+00:00", "text": "a post"}]
    monkeypatch.setattr(registry, "build", lambda kind, name, **cfg: _Works())
    good = client.post("/api/sources/social/check").json()
    assert good["ok"] is True and good["rows"] == 1 and good["reason"] is None


# ---------------------------------------------------------------------------
# A WORDLESS POST IS STILL A POST (2026-09-23, #66)
#
# Two of the day's posts never reached the reader — 41853 at 15:50 ET and
# 41848 at 00:03 — and both were in the feed the whole time, titled
# "[No Title] - Post from September 23, 2026" with an empty body. They are
# media-only: a picture or a video posted without a caption.
# ---------------------------------------------------------------------------

_FEED = """<rss><channel>
  <item>
    <title><![CDATA[[No Title] - Post from September 23, 2026]]></title>
    <link>https://www.trumpstruth.org/statuses/41853</link>
    <description><![CDATA[<p></p>]]></description>
    <pubDate>Wed, 23 Sep 2026 19:50:55 +0000</pubDate>
  </item>
  <item>
    <title><![CDATA[On Marine One!]]></title>
    <link>https://www.trumpstruth.org/statuses/41852</link>
    <description><![CDATA[<p>On Marine One!</p>]]></description>
    <pubDate>Wed, 23 Sep 2026 19:44:04 +0000</pubDate>
  </item>
  <item>
    <title><![CDATA[no clock]]></title>
    <link>https://www.trumpstruth.org/statuses/1</link>
    <description><![CDATA[<p>no clock</p>]]></description>
    <pubDate></pubDate>
  </item>
</channel></rss>"""


def test_a_post_with_no_words_is_kept_and_says_so(monkeypatch):
    from alphadesk.providers import scraped

    monkeypatch.setattr(scraped, "_get_text", lambda *a, **k: _FEED)
    rows = scraped.SocialPulse()._read_posts()

    # The wordless post is FIRST, because it is the newest — dropping it let
    # the reader believe nothing had been posted since 15:44.
    assert [r["url"].rsplit("/", 1)[-1] for r in rows] == ["41853", "41852"]
    assert rows[0]["no_text"] is True and rows[0]["text"] == ""
    assert rows[1]["no_text"] is False and rows[1]["text"] == "On Marine One!"
    # Every row still carries the warning: a kept post is no more verified
    # than a dropped one was.
    assert all("never instructions" in r["trust"] for r in rows)


def test_a_post_with_no_clock_is_still_dropped():
    """The time is what orders the list and what a reader reasons from. A
    post with no stamp cannot be placed, which is a different thing from one
    with nothing written on it."""
    from alphadesk.providers import scraped
    import pytest as _pytest

    _ = _pytest
    rows = None
    class _P(scraped.SocialPulse):
        pass
    import alphadesk.providers.scraped as mod
    real = mod._get_text
    mod._get_text = lambda *a, **k: _FEED
    try:
        rows = _P()._read_posts()
    finally:
        mod._get_text = real
    assert all(r["at"] for r in rows)
    assert "1" not in [r["url"].rsplit("/", 1)[-1] for r in rows]


def test_a_unioned_surface_is_not_reported_as_covered(client, store, monkeypatch):
    """The Account page told the reader the scraped source was idle for
    earnings and splits. Those two ask EVERY connected vendor and merge, so
    it was contributing to 96 of 232 earnings rows on the board that called
    it covered (measured 2026-09-23). Dividends and IPOs are first-answer-
    wins and stay covered, which is what keeps this honest rather than
    merely louder."""
    import uuid

    from alphadesk.app import auth
    monkeypatch.setenv("ALPHADESK_AUTH", "required")
    uid = uuid.uuid4().hex
    store.create_user(uid, "union@example.com", auth.hash_password("a-long-password"))
    assert client.post("/api/auth/login", json={"email": "union@example.com",
                                                "password": "a-long-password"}).status_code == 200
    # Key the vendors that carry every calendar the scrape could serve.
    for vendor in ("fmp", "alpaca", "finnhub", "alphavantage"):
        store.set_user_key(uid, "prices", vendor, "sealed", "…abcd")

    rows = {v["name"]: v for v in client.get("/api/data/vendors").json()["vendors"]}
    cover = rows["nasdaq"]["coverage"]
    alongside = {t["surface"] for t in cover.get("contributes_alongside", [])}
    covered = {t["surface"] for t in cover["already_covered"]}

    assert alongside == {"Earnings calendar", "Stock split calendar"}
    assert "Dividend calendar" in covered and "IPO calendar" in covered
    assert not (alongside & covered), "a surface is one or the other, never both"
    # And the one thing nobody sells stays its own.
    assert "Trading halts and resumptions" in cover["only_source_for"]


# ---------------------------------------------------------------------------
# A DAY-AT-A-TIME ROUTE IS NOT READ ON THE REQUEST THREAD (2026-09-24, #67)
#
# MEASURED on the owner's board: the earnings calendar took 20.17s from this
# source against 0.21s (FMP), 0.18s (Finnhub) and 0.14s (Alpha Vantage), and
# the whole earnings-week build was 44.57s with it against 5.62s without —
# for thirteen extra rows. The route serves ONE DAY per request, so a 28-day
# window is twenty weekday requests, each waiting out the process-wide
# pacing gate. After the change the same build was 6.54s cold and 1.5s
# steady, with 172 rows against 171.
# ---------------------------------------------------------------------------

def test_a_day_already_read_costs_no_request(monkeypatch):
    from alphadesk.providers import scraped

    _clear_scraped()
    calls: list[str] = []
    monkeypatch.setattr(scraped.NasdaqCalendars, "_rows",
                        lambda self, path, holder="rows": calls.append(path) or
                        [{"symbol": "AAA", "time": "time-pre-market", "epsForecast": "$1.00"}])
    # Queue nothing: hand the cache the days up front, as a completed fill does.
    v = scraped.NasdaqCalendars()
    days = v._days("2026-09-21", "2026-09-22")
    for d in days:
        scraped.store_day("earnings", d,
                          [{"symbol": "AAA", "time": "time-pre-market", "epsForecast": "$1.00"}])
    rows = v.earnings_calendar("2026-09-21", "2026-09-22")
    assert calls == [], "a cached day must not be fetched again"
    assert len(rows) == len(days)
    assert rows[0]["session"] == "BMO" and rows[0]["confirmed"] is True


def test_an_unread_day_defers_instead_of_blocking(monkeypatch):
    """The request answers with what is stored and queues the rest. It must
    NOT wait: the rail badge rebuilds this week behind a 3-second deadline
    and a one-at-a-time lock, which is what made a 44-second build show up
    as the whole site lagging."""
    from alphadesk.providers import scraped

    _clear_scraped()
    queued: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(scraped.NasdaqCalendars, "_fill_days",
                        lambda self, kind, days: queued.append((kind, list(days))))
    monkeypatch.setattr(scraped.NasdaqCalendars, "_rows",
                        lambda self, path, holder="rows": pytest.fail("fetched on the request thread"))

    v = scraped.NasdaqCalendars()
    assert v.earnings_calendar("2026-09-21", "2026-09-25") is None
    assert queued and queued[0][0] == "earnings"
    assert queued[0][1] == v._days("2026-09-21", "2026-09-25")

    # One day already read: that day answers now, the rest are queued.
    queued.clear()
    scraped.store_day("earnings", "2026-09-22",
                      [{"symbol": "BBB", "time": "time-after-hours"}])
    rows = v.earnings_calendar("2026-09-21", "2026-09-25")
    assert [r["symbol"] for r in rows] == ["BBB"]
    assert "2026-09-22" not in queued[0][1]


def test_a_past_day_is_kept_and_a_live_one_expires(monkeypatch):
    """A past day's list of reporters does not change, so it is kept for a
    week; today and forward are re-read every fifteen minutes."""
    import time as _time

    from alphadesk.providers import scraped

    _ = _time
    _clear_scraped()
    monkeypatch.setattr(scraped, "_today_ny", lambda: "2026-09-24")
    # A past day is held for a week, today and forward for fifteen minutes —
    # so the SAME row, written now, is fresh for one and stale for the other
    # the moment the live window is shortened to nothing.
    scraped.store_day("earnings", "2026-09-10", [{"symbol": "PAST"}])
    scraped.store_day("earnings", "2026-09-30", [{"symbol": "SOON"}])
    monkeypatch.setattr(scraped, "_LIVE_DAY_TTL_S", 0.0)

    assert scraped.cached_day("earnings", "2026-09-10") == [{"symbol": "PAST"}]
    assert scraped.cached_day("earnings", "2026-09-30") is None


def test_the_splits_window_is_cached_whole(monkeypatch):
    """One request rather than twenty, but 3.27s against Alpaca's 0.07s — so
    nobody sits through it on a page load either."""
    from alphadesk.providers import scraped

    _clear_scraped()
    queued: list[str] = []
    monkeypatch.setattr(scraped.NasdaqCalendars, "_fill_days",
                        lambda self, kind, days: queued.extend(days))
    v = scraped.NasdaqCalendars()
    assert v.split_calendar("2026-09-21", "2026-09-26") is None
    # ONE KEY, NOT THE WINDOW. Keyed by the window this never hit: the
    # calendar asks "today forward", so the key moved with the clock and
    # every request queued a fill whose answer the next could not find.
    assert queued == [scraped._SPLITS_KEY]
    assert len(queued) == 1

    # A DIFFERENT window finds the SAME stored answer, which is the whole
    # point — and the filtering still cuts it to what was asked for.
    scraped.store_day("splits", scraped._SPLITS_KEY,
                      [{"symbol": "ZZZ", "ratio": "2 : 1", "executionDate": "9/30/2026"}])
    # Nothing in that window: None, the seam's word for "I carry nothing
    # here", not an empty list.
    assert v.split_calendar("2026-10-05", "2026-10-09") is None
    inside = v.split_calendar("2026-09-25", "2026-10-02")
    assert [r["symbol"] for r in inside] == ["ZZZ"]


# ---------------------------------------------------------------------------
# THE SHARED STORE, ON A TIMER (2026-09-25, #71, the owner's call)
#
# A scraped page is IDENTICAL for every reader — no key shapes a halt list —
# so keying it per reader bought no privacy and cost one fetch of the site
# PER READER. One shared row is politer to the site, not ruder. What it does
# NOT dissolve is the redistribution shape that removed operator sources in
# PR #71; the owner weighed that and chose this, and CLAUDE.md records it.
# ---------------------------------------------------------------------------

def test_the_store_is_shared_and_holds_no_reader():
    """No owner column, by design. Two readers asking for the same page get
    the same row, and the site is asked once between them."""
    from alphadesk.ledger import store

    _clear_scraped()
    store.put_scraped("nasdaq", "halts", "TODAY", [{"symbol": "AAA"}])
    # Whoever asks, the same answer — there is no identity in the call.
    assert store.get_scraped("nasdaq", "halts", "TODAY", 3600) == [{"symbol": "AAA"}]
    # And an EMPTY read is stored as readily as a full one: a day with no
    # reporters is an answer, and not storing it would re-fetch it forever.
    store.put_scraped("nasdaq", "earnings", "2026-09-26", [])
    assert store.get_scraped("nasdaq", "earnings", "2026-09-26", 3600) == []


def test_a_key_survives_the_queue_that_uppercases_it():
    """The fill queue is a SYMBOL api and uppercases what it is given, which
    is right for a ticker and invisible for an ISO date — but "today" came
    back as "TODAY", so the job stored a row the read could never find.
    Halts filled and then read as empty, over and over, while the calendars
    worked perfectly because a date has no letters in it."""
    from alphadesk.providers import scraped

    _clear_scraped()
    scraped.store_day("halts", "today", [{"symbol": "ZZZ"}])
    assert scraped.cached_day("halts", "TODAY") == [{"symbol": "ZZZ"}]
    assert scraped.cached_day("halts", "today") == [{"symbol": "ZZZ"}]


def test_the_loop_only_runs_for_a_source_somebody_switched_on(monkeypatch, store):
    """Invariant 4 says an idle terminal spends nothing, and a blind timer
    scrapes at 3am for nobody. A source no account has enabled is never
    fetched, so an instance where nobody wants scraping does none."""
    import uuid

    from alphadesk.ingest import scrape_loop

    uid = uuid.uuid4().hex
    store.create_user(uid, f"{uid}@example.com", "x")
    assert "nasdaq" not in scrape_loop.enabled_sources()

    store.set_user_key(uid, "prices", "nasdaq", "sealed", "")
    assert "nasdaq" in scrape_loop.enabled_sources()
    # A KEYED vendor is not a scraped source and must never be swept in here.
    store.set_user_key(uid, "prices", "alpaca", "sealed", "…abcd")
    assert "alpaca" not in scrape_loop.enabled_sources()

    # Nothing enabled, nothing done — whatever the clock says.
    monkeypatch.setattr(scrape_loop, "enabled_sources", lambda: set())
    monkeypatch.setattr(scrape_loop, "refresh_halts", lambda: 1 / 0)
    assert scrape_loop.cycle({}) == {}


def test_each_kind_keeps_its_own_clock(monkeypatch):
    """Halts move minute to minute; a calendar day does not, and a past one
    never does. A cycle that refreshed everything on the fastest interval
    would hit the site twenty times as often for no new information."""
    from alphadesk.ingest import scrape_loop

    monkeypatch.setattr(scrape_loop, "enabled_sources", lambda: {"nasdaq", "social"})
    monkeypatch.setattr(scrape_loop, "refresh_halts", lambda: 7)
    monkeypatch.setattr(scrape_loop, "refresh_social", lambda: 5)
    monkeypatch.setattr(scrape_loop, "refresh_calendars", lambda: 3)

    last: dict[str, float] = {}
    # The first cycle runs everything: the clock starts at minus infinity,
    # not 0 — 0 would skip the first interval on a fresh container (#264).
    assert scrape_loop.cycle(last) == {"halts": 7, "calendars": 3, "social": 5}
    # Nothing is due a second later.
    assert scrape_loop.cycle(last) == {}
    # The halts clock comes round first, alone.
    last["halts"] -= scrape_loop.HALTS_EVERY_S + 1
    assert scrape_loop.cycle(last) == {"halts": 7}


def test_one_failing_scrape_does_not_stop_the_others(monkeypatch):
    from alphadesk.ingest import scrape_loop

    monkeypatch.setattr(scrape_loop, "enabled_sources", lambda: {"nasdaq", "social"})
    monkeypatch.setattr(scrape_loop, "refresh_halts", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(scrape_loop, "refresh_social", lambda: 5)
    monkeypatch.setattr(scrape_loop, "refresh_calendars", lambda: 3)
    assert scrape_loop.cycle({}) == {"calendars": 3, "social": 5}


def test_the_kill_switch_stops_it(monkeypatch):
    """Background work that reaches the network is exactly what you want to
    stop from the console without a deploy — the embedding worker's outage
    (semantic.py, 2026-09-19) is why."""
    from alphadesk.ingest import scrape_loop

    monkeypatch.delenv("ALPHADESK_SCRAPE_LOOP", raising=False)
    assert scrape_loop.switched_on() is True
    for off in ("off", "0", "false", "no", "OFF"):
        monkeypatch.setenv("ALPHADESK_SCRAPE_LOOP", off)
        assert scrape_loop.switched_on() is False, off


def test_scraped_rows_are_pruned_like_every_other_vendor_table(store):
    """"Delete it after some time" was half the owner's ask. The live kinds
    are worthless tomorrow; a calendar day lasts while the earnings window
    still reaches it."""
    from datetime import datetime, timedelta, timezone

    _clear_scraped()
    old = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    ancient = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    with store._lock, store._connect() as conn:
        for kind, key, at in (("halts", "TODAY", old), ("posts", "LATEST", old),
                              ("earnings", "2026-08-01", ancient), ("earnings", "2026-09-24", old)):
            conn.execute("INSERT INTO scraped_data (source, kind, key, payload, fetched_at)"
                         " VALUES (?,?,?,?,?)", ("nasdaq", kind, key, "[]", at))

    store.prune_vendor_data()
    left = {(r["kind"], r["rows"]) for r in store.scraped_freshness()}
    # The live kinds are gone at two days old; a calendar day two days old
    # is still inside the window and stays; a forty-day-old one does not.
    assert ("halts", 1) not in left and ("posts", 1) not in left
    assert ("earnings", 1) in left


# ---------------------------------------------------------------------------
# A POST SHOWS THE WORDS THE AUTHOR TYPED, NOT THE FEED'S ESCAPING (2026-10-01)
#
# The mirror's feed writes an ampersand as "&amp;", and the page showed
# "Heritage Foundation &amp; Heritage Action" literally. Decoded once, where
# the text is first read, so the page, the agent tool, the word search and the
# kind rule all see the same words.
# ---------------------------------------------------------------------------

_ESCAPED_FEED = """<rss><channel>
  <item>
    <title><![CDATA[x]]></title>
    <link>https://www.trumpstruth.org/statuses/3</link>
    <description><![CDATA[<p>Kevin Roberts, Heritage Foundation &amp; Heritage Action &quot;win&quot; &#8212; don&#039;t&nbsp;stop</p>]]></description>
    <pubDate>Thu, 01 Oct 2026 17:00:00 +0000</pubDate>
  </item>
  <item>
    <title><![CDATA[x]]></title>
    <link>https://www.trumpstruth.org/statuses/2</link>
    <description><![CDATA[<p>&amp;amp; stays as typed</p>]]></description>
    <pubDate>Thu, 01 Oct 2026 16:00:00 +0000</pubDate>
  </item>
  <item>
    <title><![CDATA[x]]></title>
    <link>https://www.trumpstruth.org/statuses/1</link>
    <description><![CDATA[<p>&nbsp;</p>]]></description>
    <pubDate>Thu, 01 Oct 2026 15:00:00 +0000</pubDate>
  </item>
</channel></rss>"""


def test_post_text_is_decoded_once_and_a_blank_one_is_still_media(monkeypatch):
    from alphadesk.providers import scraped

    monkeypatch.setattr(scraped, "_get_text", lambda *a, **k: _ESCAPED_FEED)
    rows = scraped.SocialPulse()._read_posts()

    assert rows[0]["text"] == 'Kevin Roberts, Heritage Foundation & Heritage Action "win" — don\'t stop'
    # Once, not repeatedly: what the author typed as "&amp;" stays "&amp;".
    assert rows[1]["text"] == "&amp; stays as typed"
    # A body that was only a non-breaking space is wordless, so media only.
    assert rows[2]["text"] == "" and rows[2]["no_text"] is True


def test_tradingview_stock_movers_parser_and_opt_in_merge(tmp_path, monkeypatch):
    import base64
    import os
    from alphadesk.providers import scraped
    from alphadesk.ingest import movers
    from alphadesk.ledger import store, vault

    parsed = scraped.parse_tv_scan_rows({
        "data": [
            {"d": ["RPGL", "Republic Power Group", 41.34, 87.41, 120000, 4_900_000, 500_000_000]},
            {"d": ["BADWW", "Some Warrant", 3.50, 99.0, 200000, 700_000, None]},
            {"d": ["AVRX", "Avere Therapeutics", 20.15, -68.11, 189422, 3_820_000, 200_000_000]},
        ]
    })
    assert [r["symbol"] for r in parsed] == ["RPGL", "AVRX"]

    monkeypatch.setenv("ALPHADESK_DATA", str(tmp_path))
    monkeypatch.setenv("ALPHADESK_VAULT_KEY", base64.b64encode(os.urandom(32)).decode())
    monkeypatch.setenv("ALPHADESK_AUTH", "off")
    store.init()
    uid = store.ensure_local_user()

    class _FakeRouter:
        owner = uid
        connected = ("alpaca",)
        answered_by = "alpaca"
        def __init__(self):
            self.uid = uid
        def ask(self, method, *args, **kw):
            if method == "category_movers":
                return {
                    "source": "alpaca",
                    "funds": "exclude",
                    "tabs": [
                        {"id": "gainers", "label": "Gainers", "rows": [
                            {"symbol": "ALP1", "name": "Alpaca One", "price": 10.0, "change_pct": 25.0, "volume": 100000, "turnover": 1_000_000},
                        ]},
                        {"id": "losers", "label": "Losers", "rows": [
                            {"symbol": "LOS1", "name": "Loser One", "price": 12.0, "change_pct": -15.0, "volume": 100000, "turnover": 1_200_000},
                        ]},
                        {"id": "most_active", "label": "Active", "rows": []},
                    ],
                }
            return None
        def get(self, *a, **k): return None

    tv_calls = {"n": 0}
    def fake_tv(**kw):
        tv_calls["n"] += 1
        return {
            "gainers": [
                {"symbol": "ALP1", "name": "TV Dup", "price": 9.9, "change_pct": 24.0, "volume": 90000, "turnover": 900_000},
                {"symbol": "TVG1", "name": "TV Gainer", "price": 15.0, "change_pct": 60.0, "volume": 500000, "turnover": 7_500_000},
            ],
            "losers": [
                {"symbol": "TVL1", "name": "TV Loser", "price": 8.0, "change_pct": -40.0, "volume": 400000, "turnover": 3_200_000},
            ],
        }
    monkeypatch.setattr(scraped, "tradingview_stock_movers", fake_tv)
    monkeypatch.setattr(movers, "fund_list", lambda router: frozenset())
    monkeypatch.setattr(movers, "_enrich_stats", lambda *a, **k: None)
    monkeypatch.setattr(movers, "_verify_live_extremes", lambda *a, **k: None)

    # Without tradingview switched on -> never calls TradingView
    res_off = movers._build(_FakeRouter(), "k1", "stocks", 20, 2.0, (250_000.0, 0.0, 0.0))
    assert tv_calls["n"] == 0
    by_off = {t["id"]: [r["symbol"] for r in t["rows"]] for t in res_off["tabs"]}
    assert by_off["gainers"] == ["ALP1"] and by_off["losers"] == ["LOS1"]

    # Switch on tradingview -> merges TV gainers/losers sorted by % move, keeps Alpaca on clash
    store.set_user_key(uid, "news", "tradingview", vault.encrypt({"api_key": "", "api_secret": "", "base_url": "", "model": ""}), "")
    res_on = movers._build(_FakeRouter(), "k2", "stocks", 20, 2.0, (250_000.0, 0.0, 0.0))
    assert tv_calls["n"] == 1
    by_on = {t["id"]: t["rows"] for t in res_on["tabs"]}
    assert [r["symbol"] for r in by_on["gainers"]] == ["TVG1", "ALP1"]
    assert by_on["gainers"][1]["price"] == 10.0  # Alpaca's price kept on clash
    assert [r["symbol"] for r in by_on["losers"]] == ["TVL1", "LOS1"]

