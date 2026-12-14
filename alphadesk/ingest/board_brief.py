"""ON-DEMAND BOARD BRIEF (/portfolio, 2026-12-13, the owner): scans every ticker
on the reader's board (preserving exact board order — never ranked or scored)
and builds a concise 60-second briefing of today's moves, 48h news, recent SEC
filings, and Form 4 insider trades.

Strictly on-demand, cached in `ai_cache` on the fast model (GPT-6 Luna),
citation-verified, zero buy/sell advice.
"""

from __future__ import annotations

import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

from alphadesk import ai_client, identity
from alphadesk.config import now_et
from alphadesk.ledger import store

log = logging.getLogger("alphadesk.board_brief")

CACHE_KIND = "board_brief"
MAX_SYMBOLS = 15

_SYSTEM = """You are a concise market-desk analyst writing a factual session briefing for the reader's watchlist board strictly from the provided quotes, news headlines, SEC filings, and Form 4 insider records.

Rules:
1. NEVER rank, score, or reorder the tickers, and NEVER give buy/sell/hold advice or portfolio allocation suggestions.
2. Keep `by_symbol` in the EXACT same ticker order as the input list.
3. Every non-quiet item in `by_symbol` MUST cite at least one real source ID from the provided list (e.g. "Q1", "N2", "F1", "I1"). Never invent numbers or source IDs.
4. Keep prose crisp and scannable in Standard Technical English.

Return a single JSON object with keys:
- `headline`: 1 short line (<= 110 chars) summarizing the main session picture across the board.
- `overview`: 2 to 3 plain-English sentences noting the biggest factual moves and shared themes across the board.
- `by_symbol`: array with ONE object per input symbol in exact input order:
  `{"symbol": string, "status": "Catalyst" | "Filing" | "Mover" | "Quiet", "detail": string (1-2 crisp sentences), "source_ids": [string]}`.
"""


