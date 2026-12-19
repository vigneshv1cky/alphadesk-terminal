"""AI VERIFIER & AUDIT LOG (2026-12-17, the owner: "another AI that verifies,
finds problems in the information given by AI and logs it").

Two complementary verification layers that NEVER slow down the user:
  1. Deterministic rule checks (0 ms, $0, runs on every generated brief):
     - Buy/sell/hold advice or price-target leaks
     - Claiming "no SEC filing" when a fresh SEC 6-K/8-K excerpt was supplied
     - Quote-page spam cited as news
     - Ungrounded dollar/percentage figures absent from the input sources
     - Missing citations or missing ET timing on mover briefs
  2. Independent cross-model LLM auditor (async 1-worker background pool,
     40 audits/hour cap, ALPHADESK_AI_AUDIT=off kill switch):
     - Always uses a DIFFERENT model from the writer (Kimi K3.1 Pro audits
       DeepSeek Fast outputs; DeepSeek Fast audits Kimi Pro outputs; override
       via ALPHADESK_AI_AUDIT_MODEL)
     - Compares the generated brief directly against the raw input sources
       and logs concrete factual errors, missed catalysts, or timing mismatches
       into `ai_audit_log`.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from alphadesk import ai_client
from alphadesk.ledger import store

log = logging.getLogger("alphadesk.ai_audit")

MAX_AUDITS_PER_HOUR = 6

_lock = threading.Lock()
_executor: ThreadPoolExecutor | None = None
_hour_history: dict[str, deque[float]] = {}

# Always forbidden: imperative / first-person investment advice.
_DIRECT_ADVICE_RE = re.compile(
    r"\b(?:should\s+(?:buy|sell|short|hold)|"
    r"recommend(?:s|ed|ing)?\s+(?:buying|selling|holding|a\s+buy|a\s+sell)|"
    r"we\s+rate\s+\w+\s+(?:buy|sell|outperform)|"
    r"good\s+time\s+to\s+(?:buy|sell)|guaranteed\s+to\s+(?:rise|fall))\b",
    re.I,
)

# Third-party Wall Street rating labels: allowed when faithfully quoting a
# headline/analyst note present in `source_text`, flagged only if invented.
_RATING_LABEL_RE = re.compile(
    r"\b(?:strong\s+buy|strong\s+sell|buy\s+rating|sell\s+rating)\b",
    re.I,
)

_NO_FILING_RE = re.compile(
    r"\bno\s+(?:new|fresh|recent)\s+(?:press\s+release\s+or\s+)?sec\s+filing\b",
    re.I,
)

_MONEY_RE = re.compile(r"\$\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(trillion|billion|million|thousand|[TBMK]\b)?", re.I)
_PCT_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*%")

_AUDITOR_SYSTEM = """You are an independent financial fact-checking auditor inspecting an AI-generated market brief strictly against the raw source records that were handed to the writer.

Check ONLY for real, concrete problems:
1. `factual_error`: a number, date, direction, company name, or event in the brief contradicts the raw sources.
2. `unsupported_claim`: the brief invents a figure, catalyst, or quote not present anywhere in the raw sources.
3. `missed_catalyst`: the raw sources contain a clear fresh SEC filing, earnings release, deal, or Form 4 insider event that the brief overlooked or falsely claimed did not exist.
4. `timing_mismatch`: the brief calls an older event "today" or misstates when the news landed vs. when the stock moved.
5. `advice_leak`: the brief gives buy/sell/hold advice, price targets, or stock picks.

Do NOT nitpick phrasing, style, or rounding (e.g. "$42.6 million" vs "$42.6M" or "59%" vs "59.0%" is fine). If the brief is faithful to the sources, return `verdict: "pass"` and an empty `issues` list.

