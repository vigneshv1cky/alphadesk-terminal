"""Tests for the four switch-on scraped news pieces (2026-12-11):
TradingView headlines, Finviz quote-page headlines, company-name web search
as a last resort, linked-page reading on open (Trafilatura), the watch list
sweep, and the company-name matching update."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from alphadesk.ingest import news, news_watch, pagereader
from alphadesk.providers import base, registry, webnews

MASTER = base64.b64encode(b"\x13" * 32).decode()


@pytest.fixture(autouse=True)
def _clean_state():
    webnews._tv_copies.clear()
    webnews._tv_exchange.clear()
    news._symbol_asked.clear()
    news._page_tried.clear()
    news._feed_errors.clear()
    news_watch._lists.clear()
    news_watch._asked.clear()
    yield
    webnews._tv_copies.clear()
    webnews._tv_exchange.clear()
    news._symbol_asked.clear()
    news._page_tried.clear()
    news._feed_errors.clear()
    news_watch._lists.clear()
    news_watch._asked.clear()


# ── TradingView ───────────────────────────────────────────────────────────


def test_tradingview_cache_rest_respects_max_age_minus_age():
    assert webnews.cache_rest_s({"cache-control": "public, max-age=600", "age": "120"}) == 480.0
    assert webnews.cache_rest_s({"cache-control": "max-age=600", "age": "590"}) == 60.0      # floor
    assert webnews.cache_rest_s({}) == 600.0


def test_tradingview_tickers_keep_us_exchanges_and_convert_class_dots():
    related = [
        {"symbol": "NASDAQ:NVDA"},
        {"symbol": "NYSE:BRK.B"},
        {"symbol": "AMEX:SPY"},
        {"symbol": "CBOE:VXX"},
        {"symbol": "XETR:SAP"},            # foreign exchange dropped
        {"symbol": "SP:SPX"},              # index dropped
        {"symbol": "NASDAQ:NVDA"},         # deduped
    ]
    assert webnews.tv_tickers(related) == ["NVDA", "BRK-B", "SPY", "VXX"]


def test_tradingview_articles_link_vs_story_path_and_floor():
    items = [
        {
            "id": "tradingview:9104dad5d5a51:0",
            "title": "Johnson Outdoors FY 2026: Revenue $629.02M",
            "published": 1797012900,
            "source": "TradingView",
            "relatedSymbols": [{"symbol": "NASDAQ:JOUT"}],
            "storyPath": "/news/tradingview:9104dad5d5a51:0-jout/",
        },
        {
            "id": "marketbeat:f2854fc18094b:0",
            "title": "What Johnson Outdoors (JOUT) Said on Its Q4 Call",
            "published": 1797012740,
            "source": "MarketBeat",
            "link": "https://www.marketbeat.com/instant-alerts/jout/",
            "relatedSymbols": [{"symbol": "NASDAQ:JOUT"}],
        },
        {
            "id": "old:1",
            "title": "Too old",
            "published": 1796000000,
            "source": "Reuters",
            "relatedSymbols": [{"symbol": "NASDAQ:JOUT"}],
        },
        {
            "id": "notag:1",
            "title": "Macro story with no US ticker",
            "published": 1797012800,
            "source": "Reuters",
            "relatedSymbols": [{"symbol": "FX:EURUSD"}],
        },
    ]
    got = webnews.tv_articles(items, floor=1797010000, limit=10)
    assert len(got) == 2
    assert got[0].id == "tradingview-tradingview:9104dad5d5a51:0"
    assert got[0].url == "https://www.tradingview.com/news/tradingview:9104dad5d5a51:0-jout/"
    assert got[1].url == "https://www.marketbeat.com/instant-alerts/jout/"
    assert got[1].source == "MarketBeat"

    # Asked for one symbol, items without that ticker in relatedSymbols still carry it.
    sym_got = webnews.tv_articles([items[3]], floor=1797010000, limit=10, symbol="JOUT")
    assert len(sym_got) == 1 and sym_got[0].symbols == ["JOUT"]


def test_tradingview_respects_cache_and_maps_arca_and_class_dots(monkeypatch):
    calls: list[str] = []
    now_epoch = int(datetime.now(timezone.utc).timestamp())

    def fake_get(url: str, accept: str, timeout: float = 15.0):
        calls.append(url)
        payload = {"items": [{"id": "tv:1", "title": "Headline", "published": now_epoch,
                              "source": "Reuters", "relatedSymbols": [{"symbol": "NYSE:BRK.B"}],
                              "storyPath": "/news/tv:1"}]}
        return json.dumps(payload), {"cache-control": "max-age=600", "age": "0"}

    monkeypatch.setattr(webnews, "_get", fake_get)
    monkeypatch.setattr("alphadesk.config.listing_venue", lambda s: {"SPY": "ARCA", "BRK-B": "NYSE"}.get(s))

    tv = webnews.TradingViewNews()
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    assert len(tv.fetch(since, limit=10)) == 1
    after_first = len(calls)
    assert after_first >= 1
    assert len(tv.fetch(since, limit=10)) == 1
    assert len(calls) == after_first, "second market-wide call before max-age expiry must reuse cached copy"

    calls.clear()
    tv.fetch(since, limit=10, symbols=["SPY"])
    assert len(calls) == 1 and "AMEX%3ASPY" in calls[0]

    calls.clear()
    tv.fetch(since, limit=10, symbols=["BRK-B"])
    assert len(calls) == 1 and "NYSE%3ABRK.B" in calls[0]


# ── Finviz ────────────────────────────────────────────────────────────────

FINVIZ_HTML = """
<table id="news-table" class="fullview-news-outer news-table" data-ticker="TSLA">
  <tr data-news-row>
    <td width="130" align="right">Today 01:59PM</td>
    <td><div class="news-link-container">
      <div class="news-link-left">
        <a class="tab-link-news" href="https://finance.yahoo.com/tsla-1.html">Tesla expands Megapack output</a>
      </div>
      <div class="news-link-right"><span>(Yahoo Finance)</span></div>
    </div></td>
  </tr>
  <tr data-news-row>
    <td width="130" align="right">12:38PM</td>
    <td><div class="news-link-container">
      <div class="news-link-left">
        <a class="tab-link-news" href="/news/432645/tesla-survey">Tesla survey clears hurdle</a>
      </div>
      <div class="news-link-right"><span>(InvestorsHub)</span></div>
    </div></td>
  </tr>
  <tr><td align="right">11:42AM</td><td>Loading…</td></tr>
  <tr data-news-row>
    <td width="130" align="right">Dec-10-26 11:17PM</td>
    <td><div class="news-link-container">
      <div class="news-link-left">
        <a class="tab-link-news" href="https://finance.yahoo.com/tsla-2.html">Tesla earlier headline</a>
      </div>
      <div class="news-link-right"><span>(Stocktwits)</span></div>
    </div></td>
  </tr>
  <tr data-news-row>
    <td width="130" align="right">08:05AM</td>
    <td><div class="news-link-container">
      <div class="news-link-left">
        <a class="tab-link-news" href="https://finance.yahoo.com/tsla-3.html">Tesla morning headline</a>
      </div>
      <div class="news-link-right"><span>(Barrons.com)</span></div>
    </div></td>
  </tr>
