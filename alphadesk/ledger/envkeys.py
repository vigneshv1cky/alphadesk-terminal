"""Vendor keys from the server's settings (2026-10-03).

For a one-person server the settings file is the natural home of its vendor
keys: rebuild or move the server and the same file gives the same setup. At
start the keys found there are sealed into the account the server acts as —
the one local account, or, with sign-in on and exactly one address on the
allow-list, that address's account — so the Account page and every panel read
them the way they read a key typed in by hand.

Rules, kept deliberately small:
  * Settings ADD OR UPDATE; they never delete. A key removed from the settings
    stays until it is removed on the Account page.
  * A key whose value already matches what is stored is left alone, so a
    restart rewrites nothing.
  * Where a key was changed on the Account page and the settings differ, the
    settings win at the next start. They are the record.
  * Nothing is read from the environment while serving a request: the vault
    stays the only place a request finds a key (alphadesk/ledger/vault.py).

LOCKED MODE (2026-12-12, the owner: "lets stop changing the keys in live app").
With ALPHADESK_KEYS_FROM_SETTINGS on, the settings are not just a place keys
can come from but the ONLY one: the website and the API refuse every change to
a key or a switch, and at each start the stored keys are made to match the
settings, so a key somebody pasted on the site and a vendor later refused
cannot linger. The keyless sources (the free news switches and the scraped
market sources) are named in ALPHADESK_SOURCES_ON. A reader who runs their own
copy leaves it off and keeps the Account page.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger("alphadesk.envkeys")

#: vendor -> (key setting, secret setting) for market data.
PRICES = {"alpaca": ("ALPACA_API_KEY", "ALPACA_SECRET_KEY"), "polygon": ("POLYGON_API_KEY", None),
          "finnhub": ("FINNHUB_API_KEY", None), "alphavantage": ("ALPHAVANTAGE_API_KEY", None),
          "fmp": ("FMP_API_KEY", None)}
#: Finnhub is market data only: its general news feed carries almost no
#: tickers, so as a news key it delivered nothing (2026-09-13).
NEWS = {"polygon": ("POLYGON_API_KEY", None), "alpaca": ("ALPACA_API_KEY", "ALPACA_SECRET_KEY"),
        "fmp": ("FMP_API_KEY", None)}


def locked() -> bool:
    """Whether the settings are the only place keys and switches are changed."""
    return (os.environ.get("ALPHADESK_KEYS_FROM_SETTINGS") or "").strip().lower() in ("1", "on", "true", "yes")


def settings_sources() -> dict[str, str]:
    """The keyless sources the settings switch on, as {name: seam}: the free
    news switches live on the news seam and the scraped market sources on the
    prices seam. A name this build does not know is logged and left out."""
    from alphadesk.providers.scraped import SCRAPED_SOURCES
    from alphadesk.providers.webnews import is_switch
    out: dict[str, str] = {}
    for raw in (os.environ.get("ALPHADESK_SOURCES_ON") or "").split(","):
        name = raw.strip().lower()
        if not name:
            continue
        if is_switch(name):
            out[name] = "news"
        elif name in SCRAPED_SOURCES:
            out[name] = "prices"
        else:
            log.warning("ALPHADESK_SOURCES_ON names %r, which is not a source this build has: left out", name)
    return out


def target_account() -> str | None:
    """The account the settings' keys belong to, or None when there is none to
    give them to: the one local account with sign-in off, or the login's."""
    from alphadesk.app import auth
    from alphadesk.ledger import store
    if not auth.auth_required():
        return store.ensure_local_user()
    row = store.get_user_by_email(auth.login_email()) if auth.login_email() else None
    return row["user_id"] if row else None


def _setting(name: str | None) -> str:
    return (os.environ.get(name) or "").strip() if name else ""


