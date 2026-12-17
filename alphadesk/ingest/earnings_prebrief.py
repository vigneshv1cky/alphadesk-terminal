"""ON-DEMAND PRE-EARNINGS BRIEF (2026-12-13, the owner): "what to watch before
earnings" for an upcoming reporter, grounded strictly in AlphaDesk's own records:
  - Wall Street consensus EPS & revenue (Finnhub / Alpha Vantage / calendar row)
  - Options-implied +/-% move computed from the nearest post-earnings ATM straddle
  - Management's own prior-quarter guidance read from last quarter's SEC 8-K
    Exhibit 99.1 / 6-K / 10-Q (with verbatim quote verified by quote_in_text)
  - Last 4 filed quarters' revenue & diluted EPS trajectory (SEC XBRL)
  - Recent 14-day company news (pre-earnings previews & analyst notes)

Runs on-demand only on the deep model (Kimi K3.1 Pro by default), cached in
`ai_cache` per owner + symbol + context fingerprint. Never gives buy/sell/hold
advice or trade calls.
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

log = logging.getLogger("alphadesk.earnings_prebrief")

CACHE_KIND = "earnings_prebrief"
MAX_EXPIRY_LOOKAHEAD_DAYS = 60

_SYSTEM = """You are a senior institutional equity earnings analyst preparing a concise, factual pre-earnings briefing strictly from the provided sources.

Rules:
1. State facts, figures, consensus expectations, management's prior guidance, and key watchpoints only. NEVER give buy/sell/hold advice, price targets, or trading recommendations.
2. Every bullet in `watchpoints` and `risks` MUST cite at least one source ID from the provided list (e.g. "C1", "O1", "F1", "Q1", "N1"). Never invent figures or source IDs.
3. For `prior_guidance`:
   - Summarize what management guided in the prior earnings release [F1] for THIS upcoming quarter or fiscal year (revenue, EPS, margin, or segment outlook), comparing it clearly to consensus [C1] when both exist.
   - Copy ONE short, exact verbatim sentence or clause (15 to 220 characters) directly from [F1] into `quote` so the reader can verify it word-for-word. If [F1] contains no forward guidance, set both `summary` and `quote` to "".
4. Write in plain, crisp Standard Technical English suitable for an investor preparing before a release.

