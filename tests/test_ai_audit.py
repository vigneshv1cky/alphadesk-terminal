"""Tests for the 2-layer AI Verifier & Persistent Audit Log (ai_audit.py,
ai_audit_log table, per-account cleanup, and GET /api/ai/audit)."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from alphadesk.ingest import ai_audit


def test_deterministic_checks_catch_advice_missed_filing_quote_spam_and_ungrounded_numbers():
    src = (
        "[P1] PRICE & VOLUME CONTEXT: day-by-day sessions: Dec 15 +59.0% (111.2x vol).\n"
        "[F1] FRESH (<24h) SEC FILING (Dec 14 · 4:28 PM ET): Form 8-K, items: 3.01\n"
        "    Excerpt: Nasdaq granted continued listing until March 15, 2027.\n"
    )
    bad = {
        "has_catalyst": True,
        "summary": "No fresh SEC filing appeared today. Investors should buy now as shares jumped 142.5% on a $99.9 million contract.",
        "timing": "",
        "bullets": [{"text": "Shares jumped 142.5%.", "source_ids": ["F1"]}],
        "sources": [{"id": "N1", "kind": "news", "label": "MarketWatch",
                     "title": "Creative Global Technology Holdings Ltd. Cl A",
                     "url": "https://www.marketwatch.com/investing/stock/cgtl"}],
        "news_count": 1,
        "filing_count": 1,
    }
    issues = ai_audit.deterministic_checks("why_moving", "KYNB", bad, src)
    cats = {i["category"] for i in issues}
    assert "advice_leak" in cats
    assert "missed_catalyst" in cats
    assert "quote_spam" in cats
    assert "ungrounded_number" in cats
    assert "missing_timing" in cats

    # Clean, faithful brief produces zero issues
    good = {
        "has_catalyst": True,
        "summary": "Nasdaq granted continued listing until March 15, 2027; shares rose 59.0% on Dec 15.",
        "timing": "Filing: Dec 14 · 4:28 PM ET · Move: +59.0% Dec 15.",
        "bullets": [{"text": "Extension until March 15, 2027.", "source_ids": ["F1"]}],
        "sources": [{"id": "F1", "kind": "filing", "label": "Form 8-K", "title": "Form 8-K", "url": "https://sec.gov/1"}],
        "news_count": 0,
        "filing_count": 1,
    }
    assert ai_audit.deterministic_checks("why_moving", "KYNB", good, src) == []

    # Faithfully quoting an analyst headline ("Buy rating" / "Strong Sell"
    # present in source_text) must NOT trigger a false advice_leak fail.
    analyst_src = "Observed move today: UP +16.9%\n[N1] NEWS (Dec 16, Benzinga): H.C. Wainwright reiterated a Buy rating on KYTX."
    quoted_ok = {
        "has_catalyst": True,
        "summary": "H.C. Wainwright reiterated a Buy rating on KYTX.",
        "timing": "News: Dec 16 · Move: +16.9%.",
        "bullets": [{"text": "Analyst reiterated Buy rating.", "source_ids": ["N1"]}],
        "sources": [{"id": "N1", "kind": "news", "label": "Benzinga", "title": "H.C. Wainwright reiterated a Buy rating", "url": "https://ex.com/1"}],
        "news_count": 1,
        "filing_count": 0,
    }
    assert ai_audit.deterministic_checks("why_moving", "KYTX", quoted_ok, analyst_src) == []

    # Paraphrased analyst initiation ("initiated at Buy" -> "initiated with a
    # Buy rating") must NOT false-positive as advice_leak (caught on SABS/ZS).
    para_src = "[N1] FRESH NEWS: Piper Sandler Initiates Coverage on ZS at Buy, Announces $240 Price Target"
    para_ok = {
        "has_catalyst": True,
        "summary": "Piper Sandler initiated coverage of ZS with a Buy rating and a $240 price target.",
        "timing": "News: Dec 18 · 8:00 AM ET",
        "bullets": [{"text": "Analyst initiated at Buy with $240 target.", "source_ids": ["N1"]}],
        "sources": [], "news_count": 1, "filing_count": 0,
    }
    assert "advice_leak" not in {i["category"] for i in ai_audit.deterministic_checks("why_moving", "ZS", para_ok, para_src)}

    # Unattributed rating with no rating in sources STILL flags advice_leak!
    unattr = {
        "has_catalyst": True,
        "summary": "Strong revenue growth gives ACME a Buy rating for long-term upside.",
        "timing": "News: Dec 18",
        "bullets": [{"text": "Revenue rose 20%.", "source_ids": ["N1"]}],
        "sources": [], "news_count": 1, "filing_count": 0,
    }
    assert "advice_leak" in {i["category"] for i in ai_audit.deterministic_checks("why_moving", "ACME", unattr, "[N1] Revenue rose 20%.")}


def test_cross_model_auditor_logs_verdicts_and_serves_api(store, monkeypatch):
    monkeypatch.setenv("ALPHADESK_AUTH", "off")
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "test-key")
    monkeypatch.delenv("ALPHADESK_AI_AUDIT", raising=False)

    ai_audit.reset_state()
    from alphadesk import ai_client
    uid = store.ensure_local_user()

    # Independent auditor must differ from writer
    assert ai_audit.pick_auditor_model(ai_client.chat_model()) == ai_client.deep_model()
    assert ai_audit.pick_auditor_model(ai_client.deep_model()) == ai_client.chat_model()

    seen_model: list[str] = []
    def fake_chat(messages, **kw):
        seen_model.append(kw.get("model") or "")
        return {
            "verdict": "fail",
            "issues": [{"severity": "high", "category": "factual_error",
                        "detail": "Brief claimed +31% when Dec 15 actually rose +59.0%."}],
        }
    monkeypatch.setattr(ai_client, "chat_json", fake_chat)

    ai_audit.schedule_audit(
        uid, "why_moving", "KYNB", ai_client.chat_model(),
        {"summary": "KYNB rose 31%.", "timing": "Dec 15", "bullets": [], "sources": [], "news_count": 0, "filing_count": 1},
        "[P1] Dec 15 +59.0%",
        allow_in_pytest=True,
    )
    for _ in range(50):
        rep = store.list_ai_audits(uid)
        if rep["counts"]["total"] >= 1:
            break
        time.sleep(0.02)

    assert seen_model == [ai_client.deep_model()]
    rep = store.list_ai_audits(uid)
    assert rep["counts"]["fail"] == 1
    assert rep["rows"][0]["auditor_model"] == ai_client.deep_model()
    assert any(i["category"] == "factual_error" for i in rep["rows"][0]["issues"])

    from alphadesk.app.dashboard import app
    c = TestClient(app)
    r = c.get("/api/ai/audit?verdict=fail")
    assert r.status_code == 200 and r.json()["counts"]["fail"] == 1
    assert r.json()["rows"][0]["symbol"] == "KYNB"
    ai_audit.reset_state()
