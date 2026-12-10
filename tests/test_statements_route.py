"""THE PAGE DOOR TO THE COMPANY'S OWN STATEMENTS (2026-12-08).

The series existed behind the agent's token gate and nowhere a browser could
reach it, so the Analysis page could show one filed period and never the
series beside it. No vendor key is involved: this is SEC XBRL.
"""
from fastapi.testclient import TestClient

from alphadesk.app import dashboard


def test_the_series_comes_back_with_its_taxonomy_and_currency(monkeypatch):
    seen = {}

    def fake(symbol, period):
        seen["args"] = (symbol, period)
        return {"symbol": "NVDA", "period": period, "source": "sec-edgar",
                "taxonomy": "us-gaap", "currency": "USD",
                "metrics": [{"id": "revenue", "label": "Revenue", "group": "Income statement"}],
                "series": {"revenue": [{"t": "2026-01-25", "v": 215938000000.0}]}}

    monkeypatch.setattr("alphadesk.ingest.edgar_financials.fundamentals_series", fake)
    monkeypatch.setattr(dashboard, "_key_user", lambda request: "u1")
    client = TestClient(dashboard.app)

    res = client.get("/api/statements/nvda?period=annual")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["currency"] == "USD" and body["taxonomy"] == "us-gaap"
    assert seen["args"] == ("NVDA", "annual"), "the symbol is cleaned and the period passed through"


def test_a_bad_period_is_refused_by_name(monkeypatch):
    monkeypatch.setattr(dashboard, "_key_user", lambda request: "u1")
    client = TestClient(dashboard.app)
    res = client.get("/api/statements/NVDA?period=monthly")
    assert res.status_code == 400
    assert "quarterly or annual" in res.json()["detail"]
