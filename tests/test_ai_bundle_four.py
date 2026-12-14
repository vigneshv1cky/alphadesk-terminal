"""Tests for Bundle A AI panels: Board brief (/portfolio), Options positioning
(/options), Business in plain English (/profile), and News feed digest (/news)."""

from __future__ import annotations

import base64
import os

from fastapi.testclient import TestClient

from alphadesk.ingest import board_brief, news_digest, options_explain, profile_explain


def _setup_env(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPHADESK_DATA", str(tmp_path))
    monkeypatch.setenv("ALPHADESK_VAULT_KEY", base64.b64encode(os.urandom(32)).decode())
    monkeypatch.setenv("ALPHADESK_AUTH", "off")
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "test-key")
    from alphadesk.ledger import store
    store.init()
    return store.ensure_local_user()


def test_options_summarize_chain_and_realized_vol():
    bars = [{"c": 100.0 * (1.01 if i % 2 == 0 else 0.99)} for i in range(25)]
    rv = options_explain.realized_vol_20d(bars)
    assert rv is not None and rv > 0

    chain = {
        "expiry": "2026-12-18",
        "calls": [
            {"strike": 100.0, "volume": 500, "open_interest": 2000, "mid": 3.0, "iv": 0.45},
            {"strike": 110.0, "volume": 200, "open_interest": 8000, "mid": 0.8, "iv": 0.42},
        ],
        "puts": [
            {"strike": 90.0, "volume": 400, "open_interest": 6000, "mid": 0.9, "iv": 0.52},
            {"strike": 100.0, "volume": 300, "open_interest": 1500, "mid": 2.8, "iv": 0.47},
        ],
    }
    st = options_explain.summarize_chain(100.0, chain, [], rv)
    assert st["call_volume"] == 700 and st["put_volume"] == 700
    assert st["pc_volume_ratio"] == 1.0
    assert st["call_wall"] == {"strike": 110.0, "oi": 8000}
    assert st["put_wall"] == {"strike": 90.0, "oi": 6000}
    assert st["atm_iv_pct"] == 46.0
    assert st["implied_move"]["implied_move_pct"] == 5.8


def test_board_brief_preserves_order_and_caches(tmp_path, monkeypatch):
    uid = _setup_env(tmp_path, monkeypatch)
    from alphadesk import ai_client

    class _Router:
        def ask(self, method, *args):
            if method == "quotes":
                return {"NVDA": {"price": 130.0, "change_pct": 2.4}, "MU": {"price": 760.0, "change_pct": -1.1}}
            return {}
    monkeypatch.setattr("alphadesk.providers.get_prices", lambda: _Router())
    monkeypatch.setattr("alphadesk.providers.webnews.yahoo_rss_articles", lambda *a, **k: [])
    monkeypatch.setattr("alphadesk.ingest.edgar.recent_filings", lambda *a, **k: [])
    monkeypatch.setattr("alphadesk.ingest.insider.get_insider_trades", lambda *a, **k: [])

    calls = {"n": 0}
    def fake_chat(messages, **kw):
        calls["n"] += 1
        # Deliberately return reversed order to verify board_brief preserves input order!
        return {
            "headline": "NVDA advances while MU dips ahead of earnings.",
            "overview": "Semiconductor names were mixed today across the board.",
            "by_symbol": [
                {"symbol": "MU", "status": "Quiet", "detail": "Down 1.1% with no new filing.", "source_ids": ["Q2"]},
                {"symbol": "NVDA", "status": "Mover", "detail": "Up 2.4% on active session.", "source_ids": ["Q1"]},
            ],
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_chat)

    r1 = board_brief.generate_board_brief(["NVDA", "MU"], uid)
    assert calls["n"] == 1 and r1["cached"] is False
    assert [x["symbol"] for x in r1["by_symbol"]] == ["NVDA", "MU"]
    r2 = board_brief.generate_board_brief(["NVDA", "MU"], uid)
    assert calls["n"] == 1 and r2["cached"] is True

    from alphadesk.app.dashboard import app
    c = TestClient(app)
    resp = c.get("/api/portfolio/brief?symbols=NVDA,MU")
    assert resp.status_code == 200 and resp.json()["brief"]["headline"].startswith("NVDA")


def test_profile_explain_verifies_verbatim_quote_and_news_digest_caches(tmp_path, monkeypatch):
    uid = _setup_env(tmp_path, monkeypatch)
    from alphadesk import ai_client

    tenk_text = "Micron Technology designs and manufactures memory and storage products including DRAM and NAND flash for data centers."
    monkeypatch.setattr("alphadesk.ingest.company.profile", lambda sym: {
        "name": "Micron Technology Inc.",
        "edgar": {"legal_name": "Micron Technology Inc.", "sic_description": "Semiconductors"},
        "tenk": {"form": "10-K", "filing_date": "2026-10-08", "accession": "0001-26-10K",
                 "url": "https://www.sec.gov/10k.htm", "business": tenk_text},
    })
    monkeypatch.setattr("alphadesk.ingest.edgar_financials.fundamentals_series",
                        lambda *a, **k: {"series": {"revenue": [{"t": "2026-08-31", "v": 150e9}]}})
    monkeypatch.setattr(ai_client, "chat_json", lambda messages, **kw: {
        "one_liner": "Micron manufactures DRAM and NAND memory chips for data centers and devices.",
        "how_it_makes_money": "It sells high-bandwidth memory and flash storage to cloud and enterprise customers.",
        "segments": [{"name": "DRAM & HBM", "detail": "High-speed memory for AI servers."}],
        "key_risks": [{"risk": "Memory cyclicality", "detail": "Pricing swings with industry supply."}],
        "quote": "Micron Technology designs and manufactures memory and storage products",
    })
    p1 = profile_explain.explain_profile("MU", uid)
    assert p1["cached"] is False
    assert p1["quote"] == "Micron Technology designs and manufactures memory and storage products"
    assert profile_explain.cached_profile_explain("MU", uid) is not None

    # News digest
    calls = {"n": 0}
    def fake_digest(messages, **kw):
        calls["n"] += 1
        return {
            "overview": "Semiconductor export policy and AI capex led today's headlines.",
            "themes": [
                {"theme": "AI server demand", "detail": "Cloud firms expanded GPU orders.", "tickers": ["NVDA"], "source_ids": ["N1"]},
            ],
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_digest)
    arts = [
        {"article_id": "a1", "title": "Hyperscalers raise AI GPU orders", "source": "Reuters",
         "published_at": "2026-12-13T12:00:00Z", "url": "https://ex.com/1", "tickers": ["NVDA"]},
    ]
    d1 = news_digest.digest_news(arts, uid, label="Semiconductors")
    assert calls["n"] == 1 and d1["cached"] is False and len(d1["themes"]) == 1
    d2 = news_digest.digest_news(arts, uid, label="Semiconductors")
    assert calls["n"] == 1 and d2["cached"] is True

    from alphadesk.app.dashboard import app
    c = TestClient(app)
    r = c.post("/api/news/digest", json={"label": "Semiconductors", "articles": arts})
    assert r.status_code == 200 and r.json()["cached"] is True
