"""ON-DEMAND OPTIONS POSITIONING EXPLAINER (/options, 2026-12-13, the owner):
computes deterministic chain & flow statistics in Python first (ATM implied
move, Put/Call volume & OI ratios, biggest call & put OI walls, ATM IV vs
20-day realized volatility, largest unusual flow trades), then explains what
the options market is pricing in plain English on the fast model (GPT-6 Luna).

Strictly on-demand, cached in `ai_cache`, never suggests a trade or strategy.
"""

from __future__ import annotations

import hashlib
import logging
import math
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from alphadesk import ai_client, identity
from alphadesk.config import now_et
from alphadesk.ingest.earnings_prebrief import implied_move_from_chain
from alphadesk.ledger import store

log = logging.getLogger("alphadesk.options_explain")

CACHE_KIND = "options_explain"

_SYSTEM = """You are an options market structure analyst explaining what a stock's option chain and flow show in plain English strictly from the provided computed figures.

Rules:
1. NEVER recommend buying or selling options, spreads, or shares, and NEVER give directional predictions.
2. State only what the chain, open interest walls, put/call ratios, implied vs realized volatility, and flow show. Always note plainly that large option positions can represent hedges against stock holdings rather than outright directional bets.
3. Every bullet MUST cite at least one source ID from the provided list (e.g. "C1", "V1", "W1", "F1"). Never invent numbers.

Return a single JSON object with keys:
- `summary`: 2 plain-English sentences explaining what the options market is pricing for this expiration (implied swing, put/call tilt, and volatility pricing).
- `bullets`: 3 to 4 objects `{"topic": string (2-4 words), "detail": string (1 crisp sentence), "source_ids": [string]}`.
- `caveat`: 1 short sentence reminding how hedging vs speculation affects reading option flow and open interest.
"""


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and math.isfinite(float(v)) else None


def realized_vol_20d(bars: list[dict[str, Any]]) -> float | None:
    """Annualized 20-session realized volatility (%) from daily closes. Pure."""
    closes = [float(b["c"]) for b in (bars or []) if isinstance(b.get("c"), (int, float)) and float(b["c"]) > 0]
    if len(closes) < 6:
        return None
    closes = closes[-21:]
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    if len(rets) < 5:
        return None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / max(1, len(rets) - 1)
    return round(math.sqrt(var) * math.sqrt(252) * 100.0, 1)


def summarize_chain(
    spot: float | None,
    chain: dict[str, Any] | None,
    flow_trades: list[dict[str, Any]] | None = None,
    realized_vol_pct: float | None = None,
) -> dict[str, Any]:
    """Deterministic options positioning statistics for one expiry. Pure."""
    calls = (chain or {}).get("calls") or []
    puts = (chain or {}).get("puts") or []
    call_vol = sum(int(r.get("volume") or 0) for r in calls)
    put_vol = sum(int(r.get("volume") or 0) for r in puts)
    call_oi = sum(int(r.get("open_interest") or 0) for r in calls)
    put_oi = sum(int(r.get("open_interest") or 0) for r in puts)
    pc_vol = round(put_vol / call_vol, 2) if call_vol > 0 else None
    pc_oi = round(put_oi / call_oi, 2) if call_oi > 0 else None

    call_wall = max(calls, key=lambda r: int(r.get("open_interest") or 0), default=None)
    put_wall = max(puts, key=lambda r: int(r.get("open_interest") or 0), default=None)
    if call_wall and not int(call_wall.get("open_interest") or 0):
        call_wall = None
    if put_wall and not int(put_wall.get("open_interest") or 0):
        put_wall = None

    implied = implied_move_from_chain(spot, chain)

    # ATM implied volatility (average of closest call & put IV around spot)
    atm_iv_pct: float | None = None
    if isinstance(spot, (int, float)) and spot > 0:
        ivs: list[float] = []
        for side in (calls, puts):
            valid = [(abs(float(r["strike"]) - spot), _num(r.get("iv")))
                     for r in side if r.get("strike") is not None and (_num(r.get("iv")) or 0) > 0]
            if valid:
                valid.sort(key=lambda x: x[0])
                iv = valid[0][1]
                if iv is not None:
                    ivs.append(iv * 100.0 if iv <= 5.0 else iv)
        if ivs:
            atm_iv_pct = round(sum(ivs) / len(ivs), 1)

    top_flow = sorted(
        [t for t in (flow_trades or []) if isinstance(t, dict)],
        key=lambda t: float(t.get("premium") or 0),
        reverse=True,
    )[:5]

    return {
        "expiry": str((chain or {}).get("expiry") or ""),
        "spot": round(float(spot), 2) if isinstance(spot, (int, float)) else None,
        "call_volume": call_vol,
        "put_volume": put_vol,
        "pc_volume_ratio": pc_vol,
        "call_oi": call_oi,
        "put_oi": put_oi,
        "pc_oi_ratio": pc_oi,
        "call_wall": {"strike": float(call_wall["strike"]), "oi": int(call_wall["open_interest"])} if call_wall else None,
        "put_wall": {"strike": float(put_wall["strike"]), "oi": int(put_wall["open_interest"])} if put_wall else None,
        "atm_iv_pct": atm_iv_pct,
        "realized_vol_20d_pct": realized_vol_pct,
        "implied_move": implied,
        "top_flow": top_flow,
    }


