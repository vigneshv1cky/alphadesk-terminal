"""Tests for Post-earnings reaction & guidance check (/earnings) and
Week ahead macro & catalyst brief (/calendars)."""

from __future__ import annotations

import base64
import os

from fastapi.testclient import TestClient

from alphadesk.ingest import earnings_reaction, week_ahead


def _setup(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPHADESK_DATA", str(tmp_path))
    monkeypatch.setenv("ALPHADESK_VAULT_KEY", base64.b64encode(os.urandom(32)).decode())
    monkeypatch.setenv("ALPHADESK_AUTH", "off")
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "test-key")
    from alphadesk.ledger import store
    store.init()
    return store.ensure_local_user()


def test_earnings_reaction_verifies_verbatim_guidance_and_caches(tmp_path, monkeypatch):
    uid = _setup(tmp_path, monkeypatch)
    from alphadesk import ai_client

    ex99 = (
        "Oracle Announces Fiscal 2027 Q2 Financial Results. "
        "Cloud infrastructure revenue grew 52% year over year. "
        "For Q3, management now expects total revenue growth of 11% to 13%, raising the prior range."
    )
    monkeypatch.setattr(earnings_reaction, "_pick_earnings_filing", lambda sym, rd: (
        {"form": "8-K", "filing_date": "2026-12-09", "accession": "0001-26-ORCL", "url": "https://www.sec.gov/orcl.htm"},
        ex99,
    ))
    monkeypatch.setattr(earnings_reaction, "_recent_news", lambda owner, sym, since: [])
    class _Router:
        def ask(self, method, *args):
            if method == "quote":
                return {"name": "Oracle Corp.", "price": 185.0, "change_pct": -6.2}
            return None
    monkeypatch.setattr("alphadesk.providers.get_prices", lambda: _Router())
    monkeypatch.setattr("alphadesk.ingest.earnings_record.history", lambda sym: {
        "reports": [{"date": "2026-12-09", "eps_actual": 1.50, "eps_estimate": 1.48, "revenue": 14.1e9, "revenue_estimate": 14.2e9}],
    })
    monkeypatch.setattr("alphadesk.ingest.edgar_financials.fundamentals_series",
                        lambda *a, **k: {"series": {"revenue": [{"t": "2026-11-30", "v": 14.1e9}], "diluted_eps": [{"t": "2026-11-30", "v": 1.50}]}})

    calls = {"n": 0}
    def fake_chat(messages, **kw):
        calls["n"] += 1
        return {
            "headline": "Oracle beat EPS by $0.02 but missed revenue slightly despite raising Q3 growth guide.",
            "summary": "EPS of $1.50 topped the $1.48 estimate while revenue of $14.1B edged under $14.2B.",
            "results_vs_expectations": {"eps_verdict": "Beat", "revenue_verdict": "Missed", "detail": "EPS beat; rev slight miss."},
            "guidance": {
                "direction": "Raised",
                "summary": "Raised Q3 revenue growth outlook to 11%–13%.",
                "quote": "For Q3, management now expects total revenue growth of 11% to 13%",
            },
            "drivers": [{"topic": "Cloud growth", "detail": "Cloud infrastructure rose 52% YoY.", "source_ids": ["F1", "H1"]}],
            "why_moved": "Stocks priced for perfection often pull back when top-line revenue misses even slightly.",
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_chat)

    r1 = earnings_reaction.generate_reaction("ORCL", uid, report_date="2026-12-09", move_pct=-6.2)
    assert calls["n"] == 1 and r1["cached"] is False
    assert r1["results_vs_expectations"]["eps_verdict"] == "Beat"
    assert r1["guidance"]["direction"] == "Raised"
    assert r1["guidance"]["quote"] == "For Q3, management now expects total revenue growth of 11% to 13%"

    r2 = earnings_reaction.generate_reaction("ORCL", uid, report_date="2026-12-09", move_pct=-6.2)
    assert calls["n"] == 1 and r2["cached"] is True

    # Fabricated quote must be stripped
    monkeypatch.setattr(ai_client, "chat_json", lambda messages, **kw: {
        "headline": "Test", "summary": "Summary.",
        "results_vs_expectations": {"eps_verdict": "Beat", "revenue_verdict": "Uncompared", "detail": ""},
        "guidance": {"direction": "Cut", "summary": "Cut.", "quote": "We will cut revenue by 90%"},
        "drivers": [{"topic": "Rev", "detail": "Detail.", "source_ids": ["F1"]}],
        "why_moved": "Sold off.",
    })
    r3 = earnings_reaction.generate_reaction("ORCL", uid, report_date="2026-12-09", force=True)
    assert r3["guidance"]["quote"] == ""

    from alphadesk.app.dashboard import app
    c = TestClient(app)
    assert c.get("/api/earnings/reaction/ORCL").status_code == 200
    assert c.get("/api/earnings/reaction/ORCL").json()["brief"]["symbol"] == "ORCL"


def test_week_ahead_generates_chronological_brief_and_caches(tmp_path, monkeypatch):
    uid = _setup(tmp_path, monkeypatch)
    from alphadesk import ai_client

    monkeypatch.setattr("alphadesk.ingest.economic.calendar", lambda lo, hi: {
        "rows": [{"date": "2026-12-16", "country": "US", "impact": "High", "event": "FOMC Rate Decision", "estimate": "4.25%", "previous": "4.50%"}],
    })
    monkeypatch.setattr("alphadesk.ingest.movers._treasury", lambda: {
        "tabs": [{"rows": [{"symbol": "US10Y", "display": "10Y", "price": 4.28}]}],
    })
    monkeypatch.setattr("alphadesk.ingest.earnings_calendar.hybrid_week", lambda lo: {
        "days": [{"date": "2026-12-17", "rows": [
            {"symbol": "MU", "company_name": "Micron", "report_date": "2026-12-17", "session": "AMC",
             "eps_estimate": 39.39, "revenue_estimate": 63.85e9, "market_cap": 950e9},
        ]}],
    })
    monkeypatch.setattr("alphadesk.ingest.corporate_calendars.ipos", lambda lo, hi: {"rows": []})
    monkeypatch.setattr("alphadesk.ingest.corporate_calendars.splits", lambda lo, hi: {"rows": []})

    calls = {"n": 0}
    def fake_chat(messages, **kw):
        calls["n"] += 1
        return {
            "headline": "FOMC rate decision and Micron earnings anchor the Dec 14–18 week.",
            "overview": "Investors watch Wednesday's FOMC decision alongside 10Y yields at 4.28% and Micron's Thursday print.",
            "events": [
                {"when": "Wed Dec 16", "category": "Macro", "title": "FOMC rate decision",
                 "why_it_matters": "Consensus expects a 25 bps cut to 4.25%.", "source_ids": ["E1", "Y1"]},
                {"when": "Thu Dec 17 · AMC", "category": "Earnings", "title": "Micron Q1 earnings",
                 "why_it_matters": "Consensus sits at $39.39 EPS on $63.85B revenue.", "source_ids": ["R1"]},
            ],
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_chat)

    w1 = week_ahead.generate_week_ahead(uid, start="2026-12-14")
    assert calls["n"] == 1 and w1["cached"] is False and len(w1["events"]) == 2
    w2 = week_ahead.generate_week_ahead(uid, start="2026-12-14")
    assert calls["n"] == 1 and w2["cached"] is True

    from alphadesk.app.dashboard import app
    c = TestClient(app)
    resp = c.get("/api/calendars/week-ahead?start=2026-12-14")
    assert resp.status_code == 200 and resp.json()["brief"]["start"] == "2026-12-14"
