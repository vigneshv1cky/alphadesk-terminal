"""ON-DEMAND WEEK AHEAD MACRO & CATALYST BRIEF (/calendars, 2026-12-13, the
owner): pulls together this week's economic releases (CPI, FOMC, jobs, retail
sales), US Treasury yields, biggest upcoming earnings reporters (with Est EPS
& Est Rev), notable stock splits/IPOs, and recent macro headlines into a
chronological 5-bullet "What matters this week" brief on GPT-6 Luna.

Strictly on-demand, cached in `ai_cache`, citation-backed, zero trade advice.
"""

from __future__ import annotations

import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Any

from alphadesk import ai_client, identity
from alphadesk.config import now_et
from alphadesk.ledger import store

log = logging.getLogger("alphadesk.week_ahead")

CACHE_KIND = "week_ahead"

_SYSTEM = """You are a macro and markets-desk editor preparing a crisp "Week ahead" calendar briefing strictly from the provided economic calendar, Treasury yields, upcoming earnings schedule, corporate actions (IPOs/splits), and recent macro headlines.

Rules:
1. State factual scheduled events, consensus figures, yield levels, and why each item matters for markets. NEVER give buy/sell/hold advice or directional market predictions.
2. Every item in `events` MUST cite at least one real source ID from the provided list (e.g. "E1", "Y1", "C1", "N1"). Never invent dates, events, or figures.
3. Order `events` chronologically from earliest day to latest day in the week. Keep prose sharp in Standard Technical English.

Return a single JSON object with keys:
- `headline`: 1 crisp line (<= 110 chars) naming the week's biggest market-moving events.
- `overview`: 2 to 3 plain-English sentences connecting the macro backdrop (rates, economic releases) with the week's main earnings and corporate events.
- `events`: 4 to 6 objects `{"when": string (e.g. "Wed Dec 16 · 8:30 AM" or "Thu Dec 17 · AMC"), "category": "Macro" | "Rates" | "Earnings" | "Corporate", "title": string (3-7 words), "why_it_matters": string (1 crisp sentence), "source_ids": [string]}`.
"""


def _week_span(start: str | None) -> tuple[str, str]:
    anchor = date.fromisoformat(start[:10]) if start else now_et().date()
    # Monday..Sunday or anchor..anchor+6 so weekend runs look forward into next Mon-Fri!
    if anchor.weekday() >= 5:  # Sat/Sun -> look at the upcoming Monday..Friday
        mon = anchor + timedelta(days=(7 - anchor.weekday()))
    else:
        mon = anchor - timedelta(days=anchor.weekday())
    fri = mon + timedelta(days=4)
    return mon.isoformat(), fri.isoformat()


def cached_week_ahead(owner: str, start: str | None = None) -> dict[str, Any] | None:
    if not ai_client.enabled():
        return None
    lo, _hi = _week_span(start)
    key_prefix = f"WEEK_{lo}"
    by_key = store.latest_ai_cache_by_symbol(owner, CACHE_KIND, ai_client.chat_model(), limit=30)
    hit = by_key.get(key_prefix)
    return {**hit, "cached": True} if hit else None


