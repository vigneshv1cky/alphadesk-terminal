"""ON-DEMAND BUSINESS IN PLAIN ENGLISH (/profile, 2026-12-13, the owner): turns a
company's latest SEC Form 10-K (Item 1, Business) or Form 20-F (Item 4) into a
crisp, jargon-free 1-minute tear sheet — how it actually makes money, revenue
segments, and structural risks — cached permanently per annual-report accession
on the deep model (Kimi K3.1 Pro), with a verbatim-verified quote.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from alphadesk import ai_client
from alphadesk.ledger import store

log = logging.getLogger("alphadesk.profile_explain")

CACHE_KIND = "profile_plain_english"

_SYSTEM = """You are a senior equity research analyst explaining a public company's business model strictly from its SEC annual report (Form 10-K / 20-F) and filed revenue scale.

Rules:
1. Write in crisp, plain Standard Technical English with ZERO marketing buzzwords. Explain concretely what the company sells, who buys it, and how it generates revenue.
2. NEVER give investment advice, valuation judgments, or buy/sell/hold opinions.
3. Copy ONE short, exact verbatim sentence or clause (20 to 220 characters) directly from the provided annual report excerpt into `quote` so the reader can verify it word-for-word.

Return a single JSON object with keys:
- `one_liner`: 1 clear sentence stating what the company actually does.
- `how_it_makes_money`: 2 to 3 sentences explaining the business model, pricing/contracts, and customer base.
- `segments`: 2 to 5 objects `{"name": string, "detail": string (1 crisp sentence)}` naming the main operating segments or product lines described in the filing.
- `key_risks`: 2 to 3 objects `{"risk": string (2-4 words), "detail": string (1 crisp sentence)}` noting structural business risks evident from the filing (concentration, cyclicality, regulation, supply chain, competition).
- `quote`: 1 exact verbatim excerpt from the annual report text (empty string if no SEC excerpt was provided).
"""


def cached_profile_explain(symbol: str, owner: str) -> dict[str, Any] | None:
    if not ai_client.enabled():
        return None
    sym = "".join(c for c in (symbol or "").upper() if c.isalnum() or c in ".-^=")[:14]
    if not sym:
        return None
    by_sym = store.latest_ai_cache_by_symbol(owner, CACHE_KIND, ai_client.deep_model(), limit=200)
    hit = by_sym.get(sym)
    return {**hit, "cached": True} if hit else None


def explain_profile(symbol: str, owner: str, *, force: bool = False) -> dict[str, Any]:
    """Read the company's cached 10-K / 20-F business section (plus filed
    annual revenue) and generate a plain-English business tear sheet."""
    if not ai_client.enabled():
        raise ai_client.AIError("AI profile summaries are not configured on this server (set ALPHADESK_AI_API_KEY).")
    sym = "".join(c for c in (symbol or "").upper() if c.isalnum() or c in ".-^=")[:14]
    if not sym:
        raise ValueError("symbol is required")

    from alphadesk.ingest import company, edgar_financials

    prof = company.profile(sym) or {}
    annual = prof.get("tenk") or prof.get("annual_report") or {}
    ed = prof.get("edgar") or {}
    vp = prof.get("profile") or {}

    biz_text = str(annual.get("business") or "").strip()
    vendor_desc = str(vp.get("description") or "").strip()
    source_text = biz_text or vendor_desc
    if not source_text:
        raise ai_client.AIError(f"No SEC annual report business section or company description found for {sym}.")

    accession = str(annual.get("accession") or "").strip()
    fp = accession or hashlib.sha256(source_text[:1000].encode()).hexdigest()[:16]
    ref_key = f"{sym}:{fp}"
    model = ai_client.deep_model()
    if not force:
        cached = store.get_ai_cache(owner, CACHE_KIND, ref_key, model)
        if cached:
            return {**cached, "cached": True}

    rev_line = ""
    try:
        fin = edgar_financials.fundamentals_series(sym, "annual", limit=2) or {}
        revs = (fin.get("series") or {}).get("revenue") or []
        if revs:
            last = revs[-1]
            v = float(last["v"])
            fmt = f"${v / 1e9:.2f}B" if abs(v) >= 1e9 else f"${v / 1e6:.1f}M"
            rev_line = f"Latest filed annual revenue ({last['t']}): {fmt}"
    except Exception:
        pass

    name = str(prof.get("name") or ed.get("legal_name") or vp.get("name") or sym)
    form_label = f"{annual.get('form') or '10-K'} ({annual.get('filing_date') or ''})".strip() if biz_text else "Vendor profile"
    prompt = "\n".join(filter(None, [
        f"Company: {name} ({sym})",
        f"SIC / Industry: {ed.get('sic_description') or vp.get('industry') or 'n/a'}",
        rev_line,
        f"\nSOURCE ({form_label}):\n{source_text[:18_000]}",
    ]))

    raw = ai_client.chat_json(
        [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": prompt},
        ],
        model=model,
        session_id=f"alphadesk-profile-{sym}",
        max_tokens=2200,
    )
    if not raw or not isinstance(raw.get("one_liner"), str) or not raw["one_liner"].strip():
        raise ai_client.AIError("the model returned no business summary")

    quote = str(raw.get("quote") or "").strip()
    if quote and not ai_client.quote_in_text(quote, source_text):
        quote = ""

    segments = [
        {"name": str(s.get("name") or "").strip(), "detail": str(s.get("detail") or "").strip()}
        for s in (raw.get("segments") or [])
        if isinstance(s, dict) and str(s.get("detail") or "").strip()
    ][:5]
    risks = [
        {"risk": str(r.get("risk") or "Risk").strip(), "detail": str(r.get("detail") or "").strip()}
        for r in (raw.get("key_risks") or [])
        if isinstance(r, dict) and str(r.get("detail") or "").strip()
    ][:3]

    result = {
        "symbol": sym,
        "filing_label": form_label,
        "filing_url": str(annual.get("url") or ""),
        "accession": accession,
        "one_liner": raw["one_liner"].strip(),
        "how_it_makes_money": str(raw.get("how_it_makes_money") or "").strip(),
        "segments": segments,
        "key_risks": risks,
        "quote": quote,
        "model": model,
    }
    store.set_ai_cache(owner, CACHE_KIND, ref_key, model, result)
    return {**result, "cached": False}
