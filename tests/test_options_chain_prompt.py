"""A CHAIN THAT CANNOT BE FILLED SAYS WHY (2026-12-07).

`vendor_for` pins one vendor and the route calls it directly, so the router's
own error handling never ran: a key Alpaca refused escaped as an unhandled
ProviderError and the route answered 500. On the live server that is a panel
showing an error where a key prompt belongs, and nothing saying which key.
"""
from fastapi import HTTPException
from fastapi.testclient import TestClient

from alphadesk.app import dashboard
from alphadesk.providers.base import ProviderError


class _Refusing:
    name = "alpaca"

    def option_chain(self, symbol, expiry):
        raise ProviderError("alpaca trading endpoint refused the key: unauthorized")


def test_a_refused_chain_answers_428_naming_the_vendor(monkeypatch):
    class _Router:
        vendors = {"alpaca": _Refusing()}

        def vendor_for(self, surface, method):
            # the real one hands back the VENDOR, never its name
            return self.vendors["alpaca"]

    monkeypatch.setattr("alphadesk.providers.get_prices", lambda: _Router())

    client = TestClient(dashboard.app, raise_server_exceptions=False)
    res = client.get("/api/options/HOOD/chain?expiry=2026-12-19")

    assert res.status_code == 428, res.text
    detail = res.json()["detail"]["needs_key"]
    # the PROMPT's surface is the panel a reader would fill ("options"), the
    # same one the expiries route names — METHOD_SURFACE's mapping, not the
    # method name
    assert detail["surface"] == "options"
    assert "alpaca" in detail["failed"]
    assert "refused the key" in detail["failed"]["alpaca"]