Return ONLY a JSON object:
{
  "verdict": "pass" | "warn" | "fail",
  "issues": [
    {"severity": "high" | "medium" | "low", "category": "factual_error"|"unsupported_claim"|"missed_catalyst"|"timing_mismatch"|"advice_leak", "detail": "one concise concrete sentence"}
  ]
}
"""


def llm_audit_enabled() -> bool:
    """True when AI is configured and ALPHADESK_AI_AUDIT is not switched off."""
    if not ai_client.enabled():
        return False
    raw = (os.environ.get("ALPHADESK_AI_AUDIT") or "on").strip().lower()
    return raw not in ("0", "off", "false", "no")


def pick_auditor_model(writer_model: str) -> str:
    """Choose an auditor model independent from `writer_model`. Pure."""
    override = (os.environ.get("ALPHADESK_AI_AUDIT_MODEL") or "").strip()
    if override:
        return override
    deep = ai_client.deep_model()
    fast = ai_client.chat_model()
    if (writer_model or "").strip().lower() == deep.lower():
        return fast
    return deep


def _extract_prose(output: dict[str, Any]) -> str:
    parts: list[str] = []
    for k in ("summary", "answer", "overview", "setup_summary", "headline", "one_liner",
              "how_it_makes_money", "why_direction", "why_moved", "timing", "plain_english"):
        v = output.get(k)
        if isinstance(v, str) and v.strip():
            parts.append(v.strip())
    for k in ("bullets", "drivers", "watchpoints", "risks", "themes", "events", "by_symbol",
              "what_changed", "bull_drivers", "bear_drivers", "key_facts"):
        rows = output.get(k)
        if isinstance(rows, list):
            for r in rows:
                if isinstance(r, str):
                    parts.append(r)
                elif isinstance(r, dict):
                    for fk in ("text", "detail", "fact", "why_it_matters"):
                        fv = r.get(fk)
                        if isinstance(fv, str) and fv.strip():
                            parts.append(fv.strip())
    return "\n".join(parts)


def _num_in_source(num_str: str, source_norm: str) -> bool:
    """Check whether a printed figure (allowing 1-decimal rounding / commas)
    appears in `source_norm`."""
    clean = num_str.replace(",", "").lstrip("+")
    if clean in source_norm:
        return True
    try:
        val = abs(float(clean))
    except ValueError:
        return True
    # Ignore small integers (e.g. 5 sessions, 20-day, 10%, 100%) often phrased in prose
    if val in (0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 7.0, 10.0, 14.0, 20.0, 30.0, 100.0):
        return True
    for fmt in (f"{val:.0f}", f"{val:.1f}", f"{val:.2f}", f"{val:,.0f}", f"{val:,.1f}", f"{val:,.2f}"):
        if fmt in source_norm:
            return True
    return False


_ANALYST_ATTR_RE = re.compile(
    r"\b(?:initiat\w*|upgrad\w*|downgrad\w*|reiterat\w*|maintain\w*|reaffirm\w*|"
    r"assign\w*|analyst\w*|brokerage|coverage|price\s+target)\b",
    re.I,
)


def deterministic_checks(
    kind: str,
    symbol: str,
    output: dict[str, Any],
    source_text: str,
) -> list[dict[str, str]]:
    """Fast, zero-cost rule-based verifier checking advice leaks, missed fresh
    SEC filings, quote-page spam citations, ungrounded numbers, and structural
    completeness. Pure."""
    issues: list[dict[str, str]] = []
    prose = _extract_prose(output)
    src = source_text or ""
    src_norm = src.replace(",", "")

    # 1. Investment advice / trade call leak (distinguishing direct advice
    #    from faithfully quoting an analyst rating present in `source_text`).
    m_adv = _DIRECT_ADVICE_RE.search(prose)
    if m_adv:
        issues.append({
            "severity": "high",
            "category": "advice_leak",
            "detail": f"Brief contained investment-advice wording: '{m_adv.group(0)}'.",
        })
    else:
        src_lower = src.lower()
        for m_rat in _RATING_LABEL_RE.finditer(prose):
            phrase = m_rat.group(0)
            if phrase.lower() in src_lower:
                continue
            # Allow faithful paraphrasing of a third-party analyst action
            # (e.g. headline "initiated at Buy" -> brief "initiated with a Buy
            # rating") when the surrounding prose attributes it to an analyst
            # and the core rating word appears in the source text.
            ctx = prose[max(0, m_rat.start() - 80):min(len(prose), m_rat.end() + 80)]
            core_word = phrase.lower().split()[0]
            if _ANALYST_ATTR_RE.search(ctx) and re.search(rf"\b{re.escape(core_word)}\b", src_lower):
                continue
            issues.append({
                "severity": "high",
                "category": "advice_leak",
                "detail": f"Brief introduced unquoted rating wording: '{phrase}'.",
            })
            break

    # 2. Claimed "no new SEC filing" when a fresh SEC filing with excerpt was provided
    if _NO_FILING_RE.search(prose) and "FRESH (<24h) SEC FILING" in src and "Excerpt:" in src:
        issues.append({
            "severity": "high",
            "category": "missed_catalyst",
            "detail": "Brief stated no fresh SEC filing appeared even though a fresh SEC filing excerpt was provided.",
        })

    # 3. Quote-page spam cited in sources
    try:
        from alphadesk.providers import webnews
        for s in (output.get("sources") or []):
            if isinstance(s, dict) and s.get("kind") == "news":
                if webnews.is_quote_page(s.get("title") or "", s.get("url") or "", s.get("label") or ""):
                    issues.append({
                        "severity": "medium",
                        "category": "quote_spam",
                        "detail": f"Cited a static stock quote page as news: '{(s.get('title') or '')[:80]}'.",
                    })
                    break
    except Exception:
        pass

    # 4. Ungrounded prominent percentages or dollar amounts (check up to 2 flags)
    if src_norm:
        ungrounded: list[str] = []
        for pm in _PCT_RE.finditer(prose):
            raw_p = pm.group(1)
            if not _num_in_source(raw_p, src_norm):
                tok = f"{raw_p}%"
                if tok not in ungrounded:
                    ungrounded.append(tok)
        for mm in _MONEY_RE.finditer(prose):
            raw_m = mm.group(1)
            if not _num_in_source(raw_m, src_norm):
                tok = f"${raw_m}{mm.group(2) or ''}"
                if tok not in ungrounded:
                    ungrounded.append(tok)
        if ungrounded:
            issues.append({
                "severity": "medium",
                "category": "ungrounded_number",
                "detail": f"Figure(s) not directly matched in input sources: {', '.join(ungrounded[:4])}.",
            })

    # 5. Mover-specific completeness checks
    if kind == "why_moving":
        if output.get("has_catalyst") and not (output.get("bullets") or []):
            issues.append({
                "severity": "low",
                "category": "completeness",
                "detail": "Marked has_catalyst=true without any cited supporting bullets.",
            })
        if (output.get("news_count", 0) > 0 or output.get("filing_count", 0) > 0) and not output.get("timing"):
            issues.append({
                "severity": "low",
                "category": "missing_timing",
                "detail": "Mover brief omitted the explicit ET Timing line.",
            })

    return issues


def _verdict_from_issues(issues: list[dict[str, Any]], llm_verdict: str | None = None) -> str:
    sevs = {str(i.get("severity") or "").lower() for i in issues}
    if "high" in sevs or llm_verdict == "fail":
        return "fail"
    if issues or llm_verdict == "warn":
        return "warn"
    return "pass"


def _pool() -> ThreadPoolExecutor:
    global _executor
    with _lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ai-auditor")
        return _executor


def _allow_llm_slot(owner: str) -> bool:
    now = time.time()
    with _lock:
        dq = _hour_history.setdefault(owner, deque())
        cutoff = now - 3600.0
        while dq and dq[0] < cutoff:
            dq.popleft()
        if len(dq) >= MAX_AUDITS_PER_HOUR:
            return False
        dq.append(now)
        return True


def _run_llm_audit(
    owner: str,
    kind: str,
    symbol: str,
    writer_model: str,
    auditor_model: str,
    output: dict[str, Any],
    source_text: str,
    det_issues: list[dict[str, str]],
) -> None:
    issues = list(det_issues)
    llm_verdict: str | None = None
    used_auditor = "rules"
    try:
        brief_json = json.dumps(
            {k: v for k, v in output.items() if k not in ("cached", "model")},
            ensure_ascii=False,
        )[:4_000]
        user_msg = (
            f"Brief kind: {kind} | Symbol: {symbol}\n\n"
            f"RAW INPUT SOURCES GIVEN TO WRITER:\n{(source_text or '')[:10_000]}\n\n"
            f"AI BRIEF GENERATED BY {writer_model}:\n{brief_json}"
        )
        raw = ai_client.chat_json(
            [
                {"role": "system", "content": _AUDITOR_SYSTEM},
                {"role": "user", "content": user_msg},
            ],
            model=auditor_model,
            session_id=f"alphadesk-audit-{kind}-{symbol}",
            max_tokens=450,
            effort="none",
        )
        if isinstance(raw, dict):
            used_auditor = auditor_model
            v = str(raw.get("verdict") or "").strip().lower()
            if v in ("pass", "warn", "fail"):
                llm_verdict = v
            for row in raw.get("issues") or []:
                if not isinstance(row, dict):
                    continue
                detail = str(row.get("detail") or "").strip()
                if not detail:
                    continue
                sev = str(row.get("severity") or "medium").strip().lower()
                if sev not in ("high", "medium", "low"):
                    sev = "medium"
                cat = str(row.get("category") or "factual_error").strip().lower()[:32]
                issues.append({"severity": sev, "category": cat, "detail": detail[:280], "source": "llm"})
    except Exception as exc:
        log.debug("llm audit skipped for %s/%s: %s", kind, symbol, exc)

    verdict = _verdict_from_issues(issues, llm_verdict)
    snippet = str(output.get("summary") or output.get("answer") or output.get("overview")
                  or output.get("setup_summary") or output.get("headline") or "").strip()[:280]
    _emit_audit_log(verdict, kind, symbol, writer_model, used_auditor, issues)
    try:
        store.record_ai_audit(owner, kind, symbol, writer_model, used_auditor, verdict, issues, snippet)
    except Exception as exc:
        log.debug("failed to store ai audit row: %s", exc)


def _emit_audit_log(
    verdict: str, kind: str, symbol: str, writer_model: str, auditor_model: str, issues: list[dict],
) -> None:
    if verdict == "fail":
        summary = "; ".join(f"{i.get('category')}: {i.get('detail')}" for i in issues[:3])[:300]
        log.warning("ai_audit FAIL %s (%s) %s->%s: %s", symbol, kind, writer_model, auditor_model, summary)
    elif verdict == "warn":
        cats = ",".join(str(i.get("category") or "") for i in issues[:3])
        log.info("ai_audit WARN %s (%s) %s->%s [%s]", symbol, kind, writer_model, auditor_model, cats)
    else:
        log.info("ai_audit PASS %s (%s) %s->%s", symbol, kind, writer_model, auditor_model)


def schedule_audit(
    owner: str,
    kind: str,
    symbol: str,
    writer_model: str,
    output: dict[str, Any],
    source_text: str,
    *,
    allow_in_pytest: bool = False,
) -> str:
    """Run instant Layer-1 deterministic checks and (when enabled & within
    hourly cap) dispatch Layer-2 cross-model verification asynchronously.
    Never blocks or raises into the caller."""
    if not owner or not isinstance(output, dict):
        return "pass"
    det_issues = deterministic_checks(kind, symbol, output, source_text)
    for it in det_issues:
        it.setdefault("source", "rules")

    in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST")) and not allow_in_pytest
    run_llm = (not in_pytest) and llm_audit_enabled() and _allow_llm_slot(owner)
    if run_llm:
        auditor_model = pick_auditor_model(writer_model)
        try:
            _pool().submit(
                _run_llm_audit, owner, kind, symbol, writer_model, auditor_model,
                dict(output), source_text, det_issues,
            )
            return _verdict_from_issues(det_issues)
        except Exception as exc:
            log.debug("failed to queue llm audit: %s", exc)

    # Synchronous deterministic log when LLM auditor is off, capped, or in tests.
    verdict = _verdict_from_issues(det_issues)
    snippet = str(output.get("summary") or output.get("answer") or output.get("overview")
                  or output.get("setup_summary") or output.get("headline") or "").strip()[:280]
    _emit_audit_log(verdict, kind, symbol, writer_model, "rules", det_issues)
    try:
        store.record_ai_audit(owner, kind, symbol, writer_model, "rules", verdict, det_issues, snippet)
    except Exception as exc:
        log.debug("failed to store deterministic ai audit: %s", exc)
    return verdict


def reset_state() -> None:
    with _lock:
        _hour_history.clear()
