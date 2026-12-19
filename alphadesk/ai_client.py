"""Thin, settings-only AI client for OpenCode Go or any OpenAI-compatible API
(2026-12-13, the owner: on-demand Plain English news reader, press-release
earnings fallback, citation-verified Exhibit 99.1 extraction, and remote
embeddings to remove the 2.5 GB local PyTorch footprint).

OFF BY DEFAULT: when ALPHADESK_AI_API_KEY is absent every caller degrades
cleanly to the existing deterministic/local code path. Zero new Python
dependencies — uses the standard library's urllib with bounded timeouts,
honest user agent, and a stable session header.

Defaults point at OpenCode Go (verified 2026-12-13 against
https://opencode.ai/inference/go/v1/models):
  - Chat completions: https://opencode.ai/inference/go/openai/v1 (deepseek-v4.1-flash)
  - Embeddings:       https://opencode.ai/inference/go/openai/v1 (qwen3-embedding-8b)
  - Decision models:  https://opencode.ai/inference/go/systemone/v1 (jev-1.14)

Override ALPHADESK_AI_BASE_URL / ALPHADESK_AI_MODEL / ALPHADESK_AI_EMBED_MODEL
to switch to OpenCode Console pay-as-you-go or any other OpenAI-compatible
provider without code changes.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any

log = logging.getLogger("alphadesk.ai")

USER_AGENT = "AlphaDesk/1.0 (market research terminal)"
DEFAULT_BASE_URL = "https://opencode.ai/inference/go/openai/v1"
# Two-tier defaults on OpenCode Go (benchmarked 2026-12-13):
#   - Fast tier (`chat_model`): GPT-6 Luna (~2.0s, $0.10/$0.50 per 1M, 272K context)
#     for Plain English news, Why moving, follow-up Q&A and PR fallback.
#   - Deep tier (`deep_model`): Kimi K3.1 Pro (~3.8s, $60/mo Go allowance, zero
#     retention, tuned for financial research) for Company briefs, SEC filings,
#     Exhibit 99.1 extraction and Earnings call transcript takeaways.
DEFAULT_CHAT_MODEL = "deepseek-v4.1-flash-fast"
DEFAULT_BG_MODEL = "deepseek-v4.1-flash"
DEFAULT_DEEP_MODEL = "deepseek-v4.1-flash"
DEFAULT_EMBED_MODEL = "qwen3-embedding-8b"
DEFAULT_DECISION_URL = "https://opencode.ai/inference/go/systemone/v1"
DEFAULT_DECISION_MODEL = "jev-1.14"

CHAT_TIMEOUT_S = 45.0
EMBED_TIMEOUT_S = 20.0
EMBED_BATCH = 32


class AIError(RuntimeError):
    """Raised when the configured AI endpoint refuses or fails a request."""


def api_key() -> str:
    return (os.environ.get("ALPHADESK_AI_API_KEY") or "").strip()


def enabled() -> bool:
    """True when an AI API key is configured in the server's settings."""
    return bool(api_key())