Return a single JSON object with keys:
- `setup_summary`: 2 plain-English sentences summarizing the upcoming bar (consensus EPS/revenue, how it compares to management's own prior guidance if available, and what options are pricing if available).
- `prior_guidance`: object `{"summary": string, "quote": string, "source_id": "F1" | ""}`.
- `watchpoints`: 3 to 4 objects `{"topic": string (2-4 words, e.g. "Gross margin"), "detail": string (1 crisp sentence), "source_ids": [string]}` naming the concrete KPIs or drivers that will decide the stock's reaction.
- `risks`: 1 to 2 objects `{"text": string, "source_ids": [string]}` naming specific downside or upside surprise triggers grounded in the sources.
"""


def _fmt_money(v: float | None) -> str:
    if v is None:
        return "n/a"
    sign = "-" if v < 0 else ""
    a = abs(v)
    if a >= 1e12:
        return f"{sign}${a / 1e12:.2f}T"
    if a >= 1e9:
        return f"{sign}${a / 1e9:.2f}B"
    if a >= 1e6:
        return f"{sign}${a / 1e6:.2f}M"
    return f"{sign}${a:,.2f}"


def _option_price(row: dict[str, Any]) -> float | None:
    mid = row.get("mid")
    if isinstance(mid, (int, float)) and mid > 0:
        return float(mid)
    bid, ask = row.get("bid"), row.get("ask")
    if isinstance(bid, (int, float)) and isinstance(ask, (int, float)) and bid > 0 and ask > 0:
        return (float(bid) + float(ask)) / 2.0
    last = row.get("last")
    if isinstance(last, (int, float)) and last > 0:
        return float(last)
    return None


def pick_earnings_expiry(expirations: list[str], report_date: str | None, today: str) -> str | None:
    """Earliest listed option expiration on or after `report_date` (when
    upcoming), otherwise earliest expiration on or after `today`, capped at
    MAX_EXPIRY_LOOKAHEAD_DAYS. Pure."""
    clean = sorted({str(e)[:10] for e in (expirations or []) if len(str(e)) >= 10})
    if not clean:
        return None
    floor = report_date[:10] if (report_date and report_date[:10] >= today) else today
    try:
        max_day = (date.fromisoformat(floor) + timedelta(days=MAX_EXPIRY_LOOKAHEAD_DAYS)).isoformat()
    except ValueError:
        return None
    for exp in clean:
        if floor <= exp <= max_day:
            return exp
    return None


def implied_move_from_chain(spot: float | None, chain: dict[str, Any] | None) -> dict[str, Any] | None:
    """Options-implied +/-% move from the nearest at-the-money straddle:
    `(ATM call + ATM put) / spot`. Returns None when spot or matched ATM call/put
    prices are unavailable. Pure."""
    if not isinstance(spot, (int, float)) or spot <= 0 or not isinstance(chain, dict):
        return None
    calls = {float(r["strike"]): _option_price(r) for r in (chain.get("calls") or []) if r.get("strike") is not None}
    puts = {float(r["strike"]): _option_price(r) for r in (chain.get("puts") or []) if r.get("strike") is not None}
    paired = [
        (abs(k - spot), k, calls[k], puts[k])
        for k in calls
        if k in puts and calls[k] is not None and puts[k] is not None and abs(k - spot) / spot <= 0.20
    ]
    if not paired:
        return None
    paired.sort(key=lambda x: x[0])
    _, strike, call_px, put_px = paired[0]
    straddle = float(call_px) + float(put_px)
    if straddle <= 0:
        return None
    pct = round(100.0 * straddle / float(spot), 1)
    return {
        "expiry": str(chain.get("expiry") or ""),
        "strike": round(strike, 2),
        "straddle": round(straddle, 2),
        "spot": round(float(spot), 2),
        "implied_move_pct": pct,
        "low_price": round(max(0.0, float(spot) - straddle), 2),
        "high_price": round(float(spot) + straddle, 2),
    }


def _prior_release_excerpt(symbol: str) -> tuple[dict[str, Any] | None, str]:
    """Fetch the most recent prior earnings press release (8-K Item 2.02 / 6-K
    Exhibit 99.x, or latest 10-Q fallback) up to 16,000 chars."""
    from alphadesk.ingest import edgar
    try:
        filings = edgar.recent_filings(symbol, forms=("8-K", "6-K", "6-K/A", "10-Q"), limit=20) or []
    except Exception:
        return None, ""
    picked: dict[str, Any] | None = None
    for f in filings:
        if f.get("form") == "8-K" and "2.02" in str(f.get("items") or ""):
            picked = f
            break
    if picked is None:
        for f in filings:
            if f.get("form") in ("6-K", "6-K/A"):
                picked = f
                break
    if picked is None and filings:
        picked = filings[0]
    if not picked or not picked.get("url"):
        return None, ""
    try:
        text = edgar.fetch_filing_with_exhibits(picked["url"], max_chars=16_000) or ""
    except Exception:
        text = ""
    return picked, text.strip()


def _recent_company_news(owner: str, sym: str, company_name: str, since_dt: datetime) -> list[dict[str, Any]]:
    cutoff = since_dt.isoformat()
    stored = [a for a in store.articles_for_symbol(owner, sym, limit=10, body=False)
              if (a.get("published_at") or "") >= cutoff]
    if len(stored) >= 3:
        return stored[:6]
    try:
        from alphadesk.providers import webnews
        yahoo = webnews.yahoo_rss_articles(sym, since_dt.timestamp(), 6)
        extra = [{
            "article_id": a.id, "title": a.title, "summary": a.summary,
            "source": a.source, "url": a.url, "published_at": a.published_at,
        } for a in yahoo]
    except Exception:
        extra = []
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for a in [*stored, *extra]:
        key = (a.get("title") or "").strip().lower()[:70]
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(a)
        if len(out) >= 6:
            break
    return out


def cached_prebrief(symbol: str, owner: str) -> dict[str, Any] | None:
    """Return the newest cached pre-earnings brief for `symbol` if one exists
    (zero AI calls, zero network calls)."""
    if not ai_client.enabled():
        return None
    sym = "".join(c for c in (symbol or "").upper() if c.isalnum() or c in ".-^=")[:14]
    if not sym:
        return None
    by_sym = store.latest_ai_cache_by_symbol(owner, CACHE_KIND, ai_client.deep_model(), limit=200)
    hit = by_sym.get(sym)
    return {**hit, "cached": True} if hit else None


def generate_prebrief(
    symbol: str,
    owner: str,
    *,
    report_date: str | None = None,
    session: str | None = None,
    eps_estimate: float | None = None,
    revenue_estimate: float | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Assemble consensus estimates, options-implied move, prior-quarter SEC
    earnings release (Exhibit 99.1), 4-quarter SEC XBRL trajectory and recent
    news, and generate a verbatim-verified Pre-earnings brief."""
    if not ai_client.enabled():
        raise ai_client.AIError("AI pre-earnings briefs are not configured on this server (set ALPHADESK_AI_API_KEY).")
    sym = "".join(c for c in (symbol or "").upper() if c.isalnum() or c in ".-^=")[:14]
    if not sym:
        raise ValueError("symbol is required")

    from alphadesk.ingest import edgar_financials
    from alphadesk.providers import get_prices

    today_str = now_et().date().isoformat()
    since_14d = datetime.now(timezone.utc) - timedelta(days=14)

    def _run_as_user(fn):
        tok = identity.set_request_user(owner)
        try:
            return fn()
        finally:
            identity.reset_request_user(tok)

    def _get_quote():
        try:
            return get_prices().ask("quote", sym) or {}
        except Exception:
            return {}

    def _get_insights():
        try:
            return get_prices().ask("earnings_insights", sym) or {}
        except Exception:
            return {}

    def _get_fundamentals():
        try:
            return edgar_financials.fundamentals_series(sym, "quarterly", limit=5) or {}
        except Exception:
            return {}

    def _get_expirations():
        try:
            return get_prices().ask("option_expirations", sym) or []
        except Exception:
            return []

    # Fetch independent data sources concurrently under the reader's identity.
    with ThreadPoolExecutor(max_workers=5) as pool:
        f_quote = pool.submit(_run_as_user, _get_quote)
        f_ins = pool.submit(_run_as_user, _get_insights)
        f_fin = pool.submit(_get_fundamentals)
        f_rel = pool.submit(_prior_release_excerpt, sym)
        f_exp = pool.submit(_run_as_user, _get_expirations)

        quote = f_quote.result() or {}
        insights = f_ins.result() or {}
        fin = f_fin.result() or {}
        prior_filing, prior_text = f_rel.result()
        expirations = f_exp.result() or []

    spot = quote.get("price")
    company_name = str(quote.get("name") or sym).strip()

    # Merge consensus expectations: calendar row values + earnings_insights detail
    periods = insights.get("periods") or []
    next_p = periods[0] if periods else {}
    est_eps = eps_estimate if eps_estimate is not None else (next_p.get("eps") or {}).get("avg")
    est_rev = revenue_estimate if revenue_estimate is not None else (next_p.get("revenue") or {}).get("avg")
    analysts = (next_p.get("eps") or {}).get("analysts") or (next_p.get("revenue") or {}).get("analysts")
    eff_report_date = report_date or (next_p.get("period") if next_p else None)

    # Options-implied move for the nearest post-earnings expiry
    implied: dict[str, Any] | None = None
    expiry = pick_earnings_expiry(expirations, eff_report_date, today_str)
    if expiry and isinstance(spot, (int, float)) and spot > 0:
        try:
            chain = _run_as_user(lambda: get_prices().ask("option_chain", sym, expiry))
            implied = implied_move_from_chain(spot, chain)
        except Exception as exc:
            log.debug("option chain unavailable for %s %s: %s", sym, expiry, exc)

    recent_news = _recent_company_news(owner, sym, company_name, since_14d)

    # Fingerprint & cache check
    fp_parts = [
        "v1", sym, today_str, str(eff_report_date or ""),
        f"{est_eps:.3f}" if isinstance(est_eps, (int, float)) else "",
        f"{est_rev:.0f}" if isinstance(est_rev, (int, float)) else "",
        str((prior_filing or {}).get("accession") or ""),
        str((implied or {}).get("implied_move_pct") or ""),
        *[str(a.get("article_id") or a.get("url") or "")[:40] for a in recent_news[:4]],
    ]
    ref_key = f"{sym}:{hashlib.sha256('|'.join(fp_parts).encode()).hexdigest()[:16]}"
    model = ai_client.deep_model()
    if not force:
        cached = store.get_ai_cache(owner, CACHE_KIND, ref_key, model)
        if cached:
            return {**cached, "cached": True}

    sources_map: dict[str, dict[str, Any]] = {}
    prompt_lines: list[str] = [
        f"Company: {company_name} ({sym})",
        f"Current price: ${spot:.2f}" if isinstance(spot, (int, float)) else "Current price: n/a",
        f"Upcoming report date: {eff_report_date or 'upcoming'}" + (f" ({session})" if session else ""),
    ]

    if est_eps is not None or est_rev is not None:
        eps_rng = ""
        if (next_p.get("eps") or {}).get("low") is not None and (next_p.get("eps") or {}).get("high") is not None:
            eps_rng = f" (range ${next_p['eps']['low']:.2f}–${next_p['eps']['high']:.2f})"
        rev_rng = ""
        if (next_p.get("revenue") or {}).get("low") is not None and (next_p.get("revenue") or {}).get("high") is not None:
            rev_rng = f" (range {_fmt_money(next_p['revenue']['low'])}–{_fmt_money(next_p['revenue']['high'])})"
        ana_txt = f" across {int(analysts)} analysts" if isinstance(analysts, (int, float)) and analysts > 0 else ""
        c_desc = (
            f"Est EPS: {f'${est_eps:.2f}' if est_eps is not None else 'n/a'}{eps_rng}; "
            f"Est Revenue: {_fmt_money(est_rev)}{rev_rng}{ana_txt}"
        )
        sources_map["C1"] = {
            "id": "C1", "kind": "consensus", "label": "Consensus",
            "title": c_desc, "url": "", "at": eff_report_date or today_str,
        }
        prompt_lines.append(f"\n[C1] WALL STREET CONSENSUS: {c_desc}")

    if implied:
        o_desc = (
            f"Options-implied move +/-{implied['implied_move_pct']:.1f}% by {implied['expiry']} expiry "
            f"(ATM {implied['strike']} straddle ${implied['straddle']:.2f} on ${implied['spot']:.2f} spot; "
            f"implied range ${implied['low_price']:.2f}–${implied['high_price']:.2f})"
        )
        sources_map["O1"] = {
            "id": "O1", "kind": "options", "label": f"Options ±{implied['implied_move_pct']:.1f}%",
            "title": o_desc, "url": "", "at": implied["expiry"],
        }
        prompt_lines.append(f"[O1] OPTIONS MARKET: {o_desc}")

    # Last 4 filed quarters (SEC XBRL)
    rev_s = (fin.get("series") or {}).get("revenue") or []
    eps_s = (fin.get("series") or {}).get("diluted_eps") or []
    if rev_s or eps_s:
        eps_by_t = {p["t"]: p["v"] for p in eps_s}
        q_bits = []
        for p in rev_s[-4:]:
            e = eps_by_t.get(p["t"])
            q_bits.append(f"{p['t']}: Rev {_fmt_money(p['v'])}" + (f", EPS ${e:.2f}" if e is not None else ""))
        q_desc = " ; ".join(q_bits)
        sources_map["Q1"] = {
            "id": "Q1", "kind": "xbrl", "label": "SEC 4Q history",
            "title": q_desc, "url": "", "at": rev_s[-1]["t"] if rev_s else today_str,
        }
        prompt_lines.append(f"[Q1] FILED LAST 4 QUARTERS (SEC XBRL): {q_desc}")

    if prior_filing and prior_text:
        f_form = prior_filing.get("form") or "SEC filing"
        f_date = prior_filing.get("filing_date") or ""
        sources_map["F1"] = {
            "id": "F1", "kind": "filing", "label": f"Prior {f_form} ({f_date})",
            "title": f"{f_form} filed {f_date}",
            "url": prior_filing.get("url") or "", "at": f_date,
        }
        prompt_lines.append(
            f"\n[F1] PRIOR EARNINGS RELEASE ({f_form}, filed {f_date}):\n{prior_text[:14_000]}"
        )

    if recent_news:
        prompt_lines.append("\nRECENT NEWS (LAST 14 DAYS):")
        for i, a in enumerate(recent_news, 1):
            sid = f"N{i}"
            pub = (a.get("published_at") or "")[:10]
            sources_map[sid] = {
                "id": sid, "kind": "news", "label": str(a.get("source") or "News"),
                "title": (a.get("title") or "").strip(),
                "url": a.get("url") or "", "at": pub,
            }
            summ = (a.get("summary") or "").strip()[:240]
            prompt_lines.append(
                f"[{sid}] ({pub}, {a.get('source') or ''}): {a.get('title') or ''}"
                + (f" — {summ}" if summ else "")
            )

    if not sources_map:
        raise ai_client.AIError(f"No consensus estimates, prior SEC earnings release, or recent news found for {sym}.")

    raw = ai_client.chat_json(
        [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": "\n".join(prompt_lines)},
        ],
        model=model,
        session_id=f"alphadesk-prebrief-{sym}",
        max_tokens=2600,
    )
    if not raw or not isinstance(raw.get("setup_summary"), str) or not raw["setup_summary"].strip():
        raise ai_client.AIError("the model returned no pre-earnings brief")

    # Verbatim-verify management's prior-quarter guidance quote against [F1]
    pg_raw = raw.get("prior_guidance") if isinstance(raw.get("prior_guidance"), dict) else {}
    pg_summary = str(pg_raw.get("summary") or "").strip()
    pg_quote = str(pg_raw.get("quote") or "").strip()
    if pg_quote and (not prior_text or not ai_client.quote_in_text(pg_quote, prior_text)):
        pg_quote = ""
    pg_sid = "F1" if ("F1" in sources_map and (pg_summary or pg_quote)) else ""

    used_ids: list[str] = [pg_sid] if pg_sid else []

    watchpoints: list[dict[str, Any]] = []
    for row in raw.get("watchpoints") or []:
        if not isinstance(row, dict):
            continue
        topic = str(row.get("topic") or "").strip()
        detail = str(row.get("detail") or "").strip()
        sids = [str(x).strip().upper() for x in (row.get("source_ids") or []) if str(x).strip().upper() in sources_map]
        if not detail or not sids:
            continue
        watchpoints.append({"topic": topic or "Watchpoint", "detail": detail, "source_ids": sids})
        for sid in sids:
            if sid not in used_ids:
                used_ids.append(sid)
        if len(watchpoints) >= 4:
            break

    risks: list[dict[str, Any]] = []
    for row in raw.get("risks") or []:
        if not isinstance(row, dict):
            continue
        txt = str(row.get("text") or "").strip()
        sids = [str(x).strip().upper() for x in (row.get("source_ids") or []) if str(x).strip().upper() in sources_map]
        if not txt or not sids:
            continue
        risks.append({"text": txt, "source_ids": sids})
        for sid in sids:
            if sid not in used_ids:
                used_ids.append(sid)
        if len(risks) >= 2:
            break

    result = {
        "symbol": sym,
        "report_date": eff_report_date,
        "session": session,
        "consensus": {
            "eps": est_eps,
            "revenue": est_rev,
            "analysts": int(analysts) if isinstance(analysts, (int, float)) and analysts > 0 else None,
        },
        "implied_move": implied,
        "setup_summary": raw["setup_summary"].strip(),
        "prior_guidance": {
            "summary": pg_summary,
            "quote": pg_quote,
            "source_id": pg_sid,
            "filing_url": (prior_filing or {}).get("url") or "",
            "filing_label": sources_map["F1"]["label"] if "F1" in sources_map else "",
        } if (pg_summary or pg_quote) else None,
        "watchpoints": watchpoints,
        "risks": risks,
        "sources": [sources_map[sid] for sid in used_ids if sid in sources_map],
        "model": model,
    }
    store.set_ai_cache(owner, CACHE_KIND, ref_key, model, result)
    try:
        from alphadesk.ingest import ai_audit
        ai_audit.schedule_audit(owner, CACHE_KIND, sym, model, result, "\n".join(prompt_lines))
    except Exception:
        pass
    return {**result, "cached": False}
