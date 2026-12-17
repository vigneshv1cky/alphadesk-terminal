"""ON-DEMAND POST-EARNINGS REACTION & GUIDANCE CHECK (/earnings, 2026-12-13,
the owner): after a company releases earnings, compares its newly filed SEC
8-K Exhibit 99.1 / 6-K against expectations, verifies management's forward
guidance (raised / cut / maintained / not given) with a verbatim quote from
the filing, and explains in plain English why the stock moved the way it did.

Strictly on-demand on the deep model (Kimi K3.1 Pro), cached in `ai_cache`,
citation-verified, never gives buy/sell/hold advice.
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

log = logging.getLogger("alphadesk.earnings_reaction")

CACHE_KIND = "earnings_reaction"

_SYSTEM = """You are a senior equity earnings analyst explaining what a company just reported, whether it beat or missed expectations, what happened to forward guidance, and why the stock moved that way — strictly from the provided SEC filing, earnings record, quote, and recent news.

Rules:
1. NEVER give buy/sell/hold advice, price targets, or trading recommendations.
2. Be strictly honest about consensus comparison:
   - Only mark `eps_verdict` or `revenue_verdict` as "Beat", "Missed", or "In line" when BOTH an actual reported figure AND a consensus estimate are present in the sources. Otherwise mark it "Uncompared".
3. For `guidance`:
   - Set `direction` to "Raised", "Cut", "Maintained", or "Not given" based strictly on the SEC release [F1].
   - Copy ONE short, exact verbatim sentence or clause (15 to 220 characters) directly from [F1] into `quote` so the reader can verify it word-for-word. If no guidance is in [F1], set `quote` to "".
4. Every bullet in `drivers` MUST cite at least one real source ID from the provided list (e.g. "F1", "H1", "Q1", "N1"). Never invent numbers or source IDs.
5. In `why_moved`, explain the concrete market mechanic in plain English (for example, why a headline EPS beat still sells off when next-quarter revenue or gross-margin guidance disappoints, or why a strong raise drives re-rating).