</table>
"""


def test_finviz_carries_day_forward_converts_ny_to_utc_and_skips_placeholders():
    rows = webnews.finviz_rows(FINVIZ_HTML, date(2026, 12, 11))
    assert len(rows) == 4
    # 01:59PM EST (UTC-5) -> 18:59 UTC
    assert rows[0] == ("2026-12-11T18:59:00+00:00", "Tesla expands Megapack output",
                       "https://finance.yahoo.com/tsla-1.html", "Yahoo Finance")
    # Time-only row carries Today (2026-12-11) and expands relative Finviz link
    assert rows[1] == ("2026-12-11T17:38:00+00:00", "Tesla survey clears hurdle",
                       "https://finviz.com/news/432645/tesla-survey", "InvestorsHub")
    # 11:17PM EST on Dec 10 -> 04:17 UTC on Dec 11
    assert rows[2][0] == "2026-12-11T04:17:00+00:00" and rows[2][3] == "Stocktwits"
    # Time-only row under Dec-10-26 stays on Dec 10 (08:05AM EST -> 13:05 UTC)
    assert rows[3][0] == "2026-12-10T13:05:00+00:00" and rows[3][3] == "Barrons.com"


def test_finviz_fetch_is_symbol_only_and_skips_crypto(monkeypatch):
    fv = webnews.FinvizNews()
    since = datetime(2026, 12, 10, 0, 0, tzinfo=timezone.utc)
    assert fv.MARKET_WIDE is False
    assert fv.fetch(since) == []

    monkeypatch.setattr(webnews, "_get", lambda url, accept, timeout=15.0: (FINVIZ_HTML, {}))
    monkeypatch.setattr(webnews, "datetime", type("_DT", (datetime,), {
        "now": classmethod(lambda cls, tz=None: datetime(2026, 12, 11, 15, 0, tzinfo=webnews.NEW_YORK)),
    }))
    assert fv.fetch(since, symbols=["BTC-USD"]) == []
    got = fv.fetch(since, symbols=["TSLA"])
    assert len(got) == 4 and all(a.symbols == ["TSLA"] for a in got)


# ── Company-name web search & naming rule ─────────────────────────────────


def test_search_phrase_prefers_renamed_broker_name_and_skips_funds_and_coins(monkeypatch):
    names = {
        "AGXI": ["Athena Technology Acquisition Corp. II", "Ace Green Holdings, Inc."],
        "YSXT": ["YSX Tech Co., Ltd"],
        "NVDA": ["NVIDIA CORP"],
        "BAC": ["BANK OF AMERICA CORP /DE/"],
        "SPY": ["SPDR S&P 500 ETF TRUST"],
        "BTC-USD": ["Bitcoin"],
    }
    monkeypatch.setattr("alphadesk.config.company_names", lambda s: names.get(s, []))
    assert webnews.search_phrase("AGXI") == '"Ace Green"'
    assert webnews.search_phrase("YSXT") == '"YSX Tech"'
    assert webnews.search_phrase("NVDA") == "NVIDIA stock"
    assert webnews.search_phrase("BAC") == '"BANK OF AMERICA"'
    assert webnews.search_phrase("SPY") is None
    assert webnews.search_phrase("BTC-USD") is None


def test_search_articles_strips_html_and_orders_newest_first():
    results = [
        {"date": 1797010620, "title": "YSX Tech stock soars", "source": "quiverquant",
         "excerpt": "<b>YSX Tech</b>&#x27;s shares moved.", "url": "https://www.quiverquant.com/news/1"},
        {"date": 1797014580, "title": "<b>YSX Tech</b> update", "source": "Insider",
         "excerpt": "Live quote.", "url": "https://www.businessinsider.com/1"},
    ]
    got = webnews.search_articles(results, floor=1797000000, limit=10, symbol="YSXT")
    assert [a.source for a in got] == ["Insider", "quiverquant"]
    assert got[0].title == "YSX Tech update"
    assert got[1].summary == "YSX Tech's shares moved."


def test_naming_rule_keeps_renamed_company_and_two_word_names_but_drops_roundups(monkeypatch):
    names = {
        "AGXI": ["Athena Technology Acquisition Corp. II", "Ace Green Holdings, Inc."],
        "YSXT": ["YSX Tech Co., Ltd"],
        "AAL": ["American Airlines Group Inc."],
    }
    monkeypatch.setattr("alphadesk.config.company_names", lambda s: names.get(s, []))
    assert news._names_the_company("AGXI", "Ace Green Holdings Stock Is Trending After Wild Week") is True
    assert news._names_the_company("AGXI", "12 Industrials Stocks Moving In Friday's Session") is False
    assert news._names_the_company("YSXT", "YSX Tech stock soars 207% on no news") is True
    assert news._names_the_company("YSXT", "10 Consumer Discretionary Stocks Moving Today") is False
    assert news._names_the_company("AAL", "American Airlines raises outlook") is True
    assert news._names_the_company("AAL", "American consumers cut spending") is False


def test_websearch_runs_only_as_last_resort_when_other_feeds_leave_symbol_quiet(store, monkeypatch):
    uid = uuid.uuid4().hex
    store.set_user_key(uid, "news", "finviz", "sealed", "")
    store.set_user_key(uid, "news", "websearch", "sealed", "")
    monkeypatch.setattr("alphadesk.config.company_names", lambda s: ["YSX Tech Co., Ltd"] if s == "YSXT" else ["NVIDIA CORP"])
    monkeypatch.setattr(news, "_listing_loaded", lambda u: False)

    asked: list[str] = []
    now = datetime.now(timezone.utc)

    class _FV:
        name = "finviz"
        official = False
        READS_SYMBOL = True
        LAST_RESORT = False

        def fetch(self, since, limit=200, until=None, symbols=None):
            asked.append(f"finviz:{symbols[0]}")
            if symbols == ["NVDA"]:
                return [base.Article(id="fv-1", title="NVIDIA ships new chip", url="https://ex.com/nvda",
                                     published_at=now.isoformat(), symbols=["NVDA"], source="Reuters")]
            return []

    class _WS:
        name = "websearch"
        official = False
        READS_SYMBOL = True
        LAST_RESORT = True

        def fetch(self, since, limit=200, until=None, symbols=None):
            asked.append(f"websearch:{symbols[0]}")
            return [base.Article(id="ws-1", title="YSX Tech shares surge on momentum",
                                 url="https://ex.com/ysxt", published_at=now.isoformat(),
                                 symbols=["YSXT"], source="quiverquant")]

    monkeypatch.setattr(news, "_user_news_provider",
                        lambda u, c, prov, cfg: _FV() if prov == "finviz" else _WS())

    nvda = news.symbol_articles(uid, "NVDA", None, 20)
    assert len(nvda) == 1 and "websearch:NVDA" not in asked, "web search skipped when Finviz had a recent story"

    ysxt = news.symbol_articles(uid, "YSXT", None, 20)
    assert len(ysxt) == 1 and "websearch:YSXT" in asked, "web search asked when Finviz returned nothing recent"


# ── Page reader (Trafilatura + SSRF guard) ────────────────────────────────


def test_public_address_rejects_local_private_metadata_and_non_http(monkeypatch):
    def fake_addrinfo(host, port):
        table = {
            "localhost": "127.0.0.1",
            "meta.internal": "169.254.169.254",
            "lan.box": "10.0.0.5",
            "ipv6.local": "::1",
            "example.com": "93.184.216.34",
        }
        if host not in table:
            raise OSError("unknown")
        return [(0, 0, 0, "", (table[host], port))]

    monkeypatch.setattr(pagereader.socket, "getaddrinfo", fake_addrinfo)
    assert pagereader.public_address("https://example.com/story") is True
    assert pagereader.public_address("http://localhost/secret") is False
    assert pagereader.public_address("http://meta.internal/latest/meta-data/") is False
    assert pagereader.public_address("http://lan.box/admin") is False
    assert pagereader.public_address("http://ipv6.local/") is False
    assert pagereader.public_address("file:///etc/passwd") is False
    assert pagereader.public_address("ftp://example.com/file") is False


def test_article_text_extracts_real_prose_and_drops_short_stubs():
    paragraphs = " ".join(["Johnson Outdoors reported fourth-quarter revenue growth driven by stronger fishing demand across North America."] * 8)
    html = f"<html><head><title>JOUT</title></head><body><nav>Home Markets</nav><article><h1>JOUT Earnings</h1><p>{paragraphs}</p></article></body></html>"
    text = pagereader.article_text(html)
    assert text is not None and "Johnson Outdoors reported fourth-quarter revenue" in text
    assert pagereader.article_text("<html><body><p>Subscribe to continue reading.</p></body></html>") is None


def test_full_story_reads_linked_page_only_when_switched_on_and_opened(store, monkeypatch):
    uid = uuid.uuid4().hex
    store.save_articles([{
        "id": "finviz-1", "title": "NVIDIA ships new GPU", "url": "https://example.com/nvda",
        "published_at": datetime.now(timezone.utc).isoformat(), "tickers": ["NVDA"],
        "source": "Reuters", "feeds": ["finviz"],
    }], owner=uid)

    reads: list[str] = []
    monkeypatch.setattr(pagereader, "read", lambda url: (reads.append(url), "Full extracted article body.")[1])

    # Off by default: never fetches the page
    off = news.full_story(uid, "finviz-1")
    assert off is not None and not off.get("body") and reads == []

    # Switched on, but background retry (read_page=False): still never fetches the page
    store.set_user_key(uid, "news", webnews.PAGE_READER, "sealed", "")
    bg = news.full_story(uid, "finviz-1", read_page=False)
    assert bg is not None and not bg.get("body") and reads == []

    # Opened by the reader: fetches once, stores with the story
    opened = news.full_story(uid, "finviz-1")
    assert opened is not None and opened["body"] == "Full extracted article body."
    assert opened.get("body_from") == "page"
    assert reads == ["https://example.com/nvda"]

    # Second open serves from the store without fetching again
    again = news.full_story(uid, "finviz-1")
    assert again is not None and again["body"] == "Full extracted article body."
    assert len(reads) == 1


# ── Watch list sweep ──────────────────────────────────────────────────────


def test_watch_list_prioritises_halts_gainers_losers_board_active_and_expires():
    news_watch.note("u1", "active", ["AAPL", "NVDA"])
    news_watch.note("u1", "losers", ["AGXI"])
    news_watch.note("u1", "gainers", ["YSXT", "NVDA"])
    news_watch.note("u1", "halts", ["HALT1"])
    got = news_watch.watched("u1", board=["NVDA", "MSFT"])
    assert got == ["HALT1", "YSXT", "NVDA", "AGXI", "MSFT", "AAPL"]

    # After LIST_FRESH_S, movers and halts expire and only the board stays.
    future = news_watch.time.monotonic() + news_watch.LIST_FRESH_S + 10
    assert news_watch.watched("u1", board=["NVDA", "MSFT"], now=future) == ["NVDA", "MSFT"]


def test_watch_sweep_respects_kill_switch_budget_and_last_resort(store, monkeypatch):
    uid = uuid.uuid4().hex
    store.create_user(uid, "watch@example.com", "x")
    store.touch_user_seen(uid)
    store.save_board(uid, ["YSXT", "NVDA"], "YSXT")
    store.set_user_key(uid, "news", "finviz", "sealed", "")
    store.set_user_key(uid, "news", "websearch", "sealed", "")
    monkeypatch.setattr("alphadesk.config.company_names",
                        lambda s: ["YSX Tech Co., Ltd"] if s == "YSXT" else ["NVIDIA CORP"])
    monkeypatch.setattr(news, "_listing_loaded", lambda u: False)

    calls: list[tuple[str, str]] = []
    now = datetime.now(timezone.utc)

    class _FV:
        name = "finviz"
        READS_SYMBOL = True
        WATCH_EVERY_S = 180.0
        LAST_RESORT = False

        def fetch(self, since, limit=40, symbols=None):
            calls.append(("finviz", symbols[0]))
            if symbols == ["NVDA"]:
                return [base.Article(id="fv-nvda", title="NVIDIA beats", url="https://ex.com/n",
                                     published_at=now.isoformat(), symbols=["NVDA"], source="Reuters")]
            return []

    class _WS:
        name = "websearch"
        READS_SYMBOL = True
        WATCH_EVERY_S = 1800.0
        LAST_RESORT = True

        def fetch(self, since, limit=40, symbols=None):
            calls.append(("websearch", symbols[0]))
            return [base.Article(id="ws-ysxt", title="YSX Tech jumps 207%", url="https://ex.com/y",
                                 published_at=now.isoformat(), symbols=["YSXT"], source="quiverquant")]

    monkeypatch.setattr(news, "_user_news_provider",
                        lambda u, c, prov, cfg: _FV() if prov == "finviz" else _WS())

    monkeypatch.setenv("ALPHADESK_NEWS_WATCH", "off")
    assert news_watch.cycle() == {} and calls == []

    monkeypatch.setenv("ALPHADESK_NEWS_WATCH", "on")
    done = news_watch.cycle()
    assert done == {uid[:8]: 2}
    # YSXT had nothing from Finviz -> websearch ran; NVDA got a fresh Finviz story -> websearch skipped
    assert ("finviz", "YSXT") in calls and ("websearch", "YSXT") in calls
    assert ("finviz", "NVDA") in calls and ("websearch", "NVDA") not in calls

    # Immediate second pass does nothing: neither symbol is due yet
    calls.clear()
    assert news_watch.cycle() == {} and calls == []


# ── Account API, switches, check, and MCP provenance ──────────────────────


def test_account_switches_check_and_pagereader_not_counted_as_feed(client, store, monkeypatch):
    monkeypatch.setenv("ALPHADESK_VAULT_KEY", MASTER)
    monkeypatch.setenv("ALPHADESK_AUTH", "off")
    monkeypatch.delenv("ALPHADESK_ACCESS_TOKEN", raising=False)
    from alphadesk.app import dashboard
    monkeypatch.setattr(dashboard, "_local_uid_value", None)

    # All four switches start off
    initial = client.get("/api/keys").json()
    by_name = {s["provider"]: s for s in initial["news_sources"]}
    assert set(by_name) == {"tradingview", "finviz", "websearch", "pagereader"}
    assert all(not s["on"] for s in by_name.values())
    assert by_name["pagereader"]["feed"] is False

    # Cannot submit a scraped news source through PUT /api/keys/news
    assert client.put("/api/keys/news", json={"provider": "finviz", "api_key": "1234567890"}).status_code == 422

    # Switching on ONLY pagereader does NOT satisfy /api/news (428 NeedsKey)
    assert client.put("/api/sources/pagereader").status_code == 200
    assert client.get("/api/news").status_code == 428
    assert client.post("/api/sources/finviz/check").status_code == 409

    # Switch on finviz -> now /api/news works and /api/sources/finviz/check runs
    assert client.put("/api/sources/finviz").status_code == 200
    assert client.get("/api/news").status_code == 200
    after = {s["provider"]: s for s in client.get("/api/keys").json()["news_sources"]}
    assert after["finviz"]["on"] is True and after["pagereader"]["on"] is True

    class _Good:
        def fetch(self, since, limit=5, symbols=None):
            return [base.Article(id="1", title="Apple updates", url="https://ex.com/a",
                                 published_at=datetime.now(timezone.utc).isoformat(), symbols=["AAPL"])]

    class _Refused:
        def fetch(self, since, limit=5, symbols=None):
            raise base.ProviderError("scraped source refused (403)")

    monkeypatch.setattr(registry, "build", lambda kind, name, **cfg: _Good())
    good = client.post("/api/sources/finviz/check").json()
    assert good["ok"] is True and good["rows"] == 1 and good["reason"] is None

    monkeypatch.setattr(registry, "build", lambda kind, name, **cfg: _Refused())
    bad = client.post("/api/sources/finviz/check").json()
    assert bad["ok"] is False and bad["reason"] == "scraped source refused (403)"

    # Switch off removes it cleanly
    assert client.delete("/api/keys/news/finviz").status_code == 200
    off = {s["provider"]: s for s in client.get("/api/keys").json()["news_sources"]}
    assert off["finviz"]["on"] is False


def test_data_sources_mcp_marks_scraped_news_sources_unofficial():
    from alphadesk import mcp_server
    out = mcp_server.data_sources()
    for name in ("tradingview", "finviz", "websearch"):
        assert name in out["scraped"]
    by_name = {r["name"]: r for r in out["sources"]}
    for name in ("tradingview", "finviz", "websearch"):
        assert by_name[name]["official"] is False


def test_poll_user_skips_symbol_only_scraped_feeds_and_preserves_errors(store, monkeypatch):
    uid = uuid.uuid4().hex
    store.set_user_key(uid, "news", "finviz", "sealed", "")
    news._feed_errors[(uid, "finviz")] = "scraped source refused (403)"
    fv = webnews.FinvizNews()
    monkeypatch.setattr(news, "_user_news_provider", lambda *a, **k: fv)
    assert news.poll_user(uid, datetime.now(timezone.utc) - timedelta(hours=1)) == 0
    assert news.feed_problem(uid, "finviz") is not None, "no-op market poll must not wipe watch-list error"


def test_a_story_the_cache_showed_late_is_still_asked_for(monkeypatch):
    """TradingView serves every address from a ten-minute cache, so a story
    stamped 11:13 is first seen at about 11:23, after the poll's cursor has
    passed 11:20. The market-wide ask reaches back past the cursor by the
    cache's lag (2026-12-12: Beam's and KKR's stories were missing for hours)."""
    now = int(datetime.now(timezone.utc).timestamp())

    def item(ident, minutes_old):
        return {"id": ident, "title": f"Headline {ident}", "published": now - minutes_old * 60,
                "source": "Reuters", "relatedSymbols": [{"symbol": "NASDAQ:BEAM"}], "storyPath": f"/news/{ident}"}

    monkeypatch.setattr(webnews, "_get", lambda url, accept, timeout=15.0: (
        json.dumps({"items": [item("fresh", 2), item("late", 12), item("old", 40)]}),
        {"cache-control": "max-age=600", "age": "0"}))
    since = datetime.now(timezone.utc) - timedelta(minutes=5)        # the cursor
    got = webnews.TradingViewNews().fetch(since, limit=50)
    assert {a.id for a in got} == {"tradingview-fresh", "tradingview-late"}, "12 minutes behind the cursor is inside the lag; 40 is not"


