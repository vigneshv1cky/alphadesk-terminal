"""BREAKING CATALYSTS — EVENT-FIRST READ-ONLY FEED (/catalysts, 2026-12-17, the
owner: "a new view panel for this? no trading for now").

Flips Radar's mover-first view around: instead of waiting for a stock to jump
+40% before appearing, streams fresh material SEC EDGAR filings (8-K, 6-K,
424B5/S-3/S-1 offerings, RW withdrawals, Schedule 13D activist stakes),
breaking wire headlines (last 12h), and live Nasdaq halts strictly in reverse
chronological order (newest first, zero ranking/scoring), paired with each
stock's live quote, % move so far, `early_move` (< 5% move), deterministic
`dilution` flag, and any cached/auto-triggered factual AI summary.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

from alphadesk import ai_client, identity
from alphadesk.ingest import mover_brief, mover_triggers, radar
from alphadesk.ledger import store
from alphadesk.providers import webnews

log = logging.getLogger("alphadesk.catalysts")

_FRESH_S = 25.0
_STALE_S = 180.0
_cache_lock = threading.Lock()
_cache: dict[tuple[str, int], tuple[float, dict[str, Any]]] = {}
_refreshing: set[tuple[str, int]] = set()

_MATERIAL_FORMS = frozenset({
    "8-K", "8-K/A", "6-K", "6-K/A",
    "424B3", "424B4", "424B5",
    "S-3", "S-3/A", "S-3ASR", "F-3", "F-3/A", "F-3ASR",
    "S-1", "S-1/A", "F-1", "F-1/A",
    "RW", "25", "25-NSE",
    "SC 13D", "SC 13D/A", "SCHEDULE 13D", "SCHEDULE 13D/A",
})

_ITEM_TAG: dict[str, str] = {
    "1.01": "Material deal",
    "1.02": "Agreement ended",
    "2.01": "M&A / Asset deal",
    "2.02": "Earnings",
    "3.01": "Delisting / Notice",
    "3.02": "Unregistered shares",
    "5.02": "Leadership",
    "7.01": "Reg FD update",
    "8.01": "Corporate event",
}

_WIRE_SOURCES = frozenset({
    "pr newswire", "globenewswire", "business wire", "accesswire",
    "reuters", "dow jones", "dow jones newswires", "benzinga",
    "tradingview", "fiscal.ai", "yahoo finance", "seeking alpha",
    "marketwatch", "barron's", "finviz",
})


def classify_filing(f: dict[str, Any]) -> tuple[str, bool] | None:
    """Return `(tag, is_dilution)` for a material catalyst SEC filing, or None
    if the filing is routine/non-catalyst. Pure."""
    form = str(f.get("form") or "").upper().strip()
    if form not in _MATERIAL_FORMS:
        return None
    if form in mover_brief._DILUTION_FORMS:
        return (f"Offering · {form}", True)
    if "13D" in form:
        return ("Activist 13D", False)
    if form == "RW":
        return ("S-1 withdrawal", False)
    if form in ("25", "25-NSE"):
        return ("Delisting", False)
    items = [str(x).strip() for x in (f.get("items") or []) if str(x).strip()]
    for code in ("2.02", "1.01", "2.01", "3.01", "3.02", "5.02", "1.02", "7.01", "8.01"):
        if code in items:
            return (_ITEM_TAG[code], code == "3.02")
    if form.startswith("6-K"):
        return ("Form 6-K", False)
    if form.startswith("8-K"):
        return ("Form 8-K", False)
    return (form, False)


def _to_utc_iso(raw: str | None, *, naive_tz: str = "UTC") -> str:
    """Normalize an ISO timestamp (aware or naive in `naive_tz`) to UTC ISO so
    cross-source chronological sorting (SEC -05:00, Nasdaq naive ET, wire Z)
    compares true instants. Pure."""
    s = str(raw or "").strip()
    if not s:
        return ""
    try:
        from zoneinfo import ZoneInfo
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo(naive_tz))
        return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()
    except Exception:
        return s


def _norm_title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()[:64]


def _is_wire_story(a: dict[str, Any]) -> bool:
    """Keep focused single/few-company wire & financial stories; drop quote
    pages, non-English items, and broad multi-ticker roundups. Pure."""
    title = str(a.get("title") or "").strip()
    url = str(a.get("url") or "").strip()
    src = str(a.get("source") or "").strip()
    tickers = [str(t).upper().strip() for t in (a.get("tickers") or []) if str(t).strip()]
    if not title or not tickers or len(tickers) > 3:
        return False
    if webnews.is_quote_page(title, url, src):
        return False
    if not webnews.is_likely_english(title, str(a.get("summary") or ""), src):
        return False
    src_l = src.lower()
    if src_l and not any(w in src_l for w in _WIRE_SOURCES):
        # Allow unknown sources only if it looks like a real press wire or headline
        if len(title) < 24:
            return False
    return True


def _fetch_quotes_batch(owner: str | None, symbols: list[str]) -> dict[str, dict[str, Any]]:
    if not symbols:
        return {}
    tok = identity.set_request_user(owner)
    try:
        from alphadesk.providers import get_prices
        got = get_prices().ask("quotes", symbols[:80])
        return got if isinstance(got, dict) else {}
    except Exception as exc:
        log.debug("catalysts batch quotes unavailable: %s", exc)
        return {}
    finally:
        identity.reset_request_user(tok)


def _build_feed(owner: str | None, limit: int) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    since_12h = (now - timedelta(hours=12)).isoformat()
    since_48h = (now - timedelta(hours=48)).isoformat()

    def _get_filings():
        try:
            from alphadesk.ingest import edgar_feed
            return (edgar_feed.recent(limit=100, listed_only=True) or {}).get("filings") or []
        except Exception as exc:
            log.debug("catalysts edgar_feed skipped: %s", exc)
            return []

    def _get_news():
        if not owner:
            return []
        try:
            return store.recent_articles(since_12h, limit=300, owner=owner, body=False) or []
        except Exception as exc:
            log.debug("catalysts news read skipped: %s", exc)
            return []

    with ThreadPoolExecutor(max_workers=3) as pool:
        f_fil = pool.submit(_get_filings)
        f_news = pool.submit(_get_news)
        f_halts = pool.submit(radar._fetch_halts, owner)

        raw_filings = f_fil.result() or []
        raw_news = f_news.result() or []
        raw_halts, halts_available = f_halts.result()

    # Cached AI briefs across both Fast and Background models (one SQL read)
    cached_briefs: dict[str, dict[str, Any]] = {}
    if owner and ai_client.enabled():
        try:
            cached_briefs = store.latest_ai_cache_by_symbol(owner, mover_brief.CACHE_KIND, model=None, limit=300)
        except Exception:
            cached_briefs = {}

    events: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()

    # 1. Live Nasdaq halts (today's halts only; naive `halted_at` is ET)
    from alphadesk.providers.alpaca import common_stock_symbol
    for h in raw_halts:
        if not h.get("today"):
            continue
        sym = str(h.get("symbol") or "").upper().strip()
        if not sym or not common_stock_symbol(sym):
            continue
        code = str(h.get("reason_code") or "").strip()
        reason = str(h.get("reason") or "").strip()
        at = _to_utc_iso(h.get("halted_at") or h.get("halt_at") or h.get("at"), naive_tz="America/New_York") or now.isoformat()
        k = (sym, f"halt:{code}:{at[:16]}")
        if k in seen_keys:
            continue
        seen_keys.add(k)
        events.append({
            "id": f"halt:{sym}:{at[:16]}",
            "symbol": sym,
            "name": str(h.get("name") or "").strip() or None,
            "event_kind": "halt",
            "tag": f"Halt · {code}" if code else "Halt",
            "dilution": False,
            "title": reason or (mover_brief.explain_halt(code, reason) or f"Trading halted ({code or 'exchange'})"),
            "source": "Nasdaq Halts",
            "url": "",
            "at": at,
            "form": None,
            "halt_code": code or None,
            "halt_reason": reason or None,
        })

    # 2. Fresh material SEC EDGAR filings (last 48h, normalized to UTC ISO)
    for f in raw_filings:
        at = _to_utc_iso(f.get("filed_at") or f.get("accepted_at") or f.get("updated"), naive_tz="America/New_York")
        if at and at < since_48h:
            continue
        classified = classify_filing(f)
        if classified is None:
            continue
        tag, is_dil = classified
        syms = [str(s).upper().strip() for s in (f.get("symbols") or []) if str(s).strip()]
        if not syms:
            continue
        sym = syms[0]
        acc = str(f.get("accession") or f.get("url") or "")
        k = (sym, f"fil:{acc}")
        if k in seen_keys:
            continue
        seen_keys.add(k)
        form = str(f.get("form") or "").upper().strip()
        labels = f.get("item_labels") or []
        items = [str(x) for x in (f.get("items") or []) if x]
        detail = labels[0] if labels else (f"Items {', '.join(items)}" if items else f"SEC Form {form}")
        events.append({
            "id": f"fil:{sym}:{acc[-12:] or len(events)}",
            "symbol": sym,
            "name": str(f.get("company") or "").strip() or None,
            "event_kind": "filing",
            "tag": tag,
            "dilution": is_dil,
            "title": f"Form {form} — {detail}",
            "source": "SEC EDGAR",
            "url": str(f.get("url") or ""),
            "at": at or now.isoformat(),
            "form": form,
            "halt_code": None,
            "halt_reason": None,
        })

    # 3. Fresh breaking wire headlines (last 12h, normalized to UTC ISO)
    from alphadesk.ingest import news as _news
    for a in raw_news:
        if not _is_wire_story(a):
            continue
        title = str(a.get("title") or "").strip()
        tickers = [str(t).upper().strip() for t in (a.get("tickers") or []) if str(t).strip()]
        # Pick the primary ticker that the headline actually names
        sym = next((t for t in tickers if _news._names_the_company(t, title)), None)
        if not sym:
            continue
        nk = _norm_title_key(title)
        k = (sym, f"wire:{nk}")
        if k in seen_keys:
            continue
        seen_keys.add(k)
        is_dil = bool(mover_brief._DILUTION_TEXT_RE.search(title))
        tag = "Dilution" if is_dil else (
            "Earnings" if any(w in title.lower() for w in ("earnings", "q1 ", "q2 ", "q3 ", "q4 ", "quarter results", "guidance"))
            else "Wire"
        )
        events.append({
            "id": f"wire:{sym}:{str(a.get('article_id') or len(events))[-12:]}",
            "symbol": sym,
            "name": None,
            "event_kind": "wire",
            "tag": tag,
            "dilution": is_dil,
            "title": title,
            "source": str(a.get("source") or "Wire"),
            "url": str(a.get("url") or ""),
            "at": _to_utc_iso(a.get("published_at")) or now.isoformat(),
            "form": None,
            "halt_code": None,
            "halt_reason": None,
        })

    # Strictly chronological newest-first (zero ranking/scoring)
    events.sort(key=lambda e: str(e.get("at") or ""), reverse=True)
    events = events[:limit]

    # Enrich with live quotes & company names in one batch call
    uniq_syms = list(dict.fromkeys(e["symbol"] for e in events))
    quotes = _fetch_quotes_batch(owner, uniq_syms)
    from alphadesk import config as _cfg

    for ev in events:
        sym = ev["symbol"]
        q = quotes.get(sym) or {}
        px = q.get("price")
        chg = q.get("change_pct")
        ev["price"] = float(px) if isinstance(px, (int, float)) else None
        ev["change_pct"] = round(float(chg), 2) if isinstance(chg, (int, float)) else None
        ev["volume"] = int(q["volume"]) if isinstance(q.get("volume"), (int, float)) else None
        ev["name"] = ev.get("name") or q.get("name") or _cfg.company_name(sym) or None
        ev["early_move"] = isinstance(chg, (int, float)) and abs(float(chg)) < 5.0

        b = cached_briefs.get(sym)
        ev["brief"] = b if isinstance(b, dict) else None
        if isinstance(b, dict) and not ev["dilution"]:
            b_dil = b.get("dilution_flag") or mover_brief.detect_dilution_flag([], str(b.get("summary") or ""))
            if b_dil and b_dil.get("present"):
                ev["dilution"] = True

    # Trigger background DeepSeek V4.1 Flash briefs for newest unbriefed
    # material SEC filings & halts (bounded by mover_triggers' 200/hr cap!).
    if owner and not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            trig_rows = [
                {
                    "symbol": e["symbol"],
                    "category": "stocks",
                    "kind": "halt" if e["event_kind"] == "halt" else (
                        "gainer" if (e.get("change_pct") or 0) >= 0 else "loser"
                    ),
                    # Pass >= MIN_MOVE_PCT for fresh filings/halts so mover_triggers
                    # queues newly landed 8-K/6-K/13D filings even before the stock moves!
                    "change_pct": e["change_pct"] if (e.get("change_pct") is not None and abs(e["change_pct"]) >= mover_triggers.MIN_MOVE_PCT) else (
                        mover_triggers.MIN_MOVE_PCT if e["event_kind"] in ("halt", "filing") else e.get("change_pct")
                    ),
                    "halted": e["event_kind"] == "halt",
                    "halt_code": e.get("halt_code"),
                    "halt_reason": e.get("halt_reason"),
                }
                for e in events[:12]
                if e["event_kind"] in ("halt", "filing") and not e.get("brief")
            ]
            if trig_rows:
                mover_triggers.trigger_for_rows(owner, trig_rows, already_cached=set(cached_briefs.keys()))
        except Exception:
            pass

    counts = {
        "total": len(events),
        "early": sum(1 for e in events if e.get("early_move")),
        "filings": sum(1 for e in events if e["event_kind"] == "filing"),
        "wire": sum(1 for e in events if e["event_kind"] == "wire"),
        "halts": sum(1 for e in events if e["event_kind"] == "halt"),
        "dilution": sum(1 for e in events if e.get("dilution")),
    }
    return {
        "updated_at": now.isoformat(),
        "halts_available": halts_available,
        "counts": counts,
        "rows": events,
        "auto_brief": mover_triggers.status(owner),
    }


def _refresh_bg(key: tuple[str, int], owner: str | None, limit: int) -> None:
    try:
        built = _build_feed(owner, limit)
        with _cache_lock:
            _cache[key] = (time.monotonic(), built)
    except Exception as exc:
        log.debug("catalysts bg refresh failed: %s", exc)
    finally:
        with _cache_lock:
            _refreshing.discard(key)


def feed(owner: str | None, *, limit: int = 80, use_cache: bool = True) -> dict[str, Any]:
    """Chronological Breaking Catalysts feed backed by a 25s fresh / 3m SWR cache."""
    lim = max(10, min(int(limit or 80), 150))
    key = (owner or "", lim)
    if use_cache:
        now_m = time.monotonic()
        with _cache_lock:
            hit = _cache.get(key)
        if hit:
            age = now_m - hit[0]
            hit[1]["auto_brief"] = mover_triggers.status(owner)
            if age < _FRESH_S:
                return hit[1]
            if age < _STALE_S:
                with _cache_lock:
                    if key not in _refreshing:
                        _refreshing.add(key)
                        threading.Thread(target=_refresh_bg, args=(key, owner, lim), daemon=True).start()
                return hit[1]

    built = _build_feed(owner, lim)
    if use_cache:
        with _cache_lock:
            if len(_cache) > 32:
                _cache.clear()
            _cache[key] = (time.monotonic(), built)
    return built