Return a single JSON object with keys:
- `headline`: 1 crisp line (<= 115 chars) summarizing the results, guidance, and reaction.
- `summary`: 2 plain-English sentences summarizing reported figures vs expectations and the guidance takeaway.
- `results_vs_expectations`: `{"eps_verdict": "Beat"|"Missed"|"In line"|"Uncompared", "revenue_verdict": "Beat"|"Missed"|"In line"|"Uncompared", "detail": string}`.
- `guidance`: `{"direction": "Raised"|"Cut"|"Maintained"|"Not given", "summary": string, "quote": string}`.
- `drivers`: 3 to 4 objects `{"topic": string (2-4 words), "detail": string (1 crisp sentence), "source_ids": [string]}`.
- `why_moved`: 1 to 2 plain-English sentences explaining the market mechanic behind the post-earnings move.
"""


def _fmt_money(v: float | None) -> str:
    if v is None:
        return "n/a"
    s = "-" if v < 0 else ""
    a = abs(v)
    if a >= 1e12:
        return f"{s}${a / 1e12:.2f}T"
    if a >= 1e9:
        return f"{s}${a / 1e9:.2f}B"
    if a >= 1e6:
        return f"{s}${a / 1e6:.2f}M"
    return f"{s}${a:,.2f}"


def _pick_earnings_filing(symbol: str, report_date: str | None) -> tuple[dict[str, Any] | None, str]:
    """Locate the company's most relevant earnings release filing (8-K Item
    2.02 or 6-K, preferring one within 4 days of `report_date` if given) and
    fetch its text including Exhibit 99.x."""
    from alphadesk.ingest import edgar
    try:
        filings = edgar.recent_filings(symbol, forms=("8-K", "6-K", "6-K/A", "10-Q"), limit=20) or []
    except Exception:
        return None, ""

    candidates = [f for f in filings if f.get("form") == "8-K" and "2.02" in str(f.get("items") or "")]
    if not candidates:
        candidates = [f for f in filings if f.get("form") in ("6-K", "6-K/A")]
    if not candidates:
        candidates = filings[:3]
    if not candidates:
        return None, ""

    picked = candidates[0]
    if report_date:
        try:
            rd = date.fromisoformat(report_date[:10])
            near = [
                (abs((date.fromisoformat((f.get("filing_date") or "")[:10]) - rd).days), f)
                for f in candidates if f.get("filing_date")
            ]
            near.sort(key=lambda x: x[0])
            if near and near[0][0] <= 5:
                picked = near[0][1]
        except ValueError:
            pass

    if not picked.get("url"):
        return picked, ""
    try:
        text = edgar.fetch_filing_with_exhibits(picked["url"], max_chars=20_000) or ""
    except Exception:
        text = ""
    return picked, text.strip()


def _recent_news(owner: str, sym: str, since_dt: datetime) -> list[dict[str, Any]]:
    cutoff = since_dt.isoformat()
    stored = [a for a in store.articles_for_symbol(owner, sym, limit=10, body=False)
              if (a.get("published_at") or "") >= cutoff]
    if len(stored) >= 3:
        return stored[:5]
    try:
        from alphadesk.providers import webnews
        y = webnews.yahoo_rss_articles(sym, since_dt.timestamp(), 5)
        extra = [{
            "article_id": a.id, "title": a.title, "summary": a.summary,
            "source": a.source, "url": a.url, "published_at": a.published_at,
        } for a in y]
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
        if len(out) >= 5:
            break
    return out


def cached_reaction(symbol: str, owner: str) -> dict[str, Any] | None:
    if not ai_client.enabled():
        return None
    sym = "".join(c for c in (symbol or "").upper() if c.isalnum() or c in ".-^=")[:14]
    if not sym:
        return None
    by_sym = store.latest_ai_cache_by_symbol(owner, CACHE_KIND, ai_client.deep_model(), limit=200)
    hit = by_sym.get(sym)
    return {**hit, "cached": True} if hit else None


def generate_reaction(
    symbol: str,
    owner: str,
    *,
    report_date: str | None = None,
    move_pct: float | None = None,
    eps_estimate: float | None = None,
    revenue_estimate: float | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Read the reported SEC 8-K/6-K Exhibit 99.1, earnings history/consensus,
    price reaction, and recent coverage, and generate a verbatim-verified
    post-earnings reaction & guidance brief."""
    if not ai_client.enabled():
        raise ai_client.AIError("AI post-earnings briefs are not configured on this server (set ALPHADESK_AI_API_KEY).")
    sym = "".join(c for c in (symbol or "").upper() if c.isalnum() or c in ".-^=")[:14]
    if not sym:
        raise ValueError("symbol is required")

    from alphadesk.ingest import earnings_record, edgar_financials
    from alphadesk.providers import get_prices

    today_str = now_et().date().isoformat()
    since_10d = datetime.now(timezone.utc) - timedelta(days=10)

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

    def _get_history():
        try:
            return earnings_record.history(sym) or {}
        except Exception:
            return {}

    def _get_fundamentals():
        try:
            return edgar_financials.fundamentals_series(sym, "quarterly", limit=5) or {}
        except Exception:
            return {}

    with ThreadPoolExecutor(max_workers=4) as pool:
        f_rel = pool.submit(_pick_earnings_filing, sym, report_date)
        f_q = pool.submit(_run_as_user, _get_quote)
        f_hist = pool.submit(_run_as_user, _get_history)
        f_fin = pool.submit(_get_fundamentals)

        filing, filing_text = f_rel.result()
        quote = f_q.result() or {}
        hist = f_hist.result() or {}
        fin = f_fin.result() or {}

    recent_news = _recent_news(owner, sym, since_10d)

    # Match latest reported row from vendor earnings history (gives actual vs est!)
    hist_reports = [r for r in (hist.get("reports") or []) if r.get("eps_actual") is not None]
    latest_hist = hist_reports[0] if hist_reports else None
    if latest_hist and report_date:
        try:
            rd = date.fromisoformat(report_date[:10])
            near = [
                (abs((date.fromisoformat((r.get("date") or "")[:10]) - rd).days), r)
                for r in hist_reports if r.get("date")
            ]
            near.sort(key=lambda x: x[0])
            if near and near[0][0] <= 10:
                latest_hist = near[0][1]
        except ValueError:
            pass

    eff_eps_est = eps_estimate if eps_estimate is not None else (latest_hist.get("eps_estimate") if latest_hist else None)
    eff_eps_act = latest_hist.get("eps_actual") if latest_hist else None
    eff_rev_est = revenue_estimate if revenue_estimate is not None else (latest_hist.get("revenue_estimate") if latest_hist else None)
    eff_rev_act = latest_hist.get("revenue") if latest_hist else None
    eff_move = move_pct if move_pct is not None else quote.get("change_pct")
    eff_date = report_date or (filing or {}).get("filing_date") or (latest_hist or {}).get("date")

    fp_parts = [
        "v1", sym, str((filing or {}).get("accession") or ""),
        str(eff_date or ""),
        f"{eff_move:.1f}" if isinstance(eff_move, (int, float)) else "",
        f"{eff_eps_est:.3f}" if isinstance(eff_eps_est, (int, float)) else "",
        *[str(a.get("article_id") or a.get("url") or "")[:32] for a in recent_news[:3]],
    ]
    ref_key = f"{sym}:{hashlib.sha256('|'.join(fp_parts).encode()).hexdigest()[:16]}"
    model = ai_client.deep_model()
    if not force:
        cached = store.get_ai_cache(owner, CACHE_KIND, ref_key, model)
        if cached:
            return {**cached, "cached": True}

    sources_map: dict[str, dict[str, Any]] = {}
    lines: list[str] = [
        f"Company: {quote.get('name') or sym} ({sym})",
        f"Report date: {eff_date or 'latest'}",
        f"Post-report / session move: {eff_move:+.2f}%" if isinstance(eff_move, (int, float)) else "Post-report move: n/a",
    ]

    if eff_eps_est is not None or eff_eps_act is not None or eff_rev_est is not None or eff_rev_act is not None:
        h_parts = []
        if eff_eps_act is not None or eff_eps_est is not None:
            h_parts.append(
                f"EPS actual={f'${eff_eps_act:.2f}' if eff_eps_act is not None else 'n/a'} vs "
                f"est={f'${eff_eps_est:.2f}' if eff_eps_est is not None else 'n/a'}"
            )
        if eff_rev_act is not None or eff_rev_est is not None:
            h_parts.append(f"Revenue actual={_fmt_money(eff_rev_act)} vs est={_fmt_money(eff_rev_est)}")
        h_desc = "; ".join(h_parts)
        sources_map["H1"] = {"id": "H1", "kind": "history", "label": "Consensus vs actual", "title": h_desc, "url": "", "at": eff_date or today_str}
        lines.append(f"\n[H1] CONSENSUS VS ACTUAL: {h_desc}")

    rev_s = (fin.get("series") or {}).get("revenue") or []
    eps_s = (fin.get("series") or {}).get("diluted_eps") or []
    if rev_s:
        eps_by_t = {p["t"]: p["v"] for p in eps_s}
        q_desc = " ; ".join(
            f"{p['t']}: Rev {_fmt_money(p['v'])}" + (f", EPS ${eps_by_t[p['t']]:.2f}" if p["t"] in eps_by_t else "")
            for p in rev_s[-4:]
        )
        sources_map["Q1"] = {"id": "Q1", "kind": "xbrl", "label": "SEC 4Q history", "title": q_desc, "url": "", "at": rev_s[-1]["t"]}
        lines.append(f"[Q1] FILED LAST 4 QUARTERS (SEC XBRL): {q_desc}")

    if filing and filing_text:
        f_form = filing.get("form") or "8-K"
        f_date = filing.get("filing_date") or ""
        sources_map["F1"] = {
            "id": "F1", "kind": "filing", "label": f"{f_form} ({f_date})",
            "title": f"{f_form} filed {f_date}", "url": filing.get("url") or "", "at": f_date,
        }
        lines.append(f"\n[F1] EARNINGS RELEASE ({f_form}, filed {f_date}):\n{filing_text[:16_000]}")

    if recent_news:
        lines.append("\nRECENT NEWS / REACTION COVERAGE:")
        for i, a in enumerate(recent_news, 1):
            sid = f"N{i}"
            pub = (a.get("published_at") or "")[:16]
            sources_map[sid] = {
                "id": sid, "kind": "news", "label": str(a.get("source") or "News"),
                "title": (a.get("title") or "").strip(), "url": a.get("url") or "", "at": pub,
            }
            summ = (a.get("summary") or "").strip()[:240]
            lines.append(f"[{sid}] ({pub}, {a.get('source') or ''}): {a.get('title') or ''}" + (f" — {summ}" if summ else ""))

    if not sources_map:
        raise ai_client.AIError(f"No earnings release filing, history, or recent news found for {sym}.")

    raw = ai_client.chat_json(
        [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": "\n".join(lines)},
        ],
        model=model,
        session_id=f"alphadesk-reaction-{sym}",
        max_tokens=2600,
    )
    if not raw or not isinstance(raw.get("summary"), str) or not raw["summary"].strip():
        raise ai_client.AIError("the model returned no post-earnings brief")

    rve_raw = raw.get("results_vs_expectations") if isinstance(raw.get("results_vs_expectations"), dict) else {}
    def _verdict(v: Any) -> str:
        s = str(v or "Uncompared").strip()
        return s if s in ("Beat", "Missed", "In line", "Uncompared") else "Uncompared"

    g_raw = raw.get("guidance") if isinstance(raw.get("guidance"), dict) else {}
    g_dir = str(g_raw.get("direction") or "Not given").strip()
    if g_dir not in ("Raised", "Cut", "Maintained", "Not given"):
        g_dir = "Not given"
    g_quote = str(g_raw.get("quote") or "").strip()
    if g_quote and (not filing_text or not ai_client.quote_in_text(g_quote, filing_text)):
        g_quote = ""

    used_ids: list[str] = ["F1"] if "F1" in sources_map else []
    drivers: list[dict[str, Any]] = []
    for row in raw.get("drivers") or []:
        if not isinstance(row, dict):
            continue
        detail = str(row.get("detail") or "").strip()
        sids = [str(x).strip().upper() for x in (row.get("source_ids") or []) if str(x).strip().upper() in sources_map]
        if not detail or not sids:
            continue
        drivers.append({"topic": str(row.get("topic") or "Driver").strip(), "detail": detail, "source_ids": sids})
        for sid in sids:
            if sid not in used_ids:
                used_ids.append(sid)
        if len(drivers) >= 4:
            break

    result = {
        "symbol": sym,
        "report_date": eff_date,
        "move_pct": round(float(eff_move), 2) if isinstance(eff_move, (int, float)) else None,
        "headline": str(raw.get("headline") or "").strip(),
        "summary": raw["summary"].strip(),
        "results_vs_expectations": {
            "eps_verdict": _verdict(rve_raw.get("eps_verdict")),
            "revenue_verdict": _verdict(rve_raw.get("revenue_verdict")),
            "detail": str(rve_raw.get("detail") or "").strip(),
        },
        "guidance": {
            "direction": g_dir,
            "summary": str(g_raw.get("summary") or "").strip(),
            "quote": g_quote,
            "filing_url": (filing or {}).get("url") or "",
            "filing_label": sources_map["F1"]["label"] if "F1" in sources_map else "",
        },
        "drivers": drivers,
        "why_moved": str(raw.get("why_moved") or "").strip(),
        "sources": [sources_map[sid] for sid in used_ids if sid in sources_map],
        "model": model,
    }
    store.set_ai_cache(owner, CACHE_KIND, ref_key, model, result)
    try:
        from alphadesk.ingest import ai_audit
        ai_audit.schedule_audit(owner, CACHE_KIND, sym, model, result, "\n".join(lines))
    except Exception:
        pass
    return {**result, "cached": False}
