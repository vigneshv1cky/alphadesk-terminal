"""A REFUSED KEY IS NOT A CHEAP PLAN, AND NOT A 500 (2026-12-07).

Alpaca's endpoints answer a dead key with nginx's 401 "Authorization
Required" — HTML, no message field. `_is_plan_refusal` counted any 401 as an
entitlement, so the chart told the reader his plan does not include the bars:
advice to buy something he may already own. And because the chart pins one
vendor and calls it directly, the refusal then escaped as an unhandled error
rather than the key prompt that belongs there.
"""
import pytest
from fastapi.testclient import TestClient

from alphadesk.app import dashboard
from alphadesk.providers.alpaca import AlpacaPrices
from alphadesk.providers.base import EntitlementError, ProviderError, NeedsKey


class _Status(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.status_code = code


def test_a_401_on_bars_is_a_refused_key_not_a_plan():
    vendor = AlpacaPrices(api_key="k", api_secret="s")
    dead = _Status(401, "<html><title>401 Authorization Required</title></html>")
    wrapped = vendor._wrap("1 min bars", dead)
    assert isinstance(wrapped, ProviderError) and not isinstance(wrapped, EntitlementError)
    assert "refused the key" in str(wrapped)


def test_a_subscription_refusal_is_still_the_plan():
    vendor = AlpacaPrices(api_key="k", api_secret="s")
    plan = _Status(403, '{"message":"subscription does not permit querying recent SIP data"}')
    wrapped = vendor._wrap("recent SIP", plan)
    assert isinstance(wrapped, EntitlementError)
    assert "plan does not include" in str(wrapped)


def test_a_refused_chart_answers_428_naming_the_vendor(monkeypatch):
    class _Refusing:
        name = "alpaca"

        def chart_series(self, *a, **k):
            raise ProviderError("alpaca refused the key on bars")

    class _Router:
        vendors = {"alpaca": _Refusing()}

        def vendor_for(self, surface, method):
            return self.vendors["alpaca"]

    monkeypatch.setattr("alphadesk.providers.get_prices", lambda: _Router())
    client = TestClient(dashboard.app, raise_server_exceptions=False)
    res = client.get("/api/chart/HOOD?range=1D")

    assert res.status_code == 428, res.text
    detail = res.json()["detail"]["needs_key"]
    assert "refused the key" in detail["failed"]["alpaca"]