def base_url() -> str:
    return (os.environ.get("ALPHADESK_AI_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/")


def chat_model() -> str:
    return (os.environ.get("ALPHADESK_AI_MODEL") or DEFAULT_CHAT_MODEL).strip()


def background_model() -> str:
    """High-quota model for background auto-triggered Radar briefs
    ($100/mo Go, $200/mo Go Plus, 0-day ZDR, ~10x runway vs Fast)."""
    return (os.environ.get("ALPHADESK_AI_BG_MODEL") or DEFAULT_BG_MODEL).strip()


def deep_model() -> str:
    """Flagship model for dense financial documents & multi-source synthesis
    (Company brief, SEC filings, Exhibit 99.1, Earnings transcripts)."""
    return (os.environ.get("ALPHADESK_AI_DEEP_MODEL") or DEFAULT_DEEP_MODEL).strip()


def embed_model() -> str:
    return (os.environ.get("ALPHADESK_AI_EMBED_MODEL") or DEFAULT_EMBED_MODEL).strip()


def decision_url() -> str:
    return (os.environ.get("ALPHADESK_AI_DECISION_URL") or DEFAULT_DECISION_URL).strip().rstrip("/")


def decision_model() -> str:
    return (os.environ.get("ALPHADESK_AI_DECISION_MODEL") or DEFAULT_DECISION_MODEL).strip()


def reasoning_effort() -> str:
    """Default 'low' (measured 2026-12-13: cuts GLM-5.3-Flash from 14.9s to
    2.0s on an 18K-char 8-K with identical verified output). Set to 'off' to
    omit the field."""
    return (os.environ.get("ALPHADESK_AI_REASONING_EFFORT") or "low").strip().lower()


def embed_enabled() -> bool:
    """True when remote embeddings may be used. Controlled by
    ALPHADESK_EMBED_BACKEND: auto (default: remote whenever an AI key is set),
    remote, local, or off."""
    if not enabled():
        return False
    mode = (os.environ.get("ALPHADESK_EMBED_BACKEND") or "auto").strip().lower()
    return mode in ("auto", "remote", "on", "1", "true")


def _post_json(url: str, body: dict[str, Any], *, timeout: float, session_id: str | None = None) -> dict[str, Any]:
    key = api_key()
    if not key:
        raise AIError("ALPHADESK_AI_API_KEY is not set")
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    if session_id:
        headers["x-opencode-session"] = session_id
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:200]
        except Exception:
            pass
        raise AIError(f"AI endpoint answered HTTP {exc.code}: {detail}") from exc
    except Exception as exc:
        raise AIError(f"AI request failed: {exc}") from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise AIError("AI endpoint returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise AIError("AI endpoint returned unexpected payload")
    return data


def chat(
    messages: list[dict[str, str]],
    *,
    model: str | None = None,
    session_id: str = "alphadesk-reader",
    max_tokens: int = 900,
    temperature: float = 0.1,
    json_mode: bool = False,
    effort: str | None = None,
) -> str:
    """Run one OpenAI-compatible chat completion and return its text content."""
    use_effort = reasoning_effort() if effort is None else effort
    use_reasoning = bool(use_effort and use_effort not in ("off", "false", "0", "none"))
    # Reasoning models count internal thinking tokens against `max_tokens`
    # (2026-12-17, caught on FBYD with DeepSeek V4.1 Flash Fast spending all
    # 1,400 tokens on reasoning -> finish_reason="length", content=""). Raising
    # the floor costs $0 when the model finishes early and prevents empty
    # responses on long prompts.
    eff_max = max(max_tokens, 3200) if use_reasoning else max_tokens
    payload: dict[str, Any] = {
        "model": model or chat_model(),
        "messages": messages,
        "max_tokens": eff_max,
        "temperature": temperature,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if use_effort and use_effort not in ("off", "false", "0"):
        payload["reasoning_effort"] = use_effort
    t0 = time.monotonic()
    try:
        data = _post_json(f"{base_url()}/chat/completions", payload, timeout=CHAT_TIMEOUT_S, session_id=session_id)
    except AIError as exc:
        if "reasoning_effort" in payload and ("HTTP 400" in str(exc) or "HTTP 422" in str(exc)):
            payload.pop("reasoning_effort", None)
            data = _post_json(f"{base_url()}/chat/completions", payload, timeout=CHAT_TIMEOUT_S, session_id=session_id)
        else:
            raise
    choices = data.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        raise AIError("AI response contained no choices")
    msg = choices[0].get("message") or {}
    text = (msg.get("content") or "").strip()
    if not text:
        # Auto-retry once without reasoning tokens if the model exhausted
        # max_tokens inside reasoning_content (finish_reason == "length").
        log.warning("ai_client empty content on %s (finish=%s, session=%s) — retrying without reasoning",
                    payload["model"], choices[0].get("finish_reason"), session_id)
        retry_payload = {**payload, "max_tokens": max(eff_max * 2, 4096), "reasoning_effort": "none"}
        try:
            data2 = _post_json(f"{base_url()}/chat/completions", retry_payload, timeout=CHAT_TIMEOUT_S, session_id=session_id)
        except AIError as exc:
            if "HTTP 400" in str(exc) or "HTTP 422" in str(exc):
                retry_payload.pop("reasoning_effort", None)
                data2 = _post_json(f"{base_url()}/chat/completions", retry_payload, timeout=CHAT_TIMEOUT_S, session_id=session_id)
            else:
                raise
        c2 = data2.get("choices") or []
        msg2 = (c2[0].get("message") or {}) if (c2 and isinstance(c2[0], dict)) else {}
        text = (msg2.get("content") or "").strip()
        if not text:
            raise AIError("AI response was empty")
    elapsed = time.monotonic() - t0
    # Thinking/deep models naturally run ~15-25s; only warn on genuine stalls
    # (>= 35s), while keeping a tighter >= 12s bar for interactive fast calls.
    slow_bar = 35.0 if payload["model"] in (background_model(), deep_model()) else 12.0
    if elapsed >= slow_bar:
        log.warning("ai_client slow call: %.1fs model=%s session=%s", elapsed, payload["model"], session_id)
    return text


_FENCE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```\s*$", re.S | re.I)


def extract_json(text: str) -> dict[str, Any] | None:
    """Parse a JSON object from model output, tolerating markdown fences or
    surrounding prose. Pure."""
    s = (text or "").strip()
    if not s:
        return None
    m = _FENCE.match(s)
    if m:
        s = m.group(1).strip()
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except ValueError:
        pass
    lo, hi = s.find("{"), s.rfind("}")
    if lo >= 0 and hi > lo:
        try:
            obj = json.loads(s[lo:hi + 1])
            return obj if isinstance(obj, dict) else None
        except ValueError:
            return None
    return None


def chat_json(
    messages: list[dict[str, str]],
    *,
    model: str | None = None,
    session_id: str = "alphadesk-extract",
    max_tokens: int = 900,
    effort: str | None = None,
) -> dict[str, Any] | None:
    """Ask for a structured JSON object, falling back if the server rejects
    response_format."""
    try:
        text = chat(messages, model=model, session_id=session_id, max_tokens=max_tokens,
                    temperature=0.0, json_mode=True, effort=effort)
    except AIError as exc:
        if "HTTP 400" in str(exc) or "HTTP 422" in str(exc):
            text = chat(messages, model=model, session_id=session_id, max_tokens=max_tokens,
                        temperature=0.0, json_mode=False, effort=effort)
        else:
            raise
    return extract_json(text)


def decide(state: str, questions: dict[str, dict[str, Any]], *, model: str | None = None) -> dict[str, Any] | None:
    """OpenCode Go's System One decision endpoint (explicitly permitted from
    any script or application without coding-agent session restrictions)."""
    if not enabled():
        return None
    payload = {"model": model or decision_model(), "state": state, "questions": questions}
    data = _post_json(f"{decision_url()}/systemone", payload, timeout=CHAT_TIMEOUT_S)
    answers = data.get("answers") or data.get("results") or data.get("output") or data
    return answers if isinstance(answers, dict) else None


def _normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec))
    return [x / norm for x in vec] if norm > 0 else vec


def embed(texts: list[str], *, model: str | None = None) -> list[list[float]] | None:
    """Return L2-normalized embedding vectors for `texts` via the remote
    OpenAI-compatible embeddings endpoint. Batched cleanly."""
    if not embed_enabled() or not texts:
        return None
    out: list[list[float]] = []
    use_model = model or embed_model()
    for start in range(0, len(texts), EMBED_BATCH):
        chunk = [t[:2000] if t else " " for t in texts[start:start + EMBED_BATCH]]
        data = _post_json(
            f"{base_url()}/embeddings",
            {"model": use_model, "input": chunk},
            timeout=EMBED_TIMEOUT_S,
        )
        rows = data.get("data") or []
        if len(rows) != len(chunk):
            raise AIError(f"embeddings length mismatch ({len(rows)} vs {len(chunk)})")
        rows.sort(key=lambda r: int(r.get("index", 0)))
        for r in rows:
            vec = r.get("embedding")
            if not isinstance(vec, list) or not vec:
                raise AIError("embedding row missing vector")
            out.append(_normalize([float(x) for x in vec]))
    return out


_QUOTE_TRANS = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-", "\u00a0": " ",
})


def _norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").translate(_QUOTE_TRANS).strip().lower())


def quote_in_text(quote: str | None, source_text: str | None, *, min_chars: int = 3) -> bool:
    """VERBATIM CITATION CHECK (2026-12-13): every extracted earnings figure,
    press-release date quote or jargon term must actually appear in the source
    document after whitespace and punctuation normalization. Pure."""
    q = _norm_text(quote or "")
    src = _norm_text(source_text or "")
    if len(q) < min_chars or not src:
        return False
    return q in src