def test_a_watch_pass_leaves_the_poll_cursor_alone(store, monkeypatch):
    """The newest of a reader's feeds' last-used stamps is where the poll resumes.
    The watch list stores stories under its own clock and must not move it."""
    uid = uuid.uuid4().hex
    store.create_user(uid, "cursor@example.com", "x")
    store.touch_user_seen(uid)
    store.save_board(uid, ["NVDA"], "NVDA")
    store.set_user_key(uid, "news", "finviz", "sealed", "")
    monkeypatch.setattr("alphadesk.config.company_names", lambda s: ["NVIDIA CORP"])
    monkeypatch.setattr(news, "_listing_loaded", lambda u: False)

    class _FV:
        name = "finviz"
        READS_SYMBOL = True
        WATCH_EVERY_S = 180.0
        LAST_RESORT = False

        def fetch(self, since, limit=40, symbols=None):
            return [base.Article(id="fv-1", title="NVIDIA beats", url="https://ex.com/n",
                                 published_at=datetime.now(timezone.utc).isoformat(), symbols=["NVDA"], source="Reuters")]

    monkeypatch.setattr(news, "_user_news_provider", lambda *a, **k: _FV())
    before = {r["provider"]: r.get("last_used_at") for r in store.get_user_keys(uid, "news")}
    assert news_watch.cycle() == {uid[:8]: 1}
    after = {r["provider"]: r.get("last_used_at") for r in store.get_user_keys(uid, "news")}
    assert after == before


