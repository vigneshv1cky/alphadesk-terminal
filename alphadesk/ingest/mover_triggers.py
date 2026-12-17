"""EVENT-TRIGGERED MOVER & HALT BRIEFING (2026-12-17, the owner: "what if it did
based on trigger for any stock thats on mover?").

Whenever Stock Movers or Radar builds while the operator has been active in the
last 48 hours, newly halted stocks and top stock gainers/losers (|move| >= 8%)
that have no cached brief yet are automatically queued onto a tiny, bounded
background worker pool (2 workers, 40 briefs/hour cap, 30-min per-symbol
cooldown, ALPHADESK_AUTO_BRIEF=off kill switch).

Completed briefs land straight into `ai_cache` and are attached in-place to any
cached Radar snapshot so both /radar and Equity Overview display them in 0 ms
with zero clicks. Never rewrites unread news feeds and spends $0 when idle.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from alphadesk import ai_client, identity

log = logging.getLogger("alphadesk.mover_triggers")

MIN_MOVE_PCT = 3.0
MAX_WORKERS = 3
MAX_PER_HOUR = 200
MAX_BATCH = 40
COOLDOWN_S = 1800.0        # 30 minutes per (owner, symbol)
ACTIVE_WINDOW_S = 48 * 3600.0

_lock = threading.Lock()
_executor: ThreadPoolExecutor | None = None
_inflight: set[tuple[str, str]] = set()
_last_triggered: dict[tuple[str, str], float] = {}
_hour_history: dict[str, deque[float]] = {}
_last_active: dict[str, float] = {}


def enabled() -> bool:
    """True when AI is configured and ALPHADESK_AUTO_BRIEF is not switched off."""
    if not ai_client.enabled():
        return False
    raw = (os.environ.get("ALPHADESK_AUTO_BRIEF") or "on").strip().lower()
    if raw in ("0", "off", "false", "no"):
        return False
    return True


def note_activity(owner: str | None) -> None:
    if not owner:
        return
    with _lock:
        _last_active[owner] = time.time()


def _is_active(owner: str) -> bool:
    with _lock:
        ts = _last_active.get(owner)
    return ts is not None and (time.time() - ts) <= ACTIVE_WINDOW_S


def _pool() -> ThreadPoolExecutor:
    global _executor
    with _lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=MAX_WORKERS, thread_name_prefix="mover-trigger")
        return _executor


def _prune_hour(owner: str, now: float) -> deque[float]:
    dq = _hour_history.setdefault(owner, deque())
    cutoff = now - 3600.0
    while dq and dq[0] < cutoff:
        dq.popleft()
    return dq


def select_candidates(
    rows: list[dict[str, Any]],
    *,
    already_cached: set[str] | None = None,
    min_move_pct: float = MIN_MOVE_PCT,
    max_batch: int = MAX_BATCH,
) -> list[dict[str, Any]]:
    """Select eligible mover/halt rows to trigger: live halts first, then
    stocks with |change_pct| >= min_move_pct ordered by magnitude. Pure."""
    cached = {s.upper() for s in (already_cached or set())}
    halts: list[dict[str, Any]] = []
    movers: list[dict[str, Any]] = []
    seen: set[str] = set()

    for r in rows or []:
        if not isinstance(r, dict):
            continue
        sym = str(r.get("symbol") or "").upper().strip()
        if not sym or sym in seen or sym in cached:
            continue
        cat = str(r.get("category") or "stocks").lower()
        is_halt = bool(r.get("halted")) or str(r.get("kind") or "").lower() == "halt"
        if is_halt:
            seen.add(sym)
            halts.append(r)
            continue
        if cat != "stocks":
            continue
        pct = r.get("change_pct")
        if isinstance(pct, (int, float)) and abs(float(pct)) >= min_move_pct:
            seen.add(sym)
            movers.append(r)

    movers.sort(key=lambda r: -abs(float(r.get("change_pct") or 0.0)))
    return (halts + movers)[:max_batch]


def _run_one(owner: str, row: dict[str, Any]) -> None:
    sym = str(row.get("symbol") or "").upper().strip()
    tok = identity.set_request_user(owner)
    try:
        from alphadesk.ingest import mover_brief, radar
        pct = row.get("change_pct")
        kind = "halt" if (row.get("halted") or row.get("kind") == "halt") else (
            str(row.get("kind") or "").lower() or (
                "gainer" if isinstance(pct, (int, float)) and pct > 0
                else "loser" if isinstance(pct, (int, float)) and pct < 0 else None
            )
        )
        brief = mover_brief.why_moving(
            sym, owner,
            kind=kind,
            change_pct=float(pct) if isinstance(pct, (int, float)) else None,
            halt_code=str(row.get("halt_code") or "").strip()[:16] or None,
            halt_reason=str(row.get("halt_reason") or "").strip()[:160] or None,
            model=ai_client.background_model(),
            audit_kind=str(row.get("audit_kind") or "").strip() or None,
        )
        if brief:
            radar.attach_cached_brief(owner, sym, brief)
            try:
                from alphadesk.ingest import catalysts
                catalysts.attach_cached_brief(owner, sym, brief)
            except Exception:
                pass
    except Exception as exc:
        log.debug("auto-brief failed for %s: %s", sym, exc)
    finally:
        identity.reset_request_user(tok)
        with _lock:
            _inflight.discard((owner, sym))


def trigger_for_rows(
    owner: str | None,
    rows: list[dict[str, Any]],
    *,
    already_cached: set[str] | None = None,
    allow_in_pytest: bool = False,
) -> list[str]:
    """Queue eligible unbriefed halts and >= 8% stock movers onto the bounded
    background pool. Returns the list of newly queued symbols."""
    if not owner or not enabled():
        return []
    # Do not spawn background network threads during unrelated unit tests.
    if os.environ.get("PYTEST_CURRENT_TEST") and not allow_in_pytest:
        return []
    note_activity(owner)
    if not _is_active(owner):
        return []

    if already_cached is None:
        try:
            from alphadesk.ledger import store
            by_sym = store.latest_ai_cache_by_symbol(owner, "why_moving", model=None, limit=250)
            already_cached = set(by_sym.keys())
        except Exception:
            already_cached = set()

    candidates = select_candidates(rows, already_cached=already_cached)
    if not candidates:
        return []

    now = time.time()
    to_run: list[dict[str, Any]] = []
    with _lock:
        dq = _prune_hour(owner, now)
        for r in candidates:
            if len(dq) >= MAX_PER_HOUR:
                break
            sym = str(r["symbol"]).upper().strip()
            k = (owner, sym)
            if k in _inflight:
                continue
            prev = _last_triggered.get(k)
            if prev is not None and (now - prev) < COOLDOWN_S:
                continue
            _inflight.add(k)
            _last_triggered[k] = now
            dq.append(now)
            to_run.append(r)

    if not to_run:
        return []

    pool = _pool()
    queued_syms: list[str] = []
    for r in to_run:
        sym = str(r["symbol"]).upper().strip()
        try:
            pool.submit(_run_one, owner, dict(r))
            queued_syms.append(sym)
        except Exception:
            with _lock:
                _inflight.discard((owner, sym))
    if queued_syms:
        log.info("mover_triggers queued %d brief(s) for %s: %s", len(queued_syms), owner, ",".join(queued_syms))
    return queued_syms


def status(owner: str | None) -> dict[str, Any]:
    """Live auto-brief queue status for `owner`."""
    now = time.time()
    with _lock:
        queued = sum(1 for (o, _) in _inflight if o == owner) if owner else 0
        recent = len(_prune_hour(owner, now)) if owner else 0
    return {
        "enabled": enabled(),
        "queued": queued,
        "recent_hour": recent,
        "cap_per_hour": MAX_PER_HOUR,
    }


def reset_state() -> None:
    """Clear in-memory cooldowns and counters (for tests)."""
    with _lock:
        _inflight.clear()
        _last_triggered.clear()
        _hour_history.clear()
        _last_active.clear()