def load(user_id: str) -> dict[str, list[str]]:
    """Seal every key found in the settings into `user_id`. Returns what
    changed and what was already current, as "seam:vendor" names — never a key."""
    from alphadesk.ledger import store, vault
    out: dict[str, list[str]] = {"sealed": [], "current": []}
    for seam, table in (("prices", PRICES), ("news", NEWS)):
        have = {r["provider"]: r for r in store.get_user_keys(user_id, seam)}
        for vendor, (k_env, s_env) in table.items():
            key, secret = _setting(k_env), _setting(s_env)
            if not key:
                continue
            row = have.get(vendor)
            if row is not None:
                try:
                    stored = vault.decrypt(row["config"])
                except vault.VaultError:
                    stored = {}
                if stored.get("api_key") == key and (stored.get("api_secret") or "") == secret:
                    out["current"].append(f"{seam}:{vendor}")
                    continue
            store.set_user_key(user_id, seam, vendor, vault.encrypt({"api_key": key, "api_secret": secret}), key[-4:])
            out["sealed"].append(f"{seam}:{vendor}")
    if out["sealed"]:
        from alphadesk.providers import registry
        registry.forget_user_keys(user_id)
    return out


def reconcile(user_id: str) -> dict[str, list[str]]:
    """LOCKED MODE: make the stored keys and switches match the settings.
    A key or switch stored but not named in the settings is removed, and a
    named switch that is not stored is switched on. What a removal fetched is
    NOT purged: removing a key has not deleted its stories since 2026-10-03.
    Returns what changed, as "seam:name" — never a key.

    A GUARD AGAINST A MISTAKE THAT LOCKS EVERYONE OUT: if the settings name no
    key and no source at all, nothing is removed. A typo in the setting that
    turns the mode on, with the keys forgotten, must not empty the vault."""
    from alphadesk.ledger import store, vault
    out: dict[str, list[str]] = {"removed": [], "switched_on": []}
    wanted: set[tuple[str, str]] = set()
    for seam, table in (("prices", PRICES), ("news", NEWS)):
        for vendor, (k_env, _s_env) in table.items():
            if _setting(k_env):
                wanted.add((seam, vendor))
    switches = settings_sources()
    wanted |= {(seam, name) for name, seam in switches.items()}
    if not wanted:
        log.warning("keys are locked to the settings but the settings name no key and no source: "
                    "nothing was removed (set the keys, or turn the lock off)")
        return out
    for seam in ("prices", "news"):
        for row in store.get_user_keys(user_id, seam):
            if (seam, row["provider"]) not in wanted:
                store.delete_user_key(user_id, seam, row["provider"])
                out["removed"].append(f"{seam}:{row['provider']}")
    for name, seam in switches.items():
        if not any(r["provider"] == name for r in store.get_user_keys(user_id, seam)):
            store.set_user_key(user_id, seam, name,
                               vault.encrypt({"api_key": "", "api_secret": "", "base_url": "", "model": ""}), "")
            out["switched_on"].append(f"{seam}:{name}")
    if out["removed"] or out["switched_on"]:
        from alphadesk.providers import registry
        registry.forget_user_keys(user_id)
    return out


def load_at_start() -> None:
    """Called once when the server starts. Quiet when there is nothing to do."""
    from alphadesk.ledger import store, vault
    keys_named = any(_setting(k) for k, _ in [*PRICES.values(), *NEWS.values()])
    if not keys_named and not locked():
        return
    if not vault.enabled():
        log.warning("vendor keys are in the settings but ALPHADESK_VAULT_KEY is not set: they were not loaded")
        return
    store.init()
    uid = target_account()
    if uid is None:
        log.warning("vendor keys are in the settings but this server has no single account to give them to "
                    "(sign-in is on and the allow-list does not name exactly one address): they were not loaded")
        return
    done = load(uid) if keys_named else {"sealed": [], "current": []}
    log.info("vendor keys from the settings: %d sealed (%s), %d already current",
             len(done["sealed"]), ", ".join(done["sealed"]) or "none", len(done["current"]))
    if locked():
        changed = reconcile(uid)
        log.info("keys are locked to the settings: %d removed (%s), %d sources switched on (%s)",
                 len(changed["removed"]), ", ".join(changed["removed"]) or "none",
                 len(changed["switched_on"]), ", ".join(changed["switched_on"]) or "none")
