"""Tests for event-triggered mover & halt catalyst briefing (mover_triggers.py,
radar.attach_cached_brief, and GET /api/symbol/{symbol}/why-moving)."""

from __future__ import annotations

import base64
import os
import time

from fastapi.testclient import TestClient

from alphadesk.ingest import mover_triggers as mt
from alphadesk.ingest import radar


def test_select_candidates_prioritizes_halts_and_large_stock_movers():
    rows = [
        {"symbol": "TINY", "category": "stocks", "kind": "gainer", "change_pct": 1.8, "halted": False},
        {"symbol": "ETF1", "category": "etfs", "kind": "gainer", "change_pct": 25.0, "halted": False},
        {"symbol": "MIDDN", "category": "stocks", "kind": "loser", "change_pct": -5.5, "halted": False},
        {"symbol": "BIGUP", "category": "stocks", "kind": "gainer", "change_pct": 18.5, "halted": False},
        {"symbol": "BIGDN", "category": "stocks", "kind": "loser", "change_pct": -32.0, "halted": False},
        {"symbol": "CACHED", "category": "stocks", "kind": "gainer", "change_pct": 90.0, "halted": False},
        {"symbol": "HALTED", "category": "stocks", "kind": "halt", "change_pct": 0.0, "halted": True},
    ]
    picked = mt.select_candidates(rows, already_cached={"CACHED"})
    assert [r["symbol"] for r in picked] == ["HALTED", "BIGDN", "BIGUP", "MIDDN"]


def test_trigger_for_rows_respects_kill_switch_cooldown_and_attaches_to_radar(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPHADESK_DATA", str(tmp_path))
    monkeypatch.setenv("ALPHADESK_VAULT_KEY", base64.b64encode(os.urandom(32)).decode())
    monkeypatch.setenv("ALPHADESK_AUTH", "off")
    monkeypatch.setenv("ALPHADESK_AI_API_KEY", "test-key")
    monkeypatch.delenv("ALPHADESK_AUTO_BRIEF", raising=False)

    mt.reset_state()
    from alphadesk import ai_client
    from alphadesk.ingest import mover_brief
    from alphadesk.ledger import store
    store.init()
    uid = store.ensure_local_user()

    # Kill switch off -> queues nothing
    monkeypatch.setenv("ALPHADESK_AUTO_BRIEF", "off")
    assert mt.enabled() is False
    assert mt.trigger_for_rows(uid, [{"symbol": "KYNB", "category": "stocks", "change_pct": 59.0}],
                               already_cached=set(), allow_in_pytest=True) == []
    monkeypatch.setenv("ALPHADESK_AUTO_BRIEF", "on")
    assert mt.enabled() is True

    # Seed a cached Radar snapshot to verify in-place brief attachment
    radar._radar_cache.clear()
    radar._radar_cache[(uid, ("stocks",), 20)] = (
        time.monotonic(),
        {"rows": [{"symbol": "KYNB", "category": "stocks", "kind": "gainer", "change_pct": 59.0, "brief": None}]},
    )

    called: list[str] = []
    def fake_why(sym, owner, **kw):
        called.append(sym)
        res = {"symbol": sym, "has_catalyst": True, "summary": "Nasdaq extension.", "timing": "Dec 15", "bullets": [], "sources": [], "news_count": 1, "filing_count": 1}
        store.set_ai_cache(owner, "why_moving", f"{sym}:test", ai_client.chat_model(), res)
        return res

    monkeypatch.setattr(mover_brief, "why_moving", fake_why)
    q1 = mt.trigger_for_rows(
        uid,
        [{"symbol": "KYNB", "category": "stocks", "kind": "gainer", "change_pct": 59.0}],
        already_cached=set(),
        allow_in_pytest=True,
    )
    assert q1 == ["KYNB"]
    # Second trigger immediately hits cooldown -> []
    q2 = mt.trigger_for_rows(
        uid,
        [{"symbol": "KYNB", "category": "stocks", "kind": "gainer", "change_pct": 59.0}],
        already_cached=set(),
        allow_in_pytest=True,
    )
    assert q2 == []

    # Wait briefly for the mock background worker to finish
    for _ in range(50):
        if mt.status(uid)["queued"] == 0 and called:
            break
        time.sleep(0.02)
    assert called == ["KYNB"]
    # Attached straight into cached Radar snapshot!
    snap_row = radar._radar_cache[(uid, ("stocks",), 20)][1]["rows"][0]
    assert snap_row["brief"]["summary"] == "Nasdaq extension."

    # Zero-AI GET /api/symbol/KYNB/why-moving returns the cached brief
    from alphadesk.app.dashboard import app
    c = TestClient(app)
    r = c.get("/api/symbol/KYNB/why-moving")
    assert r.status_code == 200 and r.json()["brief"]["summary"] == "Nasdaq extension."
    mt.reset_state()