def test_yahoo_and_google_rss_parsing_and_tiered_fallback_order(monkeypatch):
    yahoo_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>Tantech Announces Global Live Entertainment Expansion</title>
        <link>https://finance.yahoo.com/news/tanh-1.html</link>
        <description>Strategic expansion via US subsidiary.</description>
        <pubDate>Fri, 11 Dec 2026 14:30:00 +0000</pubDate>
      </item>
    </channel></rss>"""
    floor = datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp()
    y = webnews.parse_yahoo_rss(yahoo_xml, floor, 5, "TANH")
    assert len(y) == 1 and y[0].source == "Yahoo Finance" and y[0].symbols == ["TANH"]

    gn_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>Z Squared Secures New Distribution Deal - GlobeNewswire</title>
        <link>https://news.google.com/articles/zsqr-1</link>
        <pubDate>Fri, 11 Dec 2026 15:00:00 +0000</pubDate>
        <source url="https://globenewswire.com">GlobeNewswire</source>
      </item>
      <item>
        <title>ZSQR Stock Price Forecast. Should You Buy ZSQR? - StockInvest</title>
        <link>https://news.google.com/articles/zsqr-spam</link>
        <pubDate>Fri, 11 Dec 2026 15:05:00 +0000</pubDate>
      </item>
    </channel></rss>"""
    g = webnews.parse_google_news_rss(gn_xml, floor, 5, "ZSQR")
    assert len(g) == 1 and g[0].title == "Z Squared Secures New Distribution Deal" and g[0].source == "GlobeNewswire"

    # Tiered priority: Tavily -> Yahoo RSS -> Google News RSS -> DuckDuckGo (stops once >= 3 found)
    called = []
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.setattr(webnews, "yahoo_rss_articles", lambda sym, fl, lim: called.append("yahoo") or [
        base.Article(id=f"y-{i}", title=f"Yahoo headline {i}", url=f"https://ex.com/{i}",
                     published_at="2026-12-11T15:00:00Z", symbols=[sym], source="Yahoo Finance")
        for i in range(3)
    ])
    monkeypatch.setattr(webnews, "google_news_rss_articles", lambda *a, **k: called.append("google") or [])
    monkeypatch.setattr(webnews, "_search_news", lambda *a, **k: called.append("ddg") or [])
    got = webnews.tiered_web_search("Tantech TANH", "TANH", floor, limit=6)
    assert len(got) == 3 and called == ["yahoo"]

    # With TAVILY_API_KEY set, Tavily runs FIRST
    called.clear()
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test-12345")
    monkeypatch.setattr(webnews, "tavily_articles", lambda q, fl, lim, sym: called.append("tavily") or [
        base.Article(id=f"t-{i}", title=f"Tavily story {i}", url=f"https://tav.com/{i}",
                     published_at="2026-12-12T15:00:00Z", symbols=[sym], source="reuters.com")
        for i in range(3)
    ])
    got2 = webnews.tiered_web_search("Tantech TANH", "TANH", floor, limit=6)
    assert len(got2) == 3 and called == ["tavily"]

    # Relevance filter drops off-target CTOR/TRNR/SpaceX hits for ZSQR
    assert webnews.mentions_subject("Z Squared CEO Issues Q3 Letter", "", "ZSQR", "Z Squared Inc. Common Stock")
    assert webnews.mentions_subject("ZSQR spikes 79% on heavy volume", "", "ZSQR", "Z Squared Inc.")
    assert not webnews.mentions_subject("CTOR Stock News Today: Latest Updates", "", "ZSQR", "Z Squared Inc.")
    assert not webnews.mentions_subject("SpaceX and Meta expand data center spend", "", "ZSQR", "Z Squared Inc.")
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.setattr(webnews, "yahoo_rss_articles", lambda *a, **k: [])
    monkeypatch.setattr(webnews, "google_news_rss_articles", lambda *a, **k: [
        base.Article(id="g-bad", title="CTOR Stock News Today", url="https://ex.com/ctor",
                     published_at="2026-12-12T10:00:00Z", symbols=["ZSQR"], source="MEXC"),
        base.Article(id="g-ok", title="Z Squared announces AI campus milestone", url="https://ex.com/zsqr",
                     published_at="2026-12-12T10:00:00Z", symbols=["ZSQR"], source="PR Newswire"),
    ])
    monkeypatch.setattr(webnews, "_search_news", lambda *a, **k: [])
    filtered = webnews.tiered_web_search("Z Squared ZSQR", "ZSQR", floor, limit=5,
                                         company_name="Z Squared Inc. Common Stock", require_match=True)
    assert [a.id for a in filtered] == ["g-ok"]

    # CGTL quote-page spam regression (2026-12-15): MarketWatch bare company
    # name + quote URL and Quantisnow "stock price, news and earnings" are
    # dropped while real news headlines stay kept.
    assert webnews.is_quote_page(
        "Creative Global Technology Holdings Ltd. Cl A",
        "https://www.marketwatch.com/investing/stock/cgtl",
        "MarketWatch",
    )
    assert webnews.is_quote_page(
        "Creative Global Technology (CGTL) stock price, news and earnings",
        "https://news.google.com/rss/articles/CBMi123",
        "Quantisnow",
    )
    assert webnews.is_quote_page(
        "Creative Global Technology Holdings Ltd. Cl A",
        "https://example.com/any-path",
    )
    assert not webnews.is_quote_page(
        "Creative Global Technology Holdings Files to Offer Up to $6.5M of Units",
        "https://www.marketwatch.com/story/creative-global-files-units",
        "MarketWatch",
    )
    assert not webnews.is_quote_page(
        "Apple Inc. Reports Record Q4 Revenue",
        "https://finance.yahoo.com/news/apple-reports-q4.html",
        "Yahoo Finance",
    )
    # search_articles (DuckDuckGo) also drops MarketWatch quote pages
    now_ts = datetime.now(timezone.utc).timestamp()
    ddg_out = webnews.search_articles([
        {"title": "Creative Global Technology Holdings Ltd. Cl A",
         "url": "https://www.marketwatch.com/investing/stock/cgtl",
         "date": now_ts, "source": "MarketWatch", "excerpt": "CGTL quote"},
        {"title": "Creative Global Technology Holdings Files to Offer Up to $6.5M of Units",
         "url": "https://www.dowjones.com/news/cgtl-units",
         "date": now_ts, "source": "Dow Jones Newswires", "excerpt": "Unit offering"},
    ], floor, 10, "CGTL")
    assert len(ddg_out) == 1 and "Files to Offer" in ddg_out[0].title

    # REED surname / common-word / ALL-CAPS / Arabic-source / Kalkine quote-spam
    # regressions (2026-12-17):
    from alphadesk.ingest import news as news_mod
    monkeypatch.setattr("alphadesk.config.company_names", lambda s: ["REED'S, INC."] if s.upper() == "REED" else [])
    for bad_title in (
        "Deere & Co. Officer Reed Receives 4,501 Shares in Settlement",
        "Reed Hastings’ Netflix Shares Have Lost $1 Billion Since April",
        "I’ve tried the best reed diffusers as a Room Decor Editor",
        "C1 fund director Scott A. Reed buys $29,400 in company shares",
        "AUSSIE LEGENDS REFECT ON FUTURE OF AUSSIE DRAG RACING IN 2030, PT 4 - DANIEL REED",
        "Was Lou Reed’s ‘Berlin’ always a masterpiece?",
        "Dylan Matlock-Reed's Full-Size Photos",
        "WWE's Oba Femi Breaks Silence On Bronson Reed's Death Angle",
    ):
        assert not news_mod._names_the_company("REED", bad_title), bad_title
        assert not webnews.mentions_subject(bad_title, "", "REED", "REED'S, INC."), bad_title
    for good_title in (
        "Reed's, Inc. Welcomes NBA Superstar James Harden as Investor and Global Brand Ambassador",
        "Reed’s, Inc. (REED) Names James Harden Investor and Global Brand Ambassador",
        "Reeds Q3 net sales fall on lower volumes from national customers",
        "REED: Margins improved and $10M in new capital supports a targeted 2027 growth push",
    ):
        assert news_mod._names_the_company("REED", good_title), good_title
        assert webnews.mentions_subject(good_title, "", "REED", "REED'S, INC."), good_title
    assert webnews.is_quote_page("(AMEX: REED) Share Price, REED Stock News, REED Share Price & Updates", "https://kalkine.co.uk/reed")
    assert not webnews.is_likely_english("Bronson Reed WWE match", "", "شبكة تواصل الإخبارية")
