"""Vendor keys from the settings (2026-10-03): sealed at start into the one account, add or update only."""
import base64

import pytest

from alphadesk.ledger import envkeys, vault

_VENDOR_ENV = ["ALPACA_API_KEY", "ALPACA_SECRET_KEY", "POLYGON_API_KEY", "FINNHUB_API_KEY",
               "ALPHAVANTAGE_API_KEY", "FMP_API_KEY"]


@pytest.fixture
def settings(monkeypatch):
    for name in _VENDOR_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ALPHADESK_VAULT_KEY", base64.b64encode(b"\x07" * 32).decode())
    monkeypatch.setenv("ALPHADESK_AUTH", "off")
    monkeypatch.delenv("ALPHADESK_LOCAL_USER_EMAIL", raising=False)
    return monkeypatch


def test_keys_in_the_settings_are_sealed_for_prices_and_news(store, settings):
    settings.setenv("ALPACA_API_KEY", "AKEY-1111-xxxx")
    settings.setenv("ALPACA_SECRET_KEY", "SECRET-2222-yyyy")
    settings.setenv("FINNHUB_API_KEY", "FH-key-3333")
    uid = store.ensure_local_user()
    done = envkeys.load(uid)
    assert sorted(done["sealed"]) == ["news:alpaca", "prices:alpaca", "prices:finnhub"]   # finnhub is not a news key
    row = store.get_user_keys(uid, "news")[0]
    assert vault.decrypt(row["config"]) == {"api_key": "AKEY-1111-xxxx", "api_secret": "SECRET-2222-yyyy"}
    assert row["key_hint"] == "xxxx"


def test_a_restart_rewrites_nothing_and_a_changed_key_is_updated(store, settings):
    settings.setenv("POLYGON_API_KEY", "PK-one-1111")
    uid = store.ensure_local_user()
    assert envkeys.load(uid)["sealed"]
    again = envkeys.load(uid)
    assert again["sealed"] == [] and sorted(again["current"]) == ["news:polygon", "prices:polygon"]
    settings.setenv("POLYGON_API_KEY", "PK-two-2222")
    assert sorted(envkeys.load(uid)["sealed"]) == ["news:polygon", "prices:polygon"]


def test_a_key_removed_from_the_settings_is_kept(store, settings):
    settings.setenv("FMP_API_KEY", "FMP-key-1111")
    uid = store.ensure_local_user()
    envkeys.load(uid)
    settings.delenv("FMP_API_KEY")
    envkeys.load(uid)
    assert [r["provider"] for r in store.get_user_keys(uid, "prices")] == ["fmp"]


def test_the_account_is_the_local_one_or_the_logins(store, settings):
    assert envkeys.target_account() == store.ensure_local_user()
    settings.setenv("ALPHADESK_AUTH", "required")
    settings.delenv("ALPHADESK_LOGIN_EMAIL", raising=False)
    assert envkeys.target_account() is None                          # no login to give them to
    settings.setenv("ALPHADESK_LOGIN_EMAIL", "me@example.com")
    assert envkeys.target_account() is None                          # not made yet
    store.create_user("me", "me@example.com", "x")
    assert envkeys.target_account() == "me"


def test_without_a_vault_key_nothing_is_loaded(store, settings):
    settings.delenv("ALPHADESK_VAULT_KEY")
    settings.setenv("POLYGON_API_KEY", "PK-one-1111")
    envkeys.load_at_start()                                          # warns, does not raise
    assert store.get_user_keys(store.ensure_local_user(), "prices") == []


# ── LOCKED MODE (2026-12-12): the settings are the only record ───────────────

@pytest.fixture
def lock(settings):
    settings.setenv("ALPHADESK_KEYS_FROM_SETTINGS", "on")
    settings.delenv("ALPHADESK_SOURCES_ON", raising=False)
    return settings


def test_the_lock_is_off_unless_asked_for(settings):
    settings.delenv("ALPHADESK_KEYS_FROM_SETTINGS", raising=False)
    assert envkeys.locked() is False
    for on in ("on", "1", "true", "YES"):
        settings.setenv("ALPHADESK_KEYS_FROM_SETTINGS", on)
        assert envkeys.locked() is True
    settings.setenv("ALPHADESK_KEYS_FROM_SETTINGS", "off")
    assert envkeys.locked() is False


