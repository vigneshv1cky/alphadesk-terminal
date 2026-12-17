"""Live Catalyst Radar (2026-12-13): unites halts, gainers and losers across
categories with instant stored headlines, SEC filings and cached AI briefs."""
from datetime import datetime, timezone

from alphadesk.ingest import radar


def test_radar_merges_halts_gainers_losers_with_instant_catalysts(store, monkeypatch):
    uid = store.ensure_local_user()
    now_iso = datetime.now(timezone.utc).isoformat()
    store.save_articles([
        {"id": "n-acme", "title": "Acme surges after FDA clears device",
         "summary": "Clearance announced this morning.", "source": "Reuters",
         "url": "https://example.com/acme", "published_at": now_iso, "tickers": ["ACME"]},
        {"id": "n-btc", "title": "Bitcoin rallies past $108,000 on ETF inflows",
         "summary": "Spot ETFs drew $1.1B.", "source": "Reuters",
         "url": "https://example.com/btc", "published_at": now_iso, "tickers": ["COIN"]},
    ], owner=uid)
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "oc_sk_test_1234567890")
    from alphadesk import ai_client
    store.set_ai_cache(uid, "why_moving", "ACME:deadbeef", ai_client.chat_model(), {
        "symbol": "ACME", "has_catalyst": True,
        "summary": "FDA cleared Acme's device this morning.",
        "bullets": [{"text": "FDA clearance announced.", "source_ids": ["N1"]}],
        "sources": [{"id": "N1", "kind": "news", "label": "Reuters", "title": "Acme surges", "url": "https://example.com/acme", "at": now_iso}],
        "news_count": 1, "filing_count": 0,
    })

    monkeypatch.setattr(radar, "_fetch_halts", lambda owner: ([
        {"symbol": "ACME", "name": "Acme Corp", "reason_code": "T1", "reason": "News pending", "halt_time": "10:14:00"},
    ], True))
    monkeypatch.setattr(radar, "_fetch_category", lambda owner, cat, top: (cat, {
        "stocks": {"tabs": [
            {"id": "gainers", "rows": [
                {"symbol": "ACME", "name": "Acme Corp", "price": 18.5, "change_pct": 42.3, "liquidity": 25_000_000},
                {"symbol": "BIGG", "name": "Big Gainer", "price": 12.0, "change_pct": 18.0, "liquidity": 8_000_000},
            ]},
            {"id": "losers", "rows": [
                {"symbol": "DROP", "name": "Drop Inc", "price": 6.2, "change_pct": -24.5, "liquidity": 4_000_000},
            ]},
        ]},
        "crypto": {"tabs": [
            {"id": "gainers", "rows": [
                {"symbol": "BTC-USD", "name": "Bitcoin", "price": 108200.0, "change_pct": 6.4, "liquidity": 500_000_000},
            ]},
        ]},
    }.get(cat)))

    from alphadesk.ingest import edgar_feed
    monkeypatch.setattr(edgar_feed, "recent", lambda limit=120, listed_only=True: {
        "filings": [{
            "symbols": ["DROP"], "form": "8-K", "filed_at": now_iso,
            "url": "https://www.sec.gov/1", "accession": "0001-26-0001",
            "items": [{"number": "2.02", "label": "Results of Operations"}],
        }],
    })

    snap = radar.snapshot(uid, categories=["stocks", "crypto"], top=10, use_cache=False)
    assert snap["halts_available"] is True
    assert snap["counts"] == {"total": 4, "halts": 1, "gainers": 2, "losers": 1}

    # Halted stock comes FIRST, merged with its live gainer price/move + cached brief + headline
    assert [r["symbol"] for r in snap["rows"]] == ["ACME", "DROP", "BIGG", "BTC-USD"]
    acme = snap["rows"][0]
    assert acme["halted"] is True and acme["halt_code"] == "T1" and acme["change_pct"] == 42.3
    assert acme["latest_news"]["title"].startswith("Acme surges")
    assert acme["brief"]["summary"].startswith("FDA cleared")

    # Loser carries its 8-K filing join
    drop = snap["rows"][1]
    assert drop["latest_filing"]["form"] == "8-K" and drop["latest_filing"]["items"] == ["2.02"]

    # Crypto carries crypto news via cryptonews.select
    btc = snap["rows"][3]
    assert btc["latest_news"]["title"].startswith("Bitcoin rallies")


def test_radar_endpoint_answers_200(client, monkeypatch):
    monkeypatch.setattr(radar, "snapshot", lambda owner, categories=None, top=12: {
        "updated_at": "2026-12-13T18:00:00Z", "halts_available": False,
        "categories": ["stocks"], "counts": {"total": 0, "halts": 0, "gainers": 0, "losers": 0}, "rows": [],
    })
    r = client.get("/api/radar")
    assert r.status_code == 200 and r.json()["counts"]["total"] == 0


def test_radar_snapshot_cache_serves_second_call_without_refetch(store, monkeypatch):
    uid = store.ensure_local_user()
    radar._radar_cache.clear()
    calls = []
    monkeypatch.setattr(radar, "_fetch_halts", lambda owner: ([], False))
    monkeypatch.setattr(radar, "_fetch_category", lambda owner, cat, top: (calls.append(cat) or cat, {"tabs": []}))
    from alphadesk.ingest import edgar_feed
    monkeypatch.setattr(edgar_feed, "recent", lambda limit=120, listed_only=True: {"filings": []})

    a = radar.snapshot(uid, categories=["stocks"], top=8)
    b = radar.snapshot(uid, categories=["stocks"], top=8)
    assert a is b and calls == ["stocks"]


def test_radar_fill_missing_headlines_uses_yahoo_rss_and_caches(monkeypatch):
    radar._rss_memo.clear()
    fetched: list[str] = []
    def fake_yahoo(sym, floor_ts):
        fetched.append(sym)
        return {"article_id": f"y-{sym}", "title": f"{sym} headline", "source": "Yahoo Finance",
                "url": f"https://finance.yahoo.com/news/{sym}", "published_at": "2026-12-16T12:00:00Z"}
    monkeypatch.setattr(radar, "_yahoo_latest_headline", fake_yahoo)

    rows = [
        {"symbol": "HAVE", "category": "stocks", "latest_news": {"title": "Already stored"}},
        {"symbol": "CABO", "category": "stocks", "latest_news": None},
        {"symbol": "SMH", "category": "etfs", "latest_news": None},
        {"symbol": "BTC-USD", "category": "crypto", "latest_news": None},
    ]
    radar._fill_missing_headlines(rows, 0.0, allow_in_pytest=True)
    assert sorted(fetched) == ["CABO", "SMH"]
    assert rows[0]["latest_news"]["title"] == "Already stored"
    assert rows[1]["latest_news"]["title"] == "CABO headline"
    assert rows[2]["latest_news"]["title"] == "SMH headline"
    assert rows[3]["latest_news"] is None

    # Second call hits 10-minute memo with zero fetches
    rows2 = [{"symbol": "CABO", "category": "stocks", "latest_news": None}]
    radar._fill_missing_headlines(rows2, 0.0, allow_in_pytest=True)
    assert len(fetched) == 2 and rows2[0]["latest_news"]["title"] == "CABO headline"
    radar._rss_memo.clear()