def generate_week_ahead(owner: str, *, start: str | None = None, force: bool = False) -> dict[str, Any]:
    """Assemble economic calendar, Treasury yields, top upcoming earnings,
    notable IPOs/splits and macro headlines for the week, and generate a
    chronological cited brief."""
    if not ai_client.enabled():
        raise ai_client.AIError("AI week-ahead briefs are not configured on this server (set ALPHADESK_AI_API_KEY).")

    from alphadesk.ingest import corporate_calendars, earnings_calendar, economic, movers

    lo, hi = _week_span(start)
    today_str = now_et().date().isoformat()
    since_48h = (datetime.now(timezone.utc) - timedelta(hours=48)).isoformat()

    def _run_as_user(fn):
        tok = identity.set_request_user(owner)
        try:
            return fn()
        finally:
            identity.reset_request_user(tok)

    def _get_econ():
        try:
            return (economic.calendar(lo, hi) or {}).get("rows") or []
        except Exception:
            return []

    def _get_yields():
        try:
            return movers._treasury() or {}
        except Exception:
            return {}

    def _get_earnings():
        try:
            w = earnings_calendar.hybrid_week(lo) or {}
            out = []
            for d in w.get("days") or []:
                for r in d.get("rows") or []:
                    if lo <= str(r.get("report_date") or "")[:10] <= hi:
                        out.append(r)
            return out
        except Exception:
            return []

    def _get_ipos():
        try:
            return (corporate_calendars.ipos(lo, hi) or {}).get("rows") or []
        except Exception:
            return []

    def _get_splits():
        try:
            return (corporate_calendars.splits(lo, hi) or {}).get("rows") or []
        except Exception:
            return []

    with ThreadPoolExecutor(max_workers=5) as pool:
        f_econ = pool.submit(_run_as_user, _get_econ)
        f_y = pool.submit(_get_yields)
        f_earn = pool.submit(_run_as_user, _get_earnings)
        f_ipo = pool.submit(_run_as_user, _get_ipos)
        f_spl = pool.submit(_run_as_user, _get_splits)

        econ_rows = f_econ.result() or []
        yields_raw = f_y.result() or {}
        earn_rows = f_earn.result() or []
        ipo_rows = f_ipo.result() or []
        split_rows = f_spl.result() or []

    # Filter US / high-impact economic releases first
    def _econ_rank(r: dict) -> tuple:
        c = str(r.get("country") or "").upper()
        imp = str(r.get("impact") or "").lower()
        return (0 if c in ("US", "USA", "UNITED STATES") else 1,
                0 if "high" in imp else 1 if "med" in imp else 2,
                str(r.get("date") or r.get("at") or ""))
    econ_sorted = sorted([r for r in econ_rows if isinstance(r, dict)], key=_econ_rank)[:15]

    # Top upcoming earnings by liquidity / market cap
    earn_sorted = sorted(
        [r for r in earn_rows if isinstance(r, dict)],
        key=lambda r: (-(r.get("market_cap") or 0), -(r.get("liquidity") or 0), str(r.get("report_date") or "")),
    )[:12]

    # Recent macro news
    macro_words = ("fed", "fomc", "cpi", "inflation", "jobs", "payroll", "treasury", "yield", "tariff", "rate", "gdp", "recession", "oil", "economy")
    try:
        recent_all = store.recent_articles(owner, since=since_48h, limit=60, body=False) or []
    except Exception:
        recent_all = []
    macro_news = [
        a for a in recent_all
        if any(w in (a.get("title") or "").lower() for w in macro_words)
    ][:6]

    fp_parts = [
        "v1", lo, hi, today_str,
        str(len(econ_sorted)), str(len(earn_sorted)), str(len(ipo_rows)), str(len(split_rows)),
        *[str(r.get("symbol") or "") for r in earn_sorted[:6]],
    ]
    key_prefix = f"WEEK_{lo}"
    ref_key = f"{key_prefix}:{hashlib.sha256('|'.join(fp_parts).encode()).hexdigest()[:16]}"
    model = ai_client.chat_model()
    if not force:
        cached = store.get_ai_cache(owner, CACHE_KIND, ref_key, model)
        if cached:
            return {**cached, "cached": True}

    sources_map: dict[str, dict[str, Any]] = {}
    lines: list[str] = [f"Week window: {lo} to {hi} (today ET: {today_str})"]

    # Treasury yields
    y_rows = []
    for tab in (yields_raw.get("tabs") or []):
        for r in (tab.get("rows") or []):
            if r.get("symbol") in ("US2Y", "US10Y", "US30Y", "2Y", "10Y", "30Y") or "Year" in str(r.get("name") or ""):
                y_rows.append(r)
    if y_rows:
        y_bits = [f"{r.get('display') or r.get('symbol')}: {r.get('price'):.2f}%" for r in y_rows[:4] if isinstance(r.get("price"), (int, float))]
        if y_bits:
            y_desc = ", ".join(y_bits)
            sources_map["Y1"] = {"id": "Y1", "kind": "yields", "label": "US Treasury curve", "title": y_desc, "url": "", "at": today_str}
            lines.append(f"\n[Y1] US TREASURY YIELDS: {y_desc}")

    if econ_sorted:
        lines.append("\nECONOMIC RELEASES THIS WEEK:")
        for i, r in enumerate(econ_sorted[:12], 1):
            sid = f"E{i}"
            when = str(r.get("at") or r.get("date") or "")[:16]
            ev = str(r.get("event") or r.get("title") or "").strip()
            est = r.get("estimate")
            prev = r.get("previous")
            bits = f"{when} {r.get('country') or ''} {ev}" + (f" (est={est}, prev={prev})" if est is not None or prev is not None else "")
            sources_map[sid] = {"id": sid, "kind": "economic", "label": f"Econ {when[:10]}", "title": bits.strip(), "url": "", "at": when[:10]}
            lines.append(f"[{sid}] {bits.strip()}")

    if earn_sorted:
        lines.append("\nMAJOR EARNINGS THIS WEEK:")
        for i, r in enumerate(earn_sorted[:10], 1):
            sid = f"R{i}"
            sym = r.get("symbol") or ""
            day = str(r.get("report_date") or "")[:10]
            sess = r.get("session") or "TBA"
            est_eps = r.get("eps_estimate")
            est_rev = r.get("revenue_estimate")
            est_s = []
            if isinstance(est_eps, (int, float)):
                est_s.append(f"Est EPS ${est_eps:.2f}")
            if isinstance(est_rev, (int, float)):
                est_s.append(f"Est Rev ${est_rev / 1e9:.2f}B" if abs(est_rev) >= 1e9 else f"Est Rev ${est_rev / 1e6:.0f}M")
            desc = f"{sym} ({r.get('company_name') or sym}) on {day} {sess}" + (f" — {', '.join(est_s)}" if est_s else "")
            sources_map[sid] = {"id": sid, "kind": "earnings", "label": f"{sym} {day[5:]}", "title": desc, "url": "", "at": day}
            lines.append(f"[{sid}] {desc}")

    if ipo_rows or split_rows:
        c_bits = []
        for r in ipo_rows[:4]:
            c_bits.append(f"IPO {r.get('symbol') or ''} {r.get('company') or ''} ({r.get('date') or ''})")
        for r in split_rows[:4]:
            c_bits.append(f"Split {r.get('symbol') or ''} {r.get('ratio') or ''} ({r.get('date') or ''})")
        if c_bits:
            c_desc = "; ".join(c_bits)
            sources_map["C1"] = {"id": "C1", "kind": "corporate", "label": "IPOs & splits", "title": c_desc, "url": "", "at": lo}
            lines.append(f"\n[C1] CORPORATE ACTIONS: {c_desc}")

    if macro_news:
        lines.append("\nRECENT MACRO HEADLINES:")
        for i, a in enumerate(macro_news, 1):
            sid = f"N{i}"
            pub = (a.get("published_at") or "")[:16]
            sources_map[sid] = {
                "id": sid, "kind": "news", "label": str(a.get("source") or "News"),
                "title": (a.get("title") or "").strip(), "url": a.get("url") or "", "at": pub,
            }
            lines.append(f"[{sid}] ({pub}, {a.get('source') or ''}): {a.get('title') or ''}")

    if not sources_map:
        raise ai_client.AIError(f"No scheduled economic releases, earnings, or yields available for {lo}–{hi}.")

    raw = ai_client.chat_json(
        [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": "\n".join(lines)},
        ],
        model=model,
        session_id=f"alphadesk-weekahead-{lo}",
        max_tokens=1800,
    )
    if not raw or not isinstance(raw.get("overview"), str) or not raw["overview"].strip():
        raise ai_client.AIError("the model returned no week-ahead brief")

    used_ids: list[str] = []
    events: list[dict[str, Any]] = []
    for row in raw.get("events") or []:
        if not isinstance(row, dict):
            continue
        title = str(row.get("title") or "").strip()
        why = str(row.get("why_it_matters") or "").strip()
        sids = [str(x).strip().upper() for x in (row.get("source_ids") or []) if str(x).strip().upper() in sources_map]
        if not title or not why or not sids:
            continue
        cat = str(row.get("category") or "Macro").strip()
        if cat not in ("Macro", "Rates", "Earnings", "Corporate"):
            cat = "Macro"
        events.append({
            "when": str(row.get("when") or "").strip(),
            "category": cat,
            "title": title,
            "why_it_matters": why,
            "source_ids": sids,
        })
        for sid in sids:
            if sid not in used_ids:
                used_ids.append(sid)
        if len(events) >= 6:
            break

    result = {
        "start": lo,
        "end": hi,
        "headline": str(raw.get("headline") or "").strip(),
        "overview": raw["overview"].strip(),
        "events": events,
        "sources": [sources_map[sid] for sid in used_ids if sid in sources_map],
        "counts": {"economic": len(econ_sorted), "earnings": len(earn_sorted), "ipos": len(ipo_rows), "splits": len(split_rows)},
        "model": model,
    }
    store.set_ai_cache(owner, CACHE_KIND, ref_key, model, result)
    return {**result, "cached": False}
