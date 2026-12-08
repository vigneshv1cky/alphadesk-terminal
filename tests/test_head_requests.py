"""A HEALTH CHECK USES HEAD, AND EVERY ROUTE ANSWERED 405 TO IT (2026-12-08).

Starlette does not add HEAD to a GET route. Monitoring systems, load balancers
and `curl -I` all use HEAD often enough that this would have reported a working
service as broken, and nothing in the app itself ever sends one, so no page
would have shown it.
"""
from fastapi.testclient import TestClient

from alphadesk.app import dashboard


def _client(monkeypatch):
    monkeypatch.setattr(dashboard, "_key_user", lambda request: "u1")
    monkeypatch.setattr("alphadesk.identity.request_user", lambda: "u1")
    return TestClient(dashboard.app)


def test_head_on_an_api_route_answers_like_get(monkeypatch):
    client = _client(monkeypatch)
    get = client.get("/api/views")
    head = client.head("/api/views")
    assert get.status_code == 200
    assert head.status_code == 200, head.text
    assert head.content == b""
    # the length a GET would send travels with it, as HEAD is defined to do
    assert head.headers.get("content-length") == get.headers.get("content-length")
    assert head.headers.get("content-type") == get.headers.get("content-type")


def test_head_on_the_root_is_not_a_405(monkeypatch):
    client = _client(monkeypatch)
    head = client.head("/")
    assert head.status_code != 405, "a probe asking HEAD must not read as 'method not allowed'"
    assert head.content == b""
