"""SEC Form 4 insider trades, read straight from EDGAR.

Replaces an `openbb-sec` dependency that existed for this one feature. Two
reasons to drop it: openbb-core/openbb-sec are AGPL-3.0-only while this project
is MIT (see docs/data-sources.md), and pulling a provider framework in to parse
one well-defined XML schema was never a good trade — `ingest/edgar.py` already
talks to SEC directly and this is ~120 lines against that.

Two things about Form 4 that are easy to get wrong:

  1. `primaryDocument` in the submissions JSON points at the XSL-RENDERED view
     (`xslF345X06/form4.xml`), which is HTML, not the data. The raw XML sits in
     the same folder under the bare filename — strip the `xsl*/` prefix.
  2. A Form 4 carries BOTH non-derivative (ordinary shares) and derivative
     (options, RSUs) tables. Only the first answers "did an insider buy or sell
     stock"; derivative rows are grant and exercise bookkeeping and would swamp
     the signal.

Institutional ownership (13F) is deliberately NOT here — Form 13F is filed BY a
manager listing THEIR holdings, so it cannot answer "who holds this stock".
Ownership comes from the user's vendor that carries it (ingest/ownership.py).
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
import xml.etree.ElementTree as ET

from alphadesk.config import OWNERSHIP_TTL_S

log = logging.getLogger("alphadesk.insider")

_PLAN_10B5_1_RE = re.compile(r"\b10b5[- ]?1\b", re.I)
_PLAN_HINT_RE = re.compile(r"\b(trading\s+plan|automatic|pre-?arranged|pre-?scheduled|rule\s+10b|written\s+plan|adopted\s+on)\b", re.I)


def _classify_10b5_1(code: str, aff_10b5_1: bool, footnote: str) -> tuple[bool | None, str | None]:
    """TAG 10B5-1 VS DISCRETIONARY TRADES (2026-12-13):
    1. Non-open-market codes (A/F/M/G/C/X) are compensation/tax mechanics.
    2. For open-market purchases/sales (P/S), check the SEC's official
       <aff10b5One> checkbox first, then an explicit '10b5-1' mention in the
       referenced Form 4 footnotes.
    3. For ambiguous footnotes that mention a trading plan or pre-scheduled
       instruction without naming '10b5-1', ask OpenCode Go's Jev 1.14
       decision model (cached by footnote hash) when an AI key is configured."""
    if code not in ("P", "S"):
        return False, "compensation"
    if aff_10b5_1:
        return True, "sec_checkbox"
    if footnote and _PLAN_10B5_1_RE.search(footnote):
        return True, "footnote"
    if footnote and _PLAN_HINT_RE.search(footnote):
        from alphadesk import ai_client
        if ai_client.enabled():
            from alphadesk.ledger import store
            ref = hashlib.sha1(footnote[:2000].encode("utf-8", "ignore")).hexdigest()[:20]
            model = ai_client.decision_model()
            cached = store.get_ai_cache("shared", "form4_10b5_1", ref, model)
            if cached is not None:
                is_plan = bool(cached.get("is_10b5_1"))
                return is_plan, ("ai_footnote" if is_plan else "discretionary")
            try:
                dec = ai_client.decide(
                    footnote[:2000],
                    {"is_10b5_1": {
                        "type": "noul",
                        "instructions": "Does this SEC Form 4 footnote state that the stock trade was executed under a pre-scheduled automatic trading plan (such as a Rule 10b5-1 plan)?",
                    }},
                )
                score = ((dec or {}).get("is_10b5_1") or {}).get("noul")
                if isinstance(score, (int, float)):
                    is_plan = score >= 0.65
                    store.set_ai_cache("shared", "form4_10b5_1", ref, model, {"is_10b5_1": is_plan, "score": score})
                    return is_plan, ("ai_footnote" if is_plan else "discretionary")
            except Exception as exc:
                log.debug("form4 10b5-1 decision skipped: %s", exc)
    return False, "discretionary"

_cache_lock = threading.Lock()
_insider_cache: dict[str, tuple[float, list[dict] | None]] = {}

# Transaction codes worth naming. P/S are open-market buys and sells — the ones
# a "did an insider buy" question actually means. A and F are compensation
# mechanics that look like trades but are not discretionary.
_CODE_MEANING = {
    "P": "open-market purchase",
    "S": "open-market sale",
    "A": "grant or award",
    "F": "shares withheld for tax",
    "M": "option exercise",
    "G": "gift",
    "D": "disposition to issuer",
    "C": "conversion",
    "X": "option exercise (in-the-money)",
}


def _text(node, path: str) -> str:
    if node is None:
        return ""
    return (node.findtext(path) or "").strip()


def _num(node, path: str) -> float | None:
    raw = _text(node, path)
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _parse_form4(raw: bytes, filing_date: str, url: str) -> list[dict]:
    """One Form 4 XML -> its non-derivative transactions."""
    root = ET.fromstring(raw)
    issuer = _text(root, "issuer/issuerName")
    symbol = _text(root, "issuer/issuerTradingSymbol").upper()
    owner = _text(root, "reportingOwner/reportingOwnerId/rptOwnerName")
    rel = root.find("reportingOwner/reportingOwnerRelationship")
    is_dir = _text(rel, "isDirector") in ("1", "true")
    is_off = _text(rel, "isOfficer") in ("1", "true")
    is_ten = _text(rel, "isTenPercentOwner") in ("1", "true")
    title = _text(rel, "officerTitle")
    aff_10b5_1 = _text(root, "aff10b5One").lower() in ("1", "true")
    footnotes: dict[str, str] = {}
    for fn in root.findall("footnotes/footnote"):
        fid = (fn.attrib.get("id") or "").strip()
        ftxt = " ".join("".join(fn.itertext()).split())
        if fid and ftxt:
            footnotes[fid] = ftxt

    out = []
    for tx in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
        code = _text(tx, "transactionCoding/transactionCode")
        shares = _num(tx, "transactionAmounts/transactionShares/value")
        price = _num(tx, "transactionAmounts/transactionPricePerShare/value")
        acq_disp = _text(tx, "transactionAmounts/transactionAcquiredDisposedCode/value")
        tx_fn_ids = [el.attrib.get("id", "").strip() for el in tx.findall(".//footnoteId") if el.attrib.get("id")]
        seen_fn: set[str] = set()
        tx_notes = []
        for fid in tx_fn_ids:
            if fid not in seen_fn and fid in footnotes:
                seen_fn.add(fid)
                tx_notes.append(footnotes[fid])
        note_text = " ".join(tx_notes)[:600]
        plan_10b5_1, plan_basis = _classify_10b5_1(code, aff_10b5_1, note_text)
        out.append({
            "symbol": symbol,
            "company_name": issuer,
            "filing_date": filing_date,
            "transaction_date": _text(tx, "transactionDate/value"),
            "owner_name": owner,
            "owner_title": title or None,
            "director": is_dir,
            "officer": is_off,
            "ten_percent_owner": is_ten,
            "security_type": _text(tx, "securityTitle/value"),
            "transaction_code": code,
            "transaction_type": _CODE_MEANING.get(code, code),
            # A = acquired, D = disposed. Spelled out because a one-letter code
            # in an AI answer is not something a reader can check.
            "acquisition_or_disposition": (
                "acquired" if acq_disp == "A" else "disposed" if acq_disp == "D" else acq_disp
            ),
            "securities_transacted": shares,
            "transaction_price": price,
            "transaction_value": round(shares * price, 2) if (shares and price) else None,
            "securities_owned_after": _num(
                tx, "postTransactionAmounts/sharesOwnedFollowingTransaction/value"),
            "plan_10b5_1": plan_10b5_1,
            "plan_basis": plan_basis,
            "footnote": note_text or None,
            "filing_url": url,
        })
    return out


def get_insider_trades(symbol: str, limit: int = 20) -> list[dict] | None:
    """Recent Form 4 activity for a symbol, newest first.

    Best-effort and cached: returns None on any failure (no CIK, SEC outage,
    unparseable filing) so one dead source degrades a single research section
    rather than the request.
    """
    sym = symbol.upper()
    with _cache_lock:
        hit = _insider_cache.get(sym)
        if hit and time.time() - hit[0] < OWNERSHIP_TTL_S:
            return hit[1]

    out: list[dict] | None = None
    try:

        from alphadesk.ingest import edgar
        cik10 = edgar.cik_for(sym)
        if not cik10:
            raise ValueError(f"no CIK for {sym}")
        cik_int = str(int(cik10))
        data = edgar.get_json(edgar._SUBMISSIONS_URL.format(cik10=cik10))
        recent = (data.get("filings") or {}).get("recent") or {}
        forms = recent.get("form") or []

        rows: list[dict] = []
        # EACH FORM 4 IS PARSED ONCE AND KEPT (2026-10-07): a filing never
        # changes, and each was its own paced SEC request every time a symbol
        # was asked about — up to twenty, again after every restart.
        from alphadesk.ledger import store
        accs = [recent["accessionNumber"][i] for i, form in enumerate(forms) if form == "4"]
        try:
            kept = store.insider_form4_get(accs)
        except Exception as exc:
            log.debug("kept form 4s unreadable: %s", exc)
            kept = {}
        # Each new Form 4 is its own HTTP fetch, so cap how many we open rather
        # than walking hundreds of filings for one research section.
        for i, form in enumerate(forms):
            if form != "4":
                continue
            acc = recent["accessionNumber"][i]
            # Upgrade legacy cached Form 4s stored before 10b5-1 tagging
            # (2026-12-13) once; empty filings and already-tagged rows stay cached.
            if acc in kept and all("plan_basis" in r for r in kept[acc]):
                rows.extend(kept[acc])
                if len(rows) >= limit:
                    break
                continue
            # The XSL view directory is a rendering, not the data — see module
            # docstring. The bare filename in the same folder is the XML.
            doc = (recent["primaryDocument"][i] or "").split("/")[-1]
            if not doc.endswith(".xml"):
                continue
            url = edgar._ARCHIVE_URL.format(
                cik=cik_int, accession_nodash=acc.replace("-", ""), doc=doc)
            try:
                parsed = _parse_form4(edgar._get(url), recent["filingDate"][i], url)
            except Exception as exc:
                log.debug("form 4 parse failed (%s): %s", url, exc)
                continue                              # not kept: asked again next time
            try:
                store.insider_form4_put(acc, sym, parsed)
            except Exception as exc:
                log.debug("form 4 %s not kept: %s", acc, exc)
            rows.extend(parsed)
            if len(rows) >= limit:
                break
        out = rows[:limit] or None
    except Exception as exc:
        log.debug("insider trades failed %s: %s", sym, exc)

    with _cache_lock:
        _insider_cache[sym] = (time.time(), out)
    return out
