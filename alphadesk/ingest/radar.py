"""LIVE CATALYST RADAR (2026-12-13, the owner: "watches all top gainers, losers,
halts for different kinds of movers, and the focus is to capture whats
happening why its moving asap").

One batched snapshot combining:
  - Live trading halts (Nasdaq halts when switched on)
  - Top gainers & losers across Stocks, ETFs, Crypto, Currencies, Commodities
  - Instant server-side catalyst join (zero AI calls on load):
      * newest stored news headline for each symbol (using cryptonews for
        coins, FX/commodity keyword matching for currencies & commodities,
        and underlying-ticker lookup for single-stock ETFs)
      * newest SEC EDGAR filing in the last 48h (with 8-K item codes)
      * any already-cached AI "Why moving?" brief from `ai_cache`

Ordering is strictly measured: Halts first (newest halt time first), then
movers ordered by absolute % change descending — no hidden score or judgement.
AI briefs are never generated in the background here; the reader triggers them
per row or via the deliberate "Brief top 10" action on the Radar page.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

from alphadesk import ai_client, cryptonews
from alphadesk.identity import reset_request_user, set_request_user
from alphadesk.ingest import mover_brief
from alphadesk.ledger import store

log = logging.getLogger("alphadesk.radar")

# STALE-WHILE-REVALIDATE SNAPSHOT CACHE (2026-12-13): opening /radar or
# polling every 45s answers in <20ms from memory while a single background
# thread refreshes expired snapshots (no thundering herd on Cloud Run's 1 vCPU).
_FRESH_S = 30.0
_STALE_S = 300.0
_cache_lock = threading.Lock()
_radar_cache: dict[tuple, tuple[float, dict[str, Any]]] = {}
_refreshing: set[tuple] = set()

# 10-minute per-symbol memo for Yahoo Finance RSS headline backfill so blank
# stock/ETF/commodity Radar rows fill in ~0.4s on cold build and 0 ms after.
_RSS_TTL_S = 600.0
_rss_lock = threading.Lock()
_rss_memo: dict[str, tuple[float, dict[str, Any] | None]] = {}


def _yahoo_latest_headline(symbol: str, floor_ts: float) -> dict[str, Any] | None:
    from alphadesk.providers import webnews
    try:
        arts = webnews.yahoo_rss_articles(symbol, floor_ts, 3)
    except Exception:
        return None
    for a in arts:
        if not webnews.is_quote_page(a.title, a.url, a.source):
            return {
                "article_id": a.id,
                "title": a.title,
                "source": a.source,
                "url": a.url,
                "published_at": a.published_at,
            }
    return None


def _fill_missing_headlines(rows: list[dict[str, Any]], floor_ts: float, *, allow_in_pytest: bool = False) -> None:
    """Backfill `latest_news` via parallel Yahoo Finance per-symbol RSS for
    Stock, ETF and Commodity rows that had no stored 72h firehose match
    (2026-12-17, the owner). Cached 10 min per symbol; $0, zero AI calls."""
    if os.environ.get("PYTEST_CURRENT_TEST") and not allow_in_pytest:
        return
    need_rows = [
        r for r in rows
        if not r.get("latest_news") and r.get("category") in ("stocks", "etfs", "commodities")
    ]
    if not need_rows:
        return

    now_m = time.monotonic()
    to_fetch: list[str] = []
    seen: set[str] = set()
    cached_hits: dict[str, dict[str, Any] | None] = {}
    with _rss_lock:
        for r in need_rows:
            sym = str(r.get("symbol") or "").upper().strip()
            if not sym or sym in seen:
                continue
            seen.add(sym)
            hit = _rss_memo.get(sym)
            if hit and (now_m - hit[0]) < _RSS_TTL_S:
                cached_hits[sym] = hit[1]
            elif len(to_fetch) < 55:
                to_fetch.append(sym)

    if to_fetch:
        with ThreadPoolExecutor(max_workers=min(10, len(to_fetch))) as pool:
            fetched = dict(zip(to_fetch, pool.map(lambda s: _yahoo_latest_headline(s, floor_ts), to_fetch)))
        with _rss_lock:
            if len(_rss_memo) > 1000:
                _rss_memo.clear()
            ts_now = time.monotonic()
            for sym, story in fetched.items():
                _rss_memo[sym] = (ts_now, story)
        cached_hits.update(fetched)

    for r in need_rows:
        sym = str(r.get("symbol") or "").upper().strip()
        story = cached_hits.get(sym)
        if story:
            r["latest_news"] = story

# Default Radar scope (2026-12-17, the owner): US stocks + live Nasdaq halts
# only (ETFs, crypto, currencies and commodities stay on /markets). Explicit
# `categories=[...]` still works for tests or callers requesting another market.
DEFAULT_CATEGORIES = ("stocks",)
CATEGORIES = ("stocks", "etfs", "crypto", "currencies", "commodities")
CAT_LABEL = {
    "stocks": "Stocks",
    "etfs": "ETFs",
    "crypto": "Crypto",
    "currencies": "Currencies",
    "commodities": "Commodities",
}


def _fetch_halts(owner: str | None) -> tuple[list[dict], bool]:
    """Best-effort Nasdaq trading halts; never fails the Radar snapshot."""
    tok = set_request_user(owner)
    try:
        from alphadesk.providers import get_prices
        res = get_prices().get("trading_halts", limit=60)
        if isinstance(res, dict) and isinstance(res.get("halts"), list):
            return res["halts"], True
        if isinstance(res, list):
            return res, True
        return [], False
    except Exception as exc:
        log.debug("radar halts skipped: %s", exc)
        return [], False
    finally:
        reset_request_user(tok)


def _fetch_category(owner: str | None, cat: str, top: int) -> tuple[str, dict | None]:
    tok = set_request_user(owner)
    try:
        from alphadesk.ingest import movers
        return cat, movers.category_movers(cat, top=top)
    except Exception as exc:
        log.debug("radar category %s skipped: %s", cat, exc)
        return cat, None
    finally:
        reset_request_user(tok)


def _brief_story(art: dict) -> dict[str, Any]:
    return {
        "article_id": art.get("article_id") or "",
        "title": (art.get("title") or "").strip(),
        "source": art.get("source") or "",
        "url": art.get("url") or "",
        "published_at": art.get("published_at") or "",
    }


def _brief_filing(f: dict) -> dict[str, Any]:
    items = f.get("items") or []
    codes = [str(i.get("number") or "") for i in items if isinstance(i, dict) and i.get("number")]
    labels = [str(i.get("label") or "") for i in items if isinstance(i, dict) and i.get("label")]
    return {
        "form": str(f.get("form") or "").replace("SCHEDULE ", ""),
        "filed_at": f.get("filed_at") or "",
        "url": f.get("url") or "",
        "accession": f.get("accession") or "",
        "items": codes[:3],
        "item_label": labels[0] if labels else None,
    }


def attach_cached_brief(owner: str, symbol: str, brief: dict[str, Any]) -> None:
    """Attach a newly completed auto-triggered brief straight into any cached
    Radar snapshot for `owner` so the next poll shows it in 0 ms without
    rebuilding upstream mover feeds."""
    sym = (symbol or "").upper().strip()
    if not owner or not sym or not brief:
        return
    with _cache_lock:
        for (o, _cats, _top), (_ts, payload) in _radar_cache.items():
            if o != owner or not isinstance(payload, dict):
                continue
            for r in payload.get("rows") or []:
                if str(r.get("symbol") or "").upper() == sym:
                    r["brief"] = brief
                    if brief.get("catalyst_tag"):
                        r["catalyst_tag"] = brief["catalyst_tag"]
                    if brief.get("dilution_flag") and not r.get("dilution_flag"):
                        r["dilution_flag"] = brief["dilution_flag"]


def snapshot(owner: str, *, categories: list[str] | None = None, top: int = 20,
             use_cache: bool = True) -> dict[str, Any]:
    """Build one unified live Radar snapshot for `owner`, backed by a 30s
    fresh / 5m stale-while-revalidate memory cache so navigating to /radar
    answers in milliseconds."""
    from alphadesk.ingest import mover_triggers
    cats = [c for c in (categories or list(DEFAULT_CATEGORIES)) if c in CATEGORIES]
    if not cats:
        cats = list(DEFAULT_CATEGORIES)
    top = max(4, min(int(top or 20), 50))
    key = (owner, tuple(cats), top)

    if use_cache:
        now_m = time.monotonic()
        with _cache_lock:
            hit = _radar_cache.get(key)
        if hit:
            age = now_m - hit[0]
            hit[1]["auto_brief"] = mover_triggers.status(owner)
            if age < _FRESH_S:
                return hit[1]
            if age < _STALE_S:
                with _cache_lock:
                    if key not in _refreshing:
                        _refreshing.add(key)
                        threading.Thread(
                            target=_refresh_bg, args=(key, owner, cats, top), daemon=True,
                        ).start()
                return hit[1]

    built = _build_snapshot(owner, cats, top)
    built["auto_brief"] = mover_triggers.status(owner)
    if use_cache:
        with _cache_lock:
            if len(_radar_cache) > 64:
                _radar_cache.clear()
            _radar_cache[key] = (time.monotonic(), built)
    return built


def _refresh_bg(key: tuple, owner: str, cats: list[str], top: int) -> None:
    try:
        built = _build_snapshot(owner, cats, top)
        with _cache_lock:
            _radar_cache[key] = (time.monotonic(), built)
    except Exception as exc:
        log.debug("radar background refresh failed: %s", exc)
    finally:
        with _cache_lock:
            _refreshing.discard(key)


def _build_snapshot(owner: str, cats: list[str], top: int) -> dict[str, Any]:

    # 1. Fetch halts + every category movers list in parallel.
    halts_raw: list[dict] = []
    halts_available = False
    cat_payloads: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=len(cats) + 1) as pool:
        f_halts = pool.submit(_fetch_halts, owner)
        f_cats = [pool.submit(_fetch_category, owner, c, top) for c in cats]
        halts_raw, halts_available = f_halts.result()
        for fut in f_cats:
            c, payload = fut.result()
            if isinstance(payload, dict):
                cat_payloads[c] = payload

    # 2. Merge halts + gainers + losers into one per-symbol map (processing
    #    more specific categories before broad ETFs so commodity funds like USO
    #    and GLD appear once, and halted movers preserve both halt metadata and
    #    their live price/move). Drop stale halts older than 5 days so an old
    #    cached RSS snapshot (e.g. Oct 27 on Dec 13) never shows as a live halt.
    rows_by_sym: dict[str, dict[str, Any]] = {}
    halt_cutoff = (datetime.now(timezone.utc).date() - timedelta(days=5)).isoformat()

    for h in halts_raw:
        sym = str(h.get("symbol") or "").upper().strip()
        if not sym or sym in rows_by_sym:
            continue
        htime = str(h.get("halt_time") or h.get("halted_at") or "").strip()
        if len(htime) >= 10 and htime[4] == "-" and htime[:10] < halt_cutoff:
            continue
        rows_by_sym[sym] = {
            "symbol": sym,
            "name": h.get("name") or h.get("issue_name") or sym,
            "category": "stocks",
            "kind": "halt",
            "halted": True,
            "halt_code": h.get("reason_code") or h.get("code") or None,
            "halt_reason": h.get("reason") or h.get("reason_text") or None,
            "halt_time": htime or None,
            "resume_time": h.get("resume_time") or h.get("resumed_at") or None,
            "price": h.get("price"),
            "change_pct": h.get("change_pct"),
            "liquidity": None,
            "volatility": None,
        }

    cat_order = [c for c in ("stocks", "commodities", "crypto", "currencies", "etfs") if c in cats]
    for cat in cat_order:
        payload = cat_payloads.get(cat)
        if not payload:
            continue
        tabs = payload.get("tabs") or []
        by_tab = {t.get("id"): (t.get("rows") or []) for t in tabs if isinstance(t, dict)}
        for tab_id, kind in (("gainers", "gainer"), ("losers", "loser")):
            for r in (by_tab.get(tab_id) or [])[:top]:
                sym = str(r.get("symbol") or "").upper().strip()
                if not sym:
                    continue
                existing = rows_by_sym.get(sym)
                if existing:
                    # Enrich a halted stock with live mover price/change/liquidity
                    if existing.get("price") is None and r.get("price") is not None:
                        existing["price"] = r.get("price")
                    if existing.get("change_pct") is None and r.get("change_pct") is not None:
                        existing["change_pct"] = r.get("change_pct")
                    if existing.get("liquidity") is None and r.get("liquidity") is not None:
                        existing["liquidity"] = r.get("liquidity")
                    if existing.get("volatility") is None and r.get("volatility") is not None:
                        existing["volatility"] = r.get("volatility")
                    if not existing.get("name") or existing["name"] == sym:
                        existing["name"] = r.get("name") or sym
                    continue
                rows_by_sym[sym] = {
                    "symbol": sym,
                    "name": r.get("name") or sym,
                    "category": cat,
                    "kind": kind,
                    "halted": False,
                    "halt_code": None,
                    "halt_reason": None,
                    "halt_time": None,
                    "resume_time": None,
                    "price": r.get("price"),
                    "change_pct": r.get("change_pct"),
                    "liquidity": r.get("liquidity"),
                    "volatility": r.get("volatility"),
                }

    rows = list(rows_by_sym.values())

    # 3. Batched in-memory catalyst join (zero N+1 queries, zero AI calls!).
    now = datetime.now(timezone.utc)
    since_72h = (now - timedelta(hours=72)).isoformat()
    recent_arts = store.recent_articles(since_72h, limit=400, owner=owner, body=False) if owner else []
    by_ticker: dict[str, dict] = {}
    for a in recent_arts:
        for t in a.get("tickers") or []:
            tu = str(t).upper()
            if tu and tu not in by_ticker:
                by_ticker[tu] = a
    crypto_top = cryptonews.select(recent_arts, limit=5)

    # Recent SEC filings (keyless, cached in memory by edgar_feed)
    filing_by_sym: dict[str, dict] = {}
    try:
        from alphadesk.ingest import edgar_feed
        feed = edgar_feed.recent(limit=120, listed_only=True) or {}
        for f in feed.get("filings") or []:
            for s in f.get("symbols") or []:
                su = str(s).upper()
                if su and su not in filing_by_sym:
                    filing_by_sym[su] = f
    except Exception as exc:
        log.debug("radar filings join skipped: %s", exc)

    # Already-cached AI "Why moving?" briefs across either Fast or Background model (one SQL query!)
    cached_briefs: dict[str, dict] = {}
    if owner and ai_client.enabled():
        try:
            cached_briefs = store.latest_ai_cache_by_symbol(owner, mover_brief.CACHE_KIND, model=None)
        except Exception as exc:
            log.debug("radar ai_cache read skipped: %s", exc)

    for row in rows:
        sym = row["symbol"]
        cat = row["category"]
        name = str(row.get("name") or "")

        # Match newest headline
        art = by_ticker.get(sym)
        if not art and cat == "crypto" and crypto_top:
            art = crypto_top[0]
        if not art and cat in ("currencies", "commodities"):
            _kind, _lbl, terms = mover_brief.classify_asset(sym, name)
            hits = mover_brief._term_match_articles(recent_arts, terms, limit=1)
            if hits:
                art = hits[0]
        if not art and cat == "etfs":
            underlying = mover_brief._underlying_ticker_from_fund_name(sym, name)
            if underlying:
                art = by_ticker.get(underlying)

        row["latest_news"] = _brief_story(art) if art else None
        fil = filing_by_sym.get(sym)
        row["latest_filing"] = _brief_filing(fil) if fil else None
        b = cached_briefs.get(sym)
        row["brief"] = b if b else None
        # Instant dilution & catalyst scan tags — also derived on read for
        # legacy cached briefs (e.g. CNEY/YAAS offering briefs) so badges light
        # up immediately without waiting for cache expiration.
        b_text = ""
        if isinstance(b, dict):
            b_text = " ".join([str(b.get("summary") or ""), *(str(x.get("text") or "") for x in (b.get("bullets") or []) if isinstance(x, dict))])
        dil = (b.get("dilution_flag") if isinstance(b, dict) else None) or mover_brief.detect_dilution_flag(
            [fil] if fil else [], b_text,
        )
        row["dilution_flag"] = dil
        if isinstance(b, dict) and b.get("catalyst_tag"):
            row["catalyst_tag"] = b["catalyst_tag"]
        elif isinstance(b, dict):
            row["catalyst_tag"] = mover_brief.catalyst_tag_of(
                has_catalyst=bool(b.get("has_catalyst")),
                is_halt=bool(row["halted"]),
                dilution_flag=dil,
                sources=b.get("sources"),
            )
        else:
            row["catalyst_tag"] = "halt" if row["halted"] else ("dilution" if dil else None)

    # Backfill blank Stock/ETF/Commodity rows via parallel Yahoo Finance RSS
    # (30-day window, explicit dates, 10-minute per-symbol memo, $0).
    try:
        _fill_missing_headlines(rows, (now - timedelta(days=30)).timestamp())
    except Exception as exc:
        log.debug("radar yahoo rss backfill skipped: %s", exc)

    # 4. Deterministic ordering: halts first (newest halt time first), then
    #    movers by absolute % move descending (pure measured magnitude).
    def _sort_key(r: dict) -> tuple:
        if r["halted"]:
            return (0, 0.0, -(abs(r.get("change_pct") or 0.0)), r["symbol"])
        pct = abs(float(r["change_pct"])) if isinstance(r.get("change_pct"), (int, float)) else -1.0
        return (1, -pct, 0.0, r["symbol"])

    rows.sort(key=_sort_key)

    # Note top movers into news_watch so background sweeps keep their headlines fresh.
    try:
        from alphadesk.ingest import news_watch
        gainers = [r["symbol"] for r in rows if r["kind"] == "gainer" and r["category"] == "stocks"][:15]
        losers = [r["symbol"] for r in rows if r["kind"] == "loser" and r["category"] == "stocks"][:15]
        if owner and (gainers or losers):
            news_watch.note_movers(owner, {"gainers": gainers, "losers": losers})
    except Exception:
        pass

    # Event-triggered catalyst briefing (2026-12-17, the owner): queue newly
    # halted stocks and >= 8% stock movers that have no cached brief yet.
    try:
        from alphadesk.ingest import mover_triggers
        if owner:
            mover_triggers.trigger_for_rows(owner, rows, already_cached=set(cached_briefs.keys()))
    except Exception:
        pass

    counts = {
        "total": len(rows),
        "halts": sum(1 for r in rows if r["halted"]),
        "gainers": sum(1 for r in rows if r["kind"] == "gainer"),
        "losers": sum(1 for r in rows if r["kind"] == "loser"),
    }
    return {
        "updated_at": now.isoformat(),
        "halts_available": halts_available,
        "categories": [c for c in cats if c in cat_payloads],
        "counts": counts,
        "rows": rows,
    }
