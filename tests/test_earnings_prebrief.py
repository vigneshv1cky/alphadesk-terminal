"""Tests for the on-demand Pre-earnings brief (options-implied move math,
verbatim prior-quarter guidance verification, caching, and API routes)."""

from __future__ import annotations

import base64
import os

from fastapi.testclient import TestClient

from alphadesk.ingest import earnings_prebrief as ep


def test_pick_earnings_expiry_and_implied_move_from_chain():
    exps = ["2026-12-11", "2026-12-18", "2026-12-24", "2027-01-15"]
    assert ep.pick_earnings_expiry(exps, "2026-12-17", "2026-12-13") == "2026-12-18"
    assert ep.pick_earnings_expiry(exps, "2026-12-18", "2026-12-13") == "2026-12-18"
    assert ep.pick_earnings_expiry(exps, None, "2026-12-13") == "2026-12-18"
    assert ep.pick_earnings_expiry(["2027-06-18"], "2026-12-17", "2026-12-13") is None

    chain = {
        "expiry": "2026-12-18",
        "calls": [
            {"strike": 95.0, "bid": 7.0, "ask": 7.4, "mid": 7.2},
            {"strike": 100.0, "bid": 4.4, "ask": 4.6, "mid": 4.5},
            {"strike": 105.0, "bid": 2.0, "ask": 2.2, "mid": 2.1},
        ],
        "puts": [
            {"strike": 95.0, "bid": 2.0, "ask": 2.4, "mid": 2.2},
            {"strike": 100.0, "bid": 4.2, "ask": 4.4, "mid": 4.3},
            {"strike": 105.0, "bid": 6.8, "ask": 7.2, "mid": 7.0},
        ],
    }
    got = ep.implied_move_from_chain(100.2, chain)
    assert got is not None
    assert got["expiry"] == "2026-12-18"
    assert got["strike"] == 100.0
    assert got["straddle"] == 8.8
    assert got["implied_move_pct"] == 8.8
    assert got["low_price"] == 91.4
    assert got["high_price"] == 109.0
    assert ep.implied_move_from_chain(0, chain) is None
    assert ep.implied_move_from_chain(100.0, {"expiry": "2026-12-18", "calls": [], "puts": []}) is None


def test_generate_prebrief_verifies_verbatim_guidance_and_caches(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPHADESK_DATA", str(tmp_path))
    monkeypatch.setenv("ALPHADESK_VAULT_KEY", base64.b64encode(os.urandom(32)).decode())
    monkeypatch.setenv("ALPHADESK_AUTH", "off")
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "test-key")

    from alphadesk import ai_client
    from alphadesk.ledger import store
    store.init()
    uid = store.ensure_local_user()

    real_release = (
        "Micron Technology Reports Results for the Fourth Quarter. "
        "For the first quarter of fiscal 2027, Micron expects revenue of $62.0 billion plus or minus $1.0 billion "
        "and diluted EPS of $38.50 plus or minus $0.75."
    )
    monkeypatch.setattr(ep, "_prior_release_excerpt", lambda sym: (
        {"form": "8-K", "filing_date": "2026-09-25", "accession": "0001-26-000001", "url": "https://www.sec.gov/ex99.htm"},
        real_release,
    ))
    monkeypatch.setattr(ep, "_recent_company_news", lambda owner, sym, name, since: [
        {"article_id": "n1", "title": "Analysts hike Micron HBM estimates", "summary": "Strong AI server demand",
         "source": "Reuters", "url": "https://reuters.com/mu", "published_at": "2026-12-12T14:00:00Z"},
    ])
    class _Router:
        def ask(self, method, *args):
            if method == "quote":
                return {"price": 100.0, "name": "Micron Technology Inc."}
            if method == "earnings_insights":
                return {"periods": [{"period": "2026-12-17", "eps": {"analysts": 28, "avg": 39.39, "low": 37.0, "high": 42.0},
                                     "revenue": {"analysts": 31, "avg": 63.85e9, "low": 61e9, "high": 66e9}}]}
            if method == "option_expirations":
                return ["2026-12-18"]
            if method == "option_chain":
                return {"expiry": "2026-12-18",
                        "calls": [{"strike": 100.0, "mid": 5.0}],
                        "puts": [{"strike": 100.0, "mid": 5.0}]}
            return None
    monkeypatch.setattr("alphadesk.providers.get_prices", lambda: _Router())
    monkeypatch.setattr("alphadesk.ingest.edgar_financials.fundamentals_series",
                        lambda *a, **k: {"series": {"revenue": [{"t": "2026-08-31", "v": 58e9}], "diluted_eps": [{"t": "2026-08-31", "v": 35.0}]}})

    calls = {"n": 0}
    def fake_chat_json(messages, **kw):
        calls["n"] += 1
        assert isinstance(messages, list) and len(messages) == 2
        return {
            "setup_summary": "Consensus expects $39.39 EPS on $63.85B revenue, above management's prior midpoint.",
            "prior_guidance": {
                "summary": "Management guided Q1 revenue of $62.0B +/- $1.0B and diluted EPS of $38.50 +/- $0.75.",
                "quote": "Micron expects revenue of $62.0 billion plus or minus $1.0 billion",
                "source_id": "F1",
            },
            "watchpoints": [
                {"topic": "HBM demand", "detail": "Analysts recently raised HBM estimates ahead of the print.", "source_ids": ["N1", "C1"]},
                {"topic": "Implied swing", "detail": "Options price a +/-10.0% move by Dec 18.", "source_ids": ["O1"]},
            ],
            "risks": [{"text": "Any miss vs the $63.85B bar could trigger a sharp repricing.", "source_ids": ["C1", "O1"]}],
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_chat_json)

    assert ep.cached_prebrief("MU", uid) is None
    r1 = ep.generate_prebrief("MU", uid, report_date="2026-12-17", session="AMC")
    assert calls["n"] == 1 and r1["cached"] is False
    assert r1["implied_move"]["implied_move_pct"] == 10.0
    assert r1["prior_guidance"]["quote"] == "Micron expects revenue of $62.0 billion plus or minus $1.0 billion"
    assert len(r1["watchpoints"]) == 2

    # Second call hits cache with zero AI calls
    r2 = ep.generate_prebrief("MU", uid, report_date="2026-12-17", session="AMC")
    assert calls["n"] == 1 and r2["cached"] is True
    assert ep.cached_prebrief("MU", uid) is not None

    # Fabricated quote must be stripped by quote_in_text
    def fake_fabricated(messages, **kw):
        return {
            "setup_summary": "Consensus stands at $39.39.",
            "prior_guidance": {"summary": "Guided higher.", "quote": "We will triple revenue next year", "source_id": "F1"},
            "watchpoints": [{"topic": "Consensus", "detail": "Watch $39.39 EPS.", "source_ids": ["C1"]}],
            "risks": [],
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_fabricated)
    r3 = ep.generate_prebrief("MU", uid, report_date="2026-12-17", session="AMC", force=True)
    assert r3["prior_guidance"]["quote"] == ""

    # API routes
    from alphadesk.app.dashboard import app
    c = TestClient(app)
    assert c.get("/api/earnings/pre-brief/MU").status_code == 200
    assert c.get("/api/earnings/pre-brief/MU").json()["brief"]["symbol"] == "MU"