def _norm_symbols(symbols: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in symbols or []:
        s = "".join(c for c in str(raw or "").upper() if c.isalnum() or c in ".-^=")[:14]
        if s and s not in seen:
            seen.add(s)
            out.append(s)
        if len(out) >= MAX_SYMBOLS:
            break
    return out


def _board_key(syms: list[str]) -> str:
    return ",".join(syms)


def cached_board_brief(symbols: list[str], owner: str) -> dict[str, Any] | None:
    """Return the newest cached board brief for this exact symbol list if one
    exists (zero AI calls)."""
    if not ai_client.enabled():
        return None
    syms = _norm_symbols(symbols)
    if not syms:
        return None
    board_id = hashlib.sha256(_board_key(syms).encode()).hexdigest()[:12].upper()
    by_key = store.latest_ai_cache_by_symbol(owner, CACHE_KIND, ai_client.chat_model(), limit=50)
    hit = by_key.get(board_id)
    return {**hit, "cached": True} if hit else None


def generate_board_brief(symbols: list[str], owner: str, *, force: bool = False) -> dict[str, Any]:
    """Assemble live quotes, 48h news, 7d material filings and 14d Form 4s for
    every board symbol and generate a cited, order-preserving board brief."""
    if not ai_client.enabled():
        raise ai_client.AIError("AI board briefs are not configured on this server (set ALPHADESK_AI_API_KEY).")
    syms = _norm_symbols(symbols)
    if not syms:
        raise ValueError("at least one board symbol is required")

    from alphadesk.ingest import edgar, insider
    from alphadesk.providers import get_prices, webnews

    today_str = now_et().date().isoformat()
    now_utc = datetime.now(timezone.utc)
    since_48h = now_utc - timedelta(hours=48)
    cutoff_48h = since_48h.isoformat()
    filing_cutoff = (now_utc.date() - timedelta(days=7)).isoformat()
    insider_cutoff = (now_utc.date() - timedelta(days=14)).isoformat()

    def _run_as_user(fn):
        tok = identity.set_request_user(owner)
        try:
            return fn()
        finally:
            identity.reset_request_user(tok)

    # Batch quotes in one call
    try:
        q_raw = _run_as_user(lambda: get_prices().ask("quotes", syms) or {})
        quotes = q_raw if isinstance(q_raw, dict) else {}
    except Exception:
        quotes = {}

    def _gather_one(sym: str) -> dict[str, Any]:
        news = [a for a in store.articles_for_symbol(owner, sym, limit=6, body=False)
                if (a.get("published_at") or "") >= cutoff_48h][:3]
        if not news:
            try:
                y = webnews.yahoo_rss_articles(sym, since_48h.timestamp(), 2)
                news = [{
                    "article_id": a.id, "title": a.title, "summary": a.summary,
                    "source": a.source, "url": a.url, "published_at": a.published_at,
                } for a in y]
            except Exception:
                news = []
        filings: list[dict[str, Any]] = []
        try:
            raw_f = edgar.recent_filings(sym, forms=("8-K", "6-K", "10-Q", "10-K", "424B5", "S-3"), limit=6) or []
            filings = [f for f in raw_f if (f.get("filing_date") or "") >= filing_cutoff][:2]
        except Exception:
            filings = []
        ins_rows: list[dict[str, Any]] = []
        try:
            ins_data = insider.get_insider_trades(sym, limit=6) or []
            ins_rows = [t for t in ins_data if (t.get("date") or "") >= insider_cutoff][:2]
        except Exception:
            ins_rows = []
        return {"symbol": sym, "news": news, "filings": filings, "insiders": ins_rows}

    with ThreadPoolExecutor(max_workers=min(6, len(syms))) as pool:
        per_sym = list(pool.map(_gather_one, syms))

    board_id = hashlib.sha256(_board_key(syms).encode()).hexdigest()[:12].upper()
    fp_parts = ["v1", today_str, _board_key(syms)]
    for item in per_sym:
        sym = item["symbol"]
        q = quotes.get(sym) or {}
        chg = q.get("change_pct")
        fp_parts.append(f"{sym}:{round(chg, 1) if isinstance(chg, (int, float)) else ''}")
        for a in item["news"]:
            fp_parts.append(str(a.get("article_id") or a.get("url") or "")[:32])
        for f in item["filings"]:
            fp_parts.append(str(f.get("accession") or ""))
    ref_key = f"{board_id}:{hashlib.sha256('|'.join(fp_parts).encode()).hexdigest()[:16]}"
    model = ai_client.chat_model()
    if not force:
        cached = store.get_ai_cache(owner, CACHE_KIND, ref_key, model)
        if cached:
            return {**cached, "cached": True}

    sources_map: dict[str, dict[str, Any]] = {}
    prompt_lines: list[str] = [f"Date (ET): {today_str}", f"Board symbols (exact order): {', '.join(syms)}"]
    q_idx = n_idx = f_idx = i_idx = 0
    total_news = total_filings = total_insiders = 0

    for item in per_sym:
        sym = item["symbol"]
        q = quotes.get(sym) or {}
        prompt_lines.append(f"\n=== {sym} ===")
        px, chg = q.get("price"), q.get("change_pct")
        if isinstance(px, (int, float)):
            q_idx += 1
            sid = f"Q{q_idx}"
            chg_s = f" ({chg:+.2f}%)" if isinstance(chg, (int, float)) else ""
            q_txt = f"{sym} ${px:.2f}{chg_s}"
            sources_map[sid] = {"id": sid, "kind": "quote", "label": f"{sym} quote", "title": q_txt, "url": "", "at": today_str}
            prompt_lines.append(f"[{sid}] QUOTE: {q_txt}")
        for a in item["news"]:
            n_idx += 1
            total_news += 1
            sid = f"N{n_idx}"
            pub = (a.get("published_at") or "")[:16]
            sources_map[sid] = {
                "id": sid, "kind": "news", "label": str(a.get("source") or "News"),
                "title": (a.get("title") or "").strip(), "url": a.get("url") or "", "at": pub,
            }
            prompt_lines.append(f"[{sid}] NEWS ({pub}, {a.get('source') or ''}): {a.get('title') or ''}")
        for f in item["filings"]:
            f_idx += 1
            total_filings += 1
            sid = f"F{f_idx}"
            f_lbl = f"{sym} {f.get('form') or 'SEC'}"
            sources_map[sid] = {
                "id": sid, "kind": "filing", "label": f_lbl,
                "title": f"{f.get('form')} filed {f.get('filing_date')} {f.get('items') or ''}".strip(),
                "url": f.get("url") or "", "at": f.get("filing_date") or "",
            }
            prompt_lines.append(f"[{sid}] SEC FILING ({f.get('filing_date')}): {f.get('form')} items={f.get('items') or 'n/a'}")
        for t in item["insiders"]:
            i_idx += 1
            total_insiders += 1
            sid = f"I{i_idx}"
            plan = "10b5-1" if t.get("is_10b5_1") else "discretionary"
            txt = f"{t.get('insider') or 'Insider'} {t.get('side') or t.get('transaction') or ''} ({plan}) on {t.get('date')}"
            sources_map[sid] = {"id": sid, "kind": "insider", "label": f"{sym} Form 4", "title": txt, "url": t.get("url") or "", "at": t.get("date") or ""}
            prompt_lines.append(f"[{sid}] INSIDER: {txt}")

    raw = ai_client.chat_json(
        [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": "\n".join(prompt_lines)},
        ],
        model=model,
        session_id=f"alphadesk-board-{board_id}",
        max_tokens=2200,
    )
    if not raw or not isinstance(raw.get("overview"), str) or not raw["overview"].strip():
        raise ai_client.AIError("the model returned no board brief")

    by_sym_raw = {str(r.get("symbol") or "").upper(): r for r in (raw.get("by_symbol") or []) if isinstance(r, dict)}
    used_ids: list[str] = []
    by_symbol: list[dict[str, Any]] = []
    for sym in syms:
        row = by_sym_raw.get(sym) or {}
        q = quotes.get(sym) or {}
        sids = [str(x).strip().upper() for x in (row.get("source_ids") or []) if str(x).strip().upper() in sources_map]
        for sid in sids:
            if sid not in used_ids:
                used_ids.append(sid)
        status = str(row.get("status") or "Quiet").strip()
        if status not in ("Catalyst", "Filing", "Mover", "Quiet"):
            status = "Quiet"
        detail = str(row.get("detail") or "No material headlines or SEC filings in the last 48 hours.").strip()
        by_symbol.append({
            "symbol": sym,
            "price": q.get("price"),
            "change_pct": q.get("change_pct"),
            "status": status,
            "detail": detail,
            "source_ids": sids,
        })

    result = {
        "symbols": syms,
        "headline": str(raw.get("headline") or "").strip(),
        "overview": raw["overview"].strip(),
        "by_symbol": by_symbol,
        "sources": [sources_map[sid] for sid in used_ids if sid in sources_map],
        "source_counts": {"symbols": len(syms), "news": total_news, "filings": total_filings, "insiders": total_insiders},
        "updated_at": now_utc.isoformat(),
        "model": model,
    }
    store.set_ai_cache(owner, CACHE_KIND, ref_key, model, result)
    return {**result, "cached": False}