def test_a_stored_key_the_settings_do_not_name_is_removed_at_start(store, lock):
    uid = store.ensure_local_user()
    # A refused key somebody pasted on the website, and a vendor the settings do not name.
    store.set_user_key(uid, "news", "alpaca", vault.encrypt({"api_key": "OLD-refused-9999", "api_secret": "x"}), "9999")
    store.set_user_key(uid, "prices", "polygon", vault.encrypt({"api_key": "PG-old-1111"}), "1111")
    lock.setenv("ALPACA_API_KEY", "AKEY-new-2222")
    lock.setenv("ALPACA_SECRET_KEY", "SECRET-new")
    envkeys.load(uid)
    changed = envkeys.reconcile(uid)
    assert sorted(changed["removed"]) == ["prices:polygon"]
    # The refused news key was REPLACED by the settings' own, not removed.
    news = store.get_user_keys(uid, "news")
    assert [r["provider"] for r in news] == ["alpaca"] and vault.decrypt(news[0]["config"])["api_key"] == "AKEY-new-2222"
    assert [r["provider"] for r in store.get_user_keys(uid, "prices")] == ["alpaca"]


def test_the_sources_the_settings_name_are_switched_on_and_the_rest_are_off(store, lock):
    uid = store.ensure_local_user()
    lock.setenv("FINNHUB_API_KEY", "FH-key-3333")
    lock.setenv("ALPHADESK_SOURCES_ON", "tradingview, finviz,websearch,pagereader,social,not-a-source")
    store.set_user_key(uid, "prices", "yahoo", vault.encrypt({"api_key": ""}), "")      # on, and not named
    envkeys.load(uid)
    changed = envkeys.reconcile(uid)
    assert sorted(changed["switched_on"]) == ["news:finviz", "news:pagereader", "news:tradingview", "news:websearch", "prices:social"]
    assert changed["removed"] == ["prices:yahoo"]
    assert {r["provider"] for r in store.get_user_keys(uid, "news")} == {"tradingview", "finviz", "websearch", "pagereader"}
    # A second start changes nothing.
    again = envkeys.reconcile(uid)
    assert again == {"removed": [], "switched_on": []}


def test_a_lock_with_nothing_named_removes_nothing(store, lock):
    uid = store.ensure_local_user()
    store.set_user_key(uid, "prices", "polygon", vault.encrypt({"api_key": "PG-old-1111"}), "1111")
    assert envkeys.reconcile(uid) == {"removed": [], "switched_on": []}
    assert [r["provider"] for r in store.get_user_keys(uid, "prices")] == ["polygon"]


def test_the_transcripts_seam_is_not_touched_by_the_lock(store, lock):
    uid = store.ensure_local_user()
    store.set_user_key(uid, "transcripts", "fmp", vault.encrypt({"api_key": "TR-1111"}), "1111")
    lock.setenv("FMP_API_KEY", "FMP-key-4444")
    envkeys.load(uid)
    envkeys.reconcile(uid)
    assert [r["provider"] for r in store.get_user_keys(uid, "transcripts")] == ["fmp"]


def test_load_at_start_reconciles_when_locked(store, lock):
    uid = store.ensure_local_user()
    store.set_user_key(uid, "prices", "polygon", vault.encrypt({"api_key": "PG-old-1111"}), "1111")
    lock.setenv("FMP_API_KEY", "FMP-key-4444")
    envkeys.load_at_start()
    assert {r["provider"] for r in store.get_user_keys(uid, "prices")} == {"fmp"}


def test_the_website_cannot_change_a_key_or_a_source_when_locked(client, lock):
    for method, path, body in (
        ("put", "/api/keys/prices", {"provider": "fmp", "api_key": "FMP-key-5555"}),
        ("delete", "/api/keys/prices/fmp", None),
        ("delete", "/api/keys/prices", None),
        ("post", "/api/keys/news/alpaca/use-market-data", None),
        ("put", "/api/sources/tradingview", None),
    ):
        r = getattr(client, method)(path, **({"json": body} if body else {}))
        assert r.status_code == 403, (path, r.status_code)
        assert "settings" in r.json()["detail"]
    assert client.get("/api/keys").json()["locked"] is True


def test_the_website_still_changes_keys_when_not_locked(client, settings):
    settings.delenv("ALPHADESK_KEYS_FROM_SETTINGS", raising=False)
    assert client.get("/api/keys").json()["locked"] is False
    assert client.delete("/api/keys/prices/fmp").status_code == 404      # reached the handler: no key there