def cached_options_explain(symbol: str, owner: str, expiry: str | None = None) -> dict[str, Any] | None:
    if not ai_client.enabled():
        return None
    sym = "".join(c for c in (symbol or "").upper() if c.isalnum() or c in ".-^=")[:14]
    if not sym:
        return None
    key_prefix = f"{sym}_{expiry[:10]}" if expiry else sym
    by_sym = store.latest_ai_cache_by_symbol(owner, CACHE_KIND, ai_client.chat_model(), limit=200)
    hit = by_sym.get(key_prefix) or by_sym.get(sym)
    if hit and (not expiry or hit.get("expiry") == expiry[:10]):
        return {**hit, "cached": True}
    return None


def explain_options(symbol: str, owner: str, *, expiry: str | None = None, force: bool = False) -> dict[str, Any]:
    """Fetch option chain, daily bars (20d realized vol) and unusual flow for
    `symbol`, compute deterministic positioning metrics, and explain them."""
    if not ai_client.enabled():
        raise ai_client.AIError("AI options explainer is not configured on this server (set ALPHADESK_AI_API_KEY).")
    sym = "".join(c for c in (symbol or "").upper() if c.isalnum() or c in ".-^=")[:14]
    if not sym:
        raise ValueError("symbol is required")

    from alphadesk.ingest import options_flow
    from alphadesk.providers import get_prices

    today_str = now_et().date().isoformat()

    def _run_as_user(fn):
        tok = identity.set_request_user(owner)
        try:
            return fn()
        finally:
            identity.reset_request_user(tok)

    with ThreadPoolExecutor(max_workers=4) as pool:
        f_q = pool.submit(_run_as_user, lambda: get_prices().ask("quote", sym))
        f_exps = pool.submit(_run_as_user, lambda: get_prices().ask("option_expirations", sym))
        f_bars = pool.submit(_run_as_user, lambda: get_prices().ask("bars", sym, "1M", "1d"))
        f_flow = pool.submit(_run_as_user, lambda: options_flow.scan([sym], limit=10))

        try:
            quote = f_q.result() or {}
        except Exception:
            quote = {}
        try:
            expiries = f_exps.result() or []
        except Exception:
            expiries = []
        try:
            bars = f_bars.result() or []
        except Exception:
            bars = []
        try:
            flow_res = f_flow.result() or {}
            flow_trades = flow_res.get("trades") or [] if isinstance(flow_res, dict) else []
        except Exception:
            flow_trades = []

    eff_expiry = (expiry[:10] if expiry else None) or (expiries[0] if expiries else None)
    if not eff_expiry:
        raise ai_client.AIError(f"No listed option expirations found for {sym}.")

    try:
        chain = _run_as_user(lambda: get_prices().ask("option_chain", sym, eff_expiry)) or {}
    except Exception as exc:
        raise ai_client.AIError(f"Could not load option chain for {sym} {eff_expiry}: {exc}") from None

    spot = _num(quote.get("price"))
    rv20 = realized_vol_20d(bars if isinstance(bars, list) else [])
    stats = summarize_chain(spot, chain, flow_trades, rv20)

    fp_parts = [
        "v1", sym, eff_expiry, today_str,
        str(stats["call_volume"]), str(stats["put_volume"]),
        str(stats["atm_iv_pct"] or ""), str((stats["implied_move"] or {}).get("implied_move_pct") or ""),
    ]
    key_prefix = f"{sym}_{eff_expiry}"
    ref_key = f"{key_prefix}:{hashlib.sha256('|'.join(fp_parts).encode()).hexdigest()[:16]}"
    model = ai_client.chat_model()
    if not force:
        cached = store.get_ai_cache(owner, CACHE_KIND, ref_key, model)
        if cached:
            return {**cached, "cached": True}

    sources_map: dict[str, dict[str, Any]] = {}
    lines: list[str] = [
        f"Symbol: {sym} ({quote.get('name') or sym}) | Spot: ${spot:.2f}" if spot else f"Symbol: {sym}",
        f"Expiry: {eff_expiry}",
    ]

    c_desc = (
        f"Call vol {stats['call_volume']:,}, Put vol {stats['put_volume']:,} (P/C vol {stats['pc_volume_ratio']}); "
        f"Call OI {stats['call_oi']:,}, Put OI {stats['put_oi']:,} (P/C OI {stats['pc_oi_ratio']})"
    )
    sources_map["C1"] = {"id": "C1", "kind": "chain", "label": f"Chain {eff_expiry}", "title": c_desc, "url": "", "at": eff_expiry}
    lines.append(f"[C1] CHAIN VOLUME & OI: {c_desc}")

    if stats["call_wall"] or stats["put_wall"]:
        w_parts = []
        if stats["call_wall"]:
            w_parts.append(f"Largest Call OI wall at ${stats['call_wall']['strike']:.2f} ({stats['call_wall']['oi']:,} OI)")
        if stats["put_wall"]:
            w_parts.append(f"Largest Put OI wall at ${stats['put_wall']['strike']:.2f} ({stats['put_wall']['oi']:,} OI)")
        w_desc = "; ".join(w_parts)
        sources_map["W1"] = {"id": "W1", "kind": "walls", "label": "OI walls", "title": w_desc, "url": "", "at": eff_expiry}
        lines.append(f"[W1] OPEN INTEREST WALLS: {w_desc}")

    if stats["atm_iv_pct"] is not None or stats["realized_vol_20d_pct"] is not None or stats["implied_move"]:
        v_parts = []
        if stats["implied_move"]:
            im = stats["implied_move"]
            v_parts.append(f"ATM straddle implies +/-{im['implied_move_pct']:.1f}% (${im['low_price']:.2f}–${im['high_price']:.2f})")
        if stats["atm_iv_pct"] is not None:
            v_parts.append(f"ATM IV {stats['atm_iv_pct']:.1f}%")
        if stats["realized_vol_20d_pct"] is not None:
            v_parts.append(f"20-day realized vol {stats['realized_vol_20d_pct']:.1f}%")
        v_desc = "; ".join(v_parts)
        sources_map["V1"] = {"id": "V1", "kind": "vol", "label": "IV & straddle", "title": v_desc, "url": "", "at": eff_expiry}
        lines.append(f"[V1] VOLATILITY & IMPLIED MOVE: {v_desc}")

    if stats["top_flow"]:
        f_bits = []
        for t in stats["top_flow"][:4]:
            prem = float(t.get("premium") or 0)
            f_bits.append(f"{t.get('type', '').upper()} ${t.get('strike')} exp {t.get('expiry')} vol {t.get('volume')} (~${prem:,.0f})")
        f_desc = "; ".join(f_bits)
        sources_map["F1"] = {"id": "F1", "kind": "flow", "label": "Options flow", "title": f_desc, "url": "", "at": today_str}
        lines.append(f"[F1] LARGEST FLOW TODAY: {f_desc}")

    raw = ai_client.chat_json(
        [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": "\n".join(lines)},
        ],
        model=model,
        session_id=f"alphadesk-optexp-{sym}-{eff_expiry}",
        max_tokens=1600,
    )
    if not raw or not isinstance(raw.get("summary"), str) or not raw["summary"].strip():
        raise ai_client.AIError("the model returned no options explanation")

    used_ids: list[str] = []
    bullets: list[dict[str, Any]] = []
    for row in raw.get("bullets") or []:
        if not isinstance(row, dict):
            continue
        detail = str(row.get("detail") or "").strip()
        sids = [str(x).strip().upper() for x in (row.get("source_ids") or []) if str(x).strip().upper() in sources_map]
        if not detail or not sids:
            continue
        bullets.append({"topic": str(row.get("topic") or "Positioning").strip(), "detail": detail, "source_ids": sids})
        for sid in sids:
            if sid not in used_ids:
                used_ids.append(sid)
        if len(bullets) >= 4:
            break

    result = {
        "symbol": sym,
        "expiry": eff_expiry,
        "stats": {k: v for k, v in stats.items() if k != "top_flow"},
        "summary": raw["summary"].strip(),
        "bullets": bullets,
        "caveat": str(raw.get("caveat") or "Large option volume or open interest can reflect hedges against stock holdings rather than outright directional bets.").strip(),
        "sources": [sources_map[sid] for sid in used_ids if sid in sources_map],
        "model": model,
    }
    store.set_ai_cache(owner, CACHE_KIND, ref_key, model, result)
    return {**result, "cached": False}
