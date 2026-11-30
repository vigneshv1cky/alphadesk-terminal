"""The sell side on ONE symbol — the consensus rating and its distribution,
the price-target range, the recent rating changes and the short-interest
report — each from whichever vendor the user connected carries it
(2026-09-13).

Vendors split these very differently: Finnhub's free key has the rating
distribution but not targets or changes; Alpha Vantage's free overview has
the counts and the mean target; the full set is on paid plans. So the view
is assembled section by section, and a section no connected vendor serves
carries the prompt for the key that would, instead of silently vanishing.
Nothing here scores the analysts or ranks the firms.
"""

from __future__ import annotations

import logging
from datetime import date, datetime

from alphadesk.providers.base import NeedsKey

log = logging.getLogger("alphadesk.analysts")

SECTIONS = ("analyst_ratings", "price_targets", "rating_changes", "short_interest")

#: A firm whose newest rating action is older than this still counts in a
#: consensus, but has not restated its view in that long.
ACTIVE_RATING_DAYS = 365


def rating_activity(changes: list[dict], today: date | None = None) -> dict:
    """Which firms in the rating changes acted in the last ACTIVE_RATING_DAYS
    (2026-11-30): a consensus keeps a rating until the firm drops coverage,
    so OTLY's "5 ratings" stood on firms that last acted in 2025 while only
    Barclays and BNP Paribas had acted since. Counted over the changes on
    file (newest first), so a firm whose last action is older than the
    oldest change kept is not seen. Pure but for today."""
    today = today or datetime.now().date()
    newest: dict[str, str] = {}
    for c in changes:
        firm, day = (c.get("firm") or "").strip(), c.get("date") or ""
        if firm and day and day > newest.get(firm, ""):
            newest[firm] = day
    active = []
    for firm, day in sorted(newest.items(), key=lambda kv: kv[1], reverse=True):
        try:
            if (today - date.fromisoformat(day[:10])).days <= ACTIVE_RATING_DAYS:
                active.append(firm)
        except ValueError:
            continue
    return {"firms": len(newest), "active": active, "active_days": ACTIVE_RATING_DAYS}


def analyst_view(symbol: str) -> dict:
    """{symbol, recommendation, distribution, targets, changes,
    short_interest, sources, needs}. Raises NeedsKey only when not one
    section has a connected vendor."""
    from alphadesk.providers import get_prices
    router = get_prices()
    sym = symbol.upper()
    got: dict = {}
    sources: dict = {}
    needs: dict = {}
    refused: list[str] = []
    failed: dict[str, str] = {}
    for section in SECTIONS:
        try:
            got[section] = router.ask(section, sym)
            sources[section] = router.answered_by
        except NeedsKey as exc:
            got[section] = None
            needs[section] = exc.prompt()
            refused += [v for v in exc.refused if v not in refused]
            failed.update(exc.failed)
    if all(v is None for v in got.values()):
        # Said with what happened (2026-10-03): the reader's vendors may all be
        # connected and simply carry nothing for a small company, which must
        # not read as a missing key.
        raise NeedsKey("analyst_ratings", refused=refused, signed_in=router.uid is not None,
                       connected=list(router.vendors), failed=failed)
    ratings = got["analyst_ratings"] or {}
    quote = router.get("quote", sym) or {}
    t = got["price_targets"] or {}
    return {
        "symbol": sym,
        "recommendation": ratings.get("recommendation") or {"mean": None, "key": None, "analysts": None},
        "distribution": ratings.get("distribution") or [],
        "targets": {"current": quote.get("price"), "low": t.get("low"), "mean": t.get("mean"),
                    "median": t.get("median"), "high": t.get("high"), "analysts": t.get("analysts"),
                    "recent_window": t.get("recent_window"), "recent_count": t.get("recent_count"),
                    "recent_mean": t.get("recent_mean"), "recent_firms": t.get("recent_firms") or []},
        "changes": got["rating_changes"] or [],
        "rating_activity": rating_activity(got["rating_changes"] or []),
        "short_interest": got["short_interest"] or {"shares_short": None, "prior_month": None, "days_to_cover": None,
                                                    "pct_float": None, "float_shares": None, "as_of": None},
        "sources": sources,
        "needs": needs,
    }
