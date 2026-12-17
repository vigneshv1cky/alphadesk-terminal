"""Tests for the event-first Breaking Catalysts feed (/catalysts)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from alphadesk.ingest import catalysts


def test_classify_filing_identifies_dilution_13d_and_8k_items():
    assert catalysts.classify_filing({"form": "424B5", "items": []}) == ("Offering · 424B5", True)
    assert catalysts.classify_filing({"form": "S-3", "items": []}) == ("Offering · S-3", True)
    assert catalysts.classify_filing({"form": "SCHEDULE 13D", "items": []}) == ("Activist 13D", False)
    assert catalysts.classify_filing({"form": "RW", "items": []}) == ("S-1 withdrawal", False)
    assert catalysts.classify_filing({"form": "8-K", "items": ["1.01", "9.01"]}) == ("Material deal", False)
    assert catalysts.classify_filing({"form": "8-K", "items": ["2.02"]}) == ("Earnings", False)
    assert catalysts.classify_filing({"form": "8-K", "items": ["7.01"]}) is None
    assert catalysts.classify_filing({"form": "4", "items": []}) is None

    # Wire catalyst filter keeps hard company events and drops analyst/fluff spam
    assert catalysts.classify_wire_catalyst({
        "title": "RTX's Raytheon Awarded $1.9 Billion Contract for Patriot Systems in Germany",
        "tickers": ["RTX"], "source": "PR Newswire", "url": "https://prnewswire.com/rtx",
    }) == ("Contract", False)
    assert catalysts.classify_wire_catalyst({
        "title": "Protara Shares Slide on $75M Public Offering",
        "tickers": ["TARA"], "source": "Dow Jones", "url": "https://dowjones.com/tara",
    }) == ("Offering / Dilution", True)
    assert catalysts.classify_wire_catalyst({
        "title": "Piper Sandler maintains Shopify at Overweight, raises price target to $190",
        "tickers": ["SHOP"], "source": "Benzinga", "url": "https://benzinga.com/shop",
    }) is None
    assert catalysts.classify_wire_catalyst({
        "title": "Lennar's Weak F4Q May Not Read Through to Rivals — Market Talk",
        "tickers": ["LEN"], "source": "Dow Jones", "url": "https://dowjones.com/len",
    }) is None


def test_catalysts_feed_orders_chronologically_flags_early_and_serves_api(store, client, monkeypatch):
    uid = store.ensure_local_user()
    catalysts._cache.clear()
    now = datetime.now(timezone.utc)
    t_new = (now - timedelta(minutes=3)).isoformat()
    t_old = (now - timedelta(minutes=25)).isoformat()

    monkeypatch.setattr("alphadesk.ingest.edgar_feed.recent", lambda limit=150, listed_only=True: {
        "filings": [
            {"form": "8-K", "items": ["1.01"], "item_labels": ["Entry into Material Definitive Agreement"],
             "symbols": ["ACME"], "company": "Acme Corp.", "accession": "0001-26-0001",
             "url": "https://www.sec.gov/acme.htm", "filed_at": t_new},
            {"form": "424B5", "items": [], "item_labels": [],
             "symbols": ["DILU"], "company": "Dilu Inc.", "accession": "0001-26-0002",
             "url": "https://www.sec.gov/dilu.htm", "filed_at": t_old},
        ],
    })
    monkeypatch.setattr(catalysts, "_fetch_quotes_batch", lambda owner, syms: {
        "ACME": {"price": 12.40, "change_pct": 1.8, "volume": 500_000, "name": "Acme Corp."},
        "DILU": {"price": 4.10, "change_pct": -18.2, "volume": 2_000_000, "name": "Dilu Inc."},
    })

    snap = catalysts.feed(uid, limit=50, use_cache=False)
    assert [r["symbol"] for r in snap["rows"]] == ["ACME", "DILU"]
    assert snap["rows"][0]["tag"] == "Material deal" and snap["rows"][0]["early_move"] is True
    assert snap["rows"][1]["dilution"] is True and snap["rows"][1]["early_move"] is False
    assert snap["counts"]["early"] == 1 and snap["counts"]["dilution"] == 1

    # API route answers 200
    monkeypatch.setattr(catalysts, "feed", lambda owner, limit=80: snap)
    resp = client.get("/api/catalysts/breaking")
    assert resp.status_code == 200 and resp.json()["counts"]["total"] == 2
