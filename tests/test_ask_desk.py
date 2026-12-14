"""Tests for Ask AlphaDesk (symbol extraction, intent classification, parallel
targeted pre-fetch, citation extraction, multi-turn history, and POST /api/ai/ask)."""

from __future__ import annotations

import base64
import os

from fastapi.testclient import TestClient

from alphadesk.ingest import ask_desk


def test_extract_symbols_and_detect_intents():
    known = {"NVDA", "MU", "AAPL", "TSLA", "ORCL", "AVGO"}
    # Explicit comparison ignores stop words like VS, AND, CEO
    assert ask_desk.extract_symbols("Compare MU vs NVDA revenue and margins", "AAPL", ["AAPL", "MU"], known) == ["MU", "NVDA"]
    # Lowercase board symbols match
    assert ask_desk.extract_symbols("did mu insiders sell?", "AAPL", ["AAPL", "MU"], known) == ["MU"]
    # Implicit active symbol
    assert ask_desk.extract_symbols("Did insiders sell this month?", "NVDA", ["NVDA", "MU"], known) == ["NVDA"]
    # Board-wide question returns full board up to cap
    assert ask_desk.extract_symbols("Which stocks on my board report earnings this week?", "NVDA", ["NVDA", "MU", "ORCL"], known) == ["NVDA", "MU", "ORCL"]
    # Fuzzy company name resolution ("boaeing companie" -> BA!)
    titles = {"BA": "BOEING CO", "NVDA": "NVIDIA CORP", "MSFT": "MICROSOFT CORP"}
    assert ask_desk.extract_symbols("boaeing companie will move now because of new deals?", "MU", ["MU"], known | {"BA"}, titles) == ["BA"]
    assert "catalyst" in ask_desk.detect_intents("boaeing companie will move now because of new deals?")

    assert "insiders" in ask_desk.detect_intents("Did the CEO sell Form 4 shares?")
    assert "options" in ask_desk.detect_intents("What is the ATM straddle implied move and call wall?")
    assert "earnings" in ask_desk.detect_intents("What is consensus EPS and guidance?")
    assert "macro" in ask_desk.detect_intents("Where are 10Y Treasury yields and top movers today?")


def test_ask_desk_fetches_targeted_sources_and_returns_citations(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPHADESK_DATA", str(tmp_path))
    monkeypatch.setenv("ALPHADESK_VAULT_KEY", base64.b64encode(os.urandom(32)).decode())
    monkeypatch.setenv("ALPHADESK_AUTH", "off")
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "test-key")

    from alphadesk import ai_client
    from alphadesk.ledger import store
    store.init()
    uid = store.ensure_local_user()

    monkeypatch.setattr("alphadesk.ingest.edgar._ticker_cik_map", lambda: {"NVDA": "0001045810", "MU": "0000723125"})
    class _Router:
        def ask(self, method, *args):
            if method == "quotes":
                return {"NVDA": {"name": "NVIDIA Corp.", "price": 130.5, "change_pct": 1.8, "market_cap": 3.2e12}}
            return None
    monkeypatch.setattr("alphadesk.providers.get_prices", lambda: _Router())
    monkeypatch.setattr("alphadesk.ingest.edgar_financials.fundamentals_series",
                        lambda *a, **k: {"series": {"revenue": [{"t": "2026-10-25", "v": 115.8e9}], "diluted_eps": [{"t": "2026-10-25", "v": 3.12}]}})
    monkeypatch.setattr("alphadesk.ingest.edgar.recent_filings", lambda *a, **k: [])
    monkeypatch.setattr("alphadesk.providers.webnews.yahoo_rss_articles", lambda *a, **k: [])
    ins_called = {"n": 0}
    def fake_insiders(sym, limit=8):
        ins_called["n"] += 1
        return [{"date": "2026-12-02", "insider": "Jensen Huang", "role": "CEO", "side": "Sale",
                 "value": 12_000_000, "is_10b5_1": True, "url": "https://www.sec.gov/form4.xml"}]
    monkeypatch.setattr("alphadesk.ingest.insider.get_insider_trades", fake_insiders)

    seen_models = []
    def fake_chat(messages, **kw):
        seen_models.append(kw.get("model"))
        return {
            "answer": "NVIDIA CEO Jensen Huang sold $12.00M on 2026-12-02 under a scheduled 10b5-1 plan [I1]. NVDA last traded at $130.50 (+1.80%) [Q1].",
            "cited_ids": ["I1", "Q1"],
            "followups": ["What is NVDA's latest quarterly revenue?", "What are NVDA options pricing?"],
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_chat)

    res = ask_desk.ask("Did NVDA insiders sell recently?", uid, symbol="NVDA", board=["NVDA", "MU"])
    assert ins_called["n"] == 1
    assert res["symbols"] == ["NVDA"]
    assert [s["id"] for s in res["sources"]] == ["I1", "Q1"]
    assert len(res["followups"]) == 2
    assert seen_models[-1] == ai_client.chat_model()

    # Deep mode switches to deep model & API endpoint works
    from alphadesk.app.dashboard import app
    c = TestClient(app)
    resp = c.post("/api/ai/ask", json={"question": "Did insiders sell?", "symbol": "NVDA", "board": ["NVDA"], "deep": True})
    assert resp.status_code == 200
    assert resp.json()["sources"][0]["id"] == "I1"
    assert seen_models[-1] == ai_client.deep_model()
