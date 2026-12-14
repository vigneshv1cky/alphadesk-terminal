"""ON-DEMAND NEWS FEED / BASKET DIGEST (/news, 2026-12-13, the owner): distills
10 to 45 visible headlines from any news view, filter, or theme basket into
3 to 5 clustered, citation-backed themes on the fast model (GPT-6 Luna),
cached in `ai_cache` by article-ID hash. Never ranks stocks or gives trade calls.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from alphadesk import ai_client
from alphadesk.ledger import store

log = logging.getLogger("alphadesk.news_digest")

CACHE_KIND = "news_digest"
MAX_ARTICLES = 45

_SYSTEM = """You are a news-desk editor clustering and summarizing a set of market headlines strictly from the provided numbered list.

Rules:
1. Group overlapping headlines into 3 to 5 distinct factual themes (skip duplicate rewrites of the same story).
2. Every theme MUST cite the exact headline IDs (e.g. "N1", "N4") from the input list. Never invent figures, tickers, or facts not present in the headlines.
3. NEVER give buy/sell/hold advice or stock picks. Keep prose crisp in Standard Technical English.

Return a single JSON object with keys:
- `overview`: 2 plain-English sentences capturing the dominant developments across this news window.
- `themes`: 3 to 5 objects `{"theme": string (3-6 words), "detail": string (1-2 crisp sentences), "tickers": [string], "source_ids": [string]}`.
"""


def digest_news(
    articles: list[dict[str, Any]],
    owner: str,
    *,
    label: str = "Market news",
    force: bool = False,
) -> dict[str, Any]:
    """Cluster and summarize up to MAX_ARTICLES headlines into cited themes."""
    if not ai_client.enabled():
        raise ai_client.AIError("AI news digests are not configured on this server (set ALPHADESK_AI_API_KEY).")
    clean: list[dict[str, Any]] = []
    seen: set[str] = set()
    for a in articles or []:
        if not isinstance(a, dict):
            continue
        title = str(a.get("title") or "").strip()
        if not title:
            continue
        key = title.lower()[:80]
        if key in seen:
            continue
        seen.add(key)
        clean.append(a)
        if len(clean) >= MAX_ARTICLES:
            break
    if not clean:
        raise ValueError("at least one headline is required to digest")

    scope = str(label or "Market news").strip()[:60]
    fp_parts = ["v1", scope.lower(), *[str(a.get("article_id") or a.get("url") or a.get("title"))[:48] for a in clean]]
    ref_key = f"digest:{hashlib.sha256('|'.join(fp_parts).encode()).hexdigest()[:16]}"
    model = ai_client.chat_model()
    if not force:
        cached = store.get_ai_cache(owner, CACHE_KIND, ref_key, model)
        if cached:
            return {**cached, "cached": True}

    sources_map: dict[str, dict[str, Any]] = {}
    lines: list[str] = [f"News view: {scope} ({len(clean)} headlines)"]
    for i, a in enumerate(clean, 1):
        sid = f"N{i}"
        pub = str(a.get("published_at") or "")[:16]
        src = str(a.get("source") or "News").strip()
        title = str(a.get("title") or "").strip()
        summ = str(a.get("summary") or "").strip()[:200]
        tickers = [str(t).upper() for t in (a.get("tickers") or []) if t][:5]
        sources_map[sid] = {"id": sid, "kind": "news", "label": src, "title": title, "url": str(a.get("url") or ""), "at": pub}
        t_str = f" [{','.join(tickers)}]" if tickers else ""
        lines.append(f"[{sid}] ({pub}, {src}){t_str}: {title}" + (f" — {summ}" if summ else ""))

    raw = ai_client.chat_json(
        [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": "\n".join(lines)},
        ],
        model=model,
        session_id=f"alphadesk-newsdigest-{ref_key[-8:]}",
        max_tokens=1800,
    )
    if not raw or not isinstance(raw.get("overview"), str) or not raw["overview"].strip():
        raise ai_client.AIError("the model returned no news digest")

    used_ids: list[str] = []
    themes: list[dict[str, Any]] = []
    for row in raw.get("themes") or []:
        if not isinstance(row, dict):
            continue
        detail = str(row.get("detail") or "").strip()
        sids = [str(x).strip().upper() for x in (row.get("source_ids") or []) if str(x).strip().upper() in sources_map]
        if not detail or not sids:
            continue
        ticks = [str(t).upper().strip() for t in (row.get("tickers") or []) if str(t).strip()][:6]
        themes.append({
            "theme": str(row.get("theme") or "Theme").strip(),
            "detail": detail,
            "tickers": ticks,
            "source_ids": sids,
        })
        for sid in sids:
            if sid not in used_ids:
                used_ids.append(sid)
        if len(themes) >= 5:
            break

    result = {
        "label": scope,
        "article_count": len(clean),
        "overview": raw["overview"].strip(),
        "themes": themes,
        "sources": [sources_map[sid] for sid in used_ids if sid in sources_map],
        "model": model,
    }
    store.set_ai_cache(owner, CACHE_KIND, ref_key, model, result)
    return {**result, "cached": False}
