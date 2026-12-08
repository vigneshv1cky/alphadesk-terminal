"""A STORY ID CAN CONTAIN A URL, AND A PATH CANNOT CARRY ONE (2026-12-08).

An FMP story is keyed `fmp-https://…`. The router decodes a path before it
matches, so the slash split the path and the request fell through to the SPA's
catch-all: HTTP 200 with the app's own HTML. The page then said "the text did
not load" with no reason, and nothing in the server logs looked wrong.
"""
from fastapi.testclient import TestClient

from alphadesk.app import dashboard

URL_ID = "fmp-https://www.example.com/a/story?id=1"


def _client(monkeypatch, story):
    calls = []

    def fake_full_story(uid, article_id):
        calls.append(article_id)
        return story

    monkeypatch.setattr("alphadesk.ingest.news.full_story", fake_full_story)
    monkeypatch.setattr(dashboard, "_key_user", lambda request: "u1")
    monkeypatch.setattr("alphadesk.identity.request_user", lambda: "u1")
    return TestClient(dashboard.app), calls


def test_an_id_with_a_url_is_answered_as_json_through_the_query_form(monkeypatch):
    client, calls = _client(monkeypatch, {"article_id": URL_ID, "body": "text"})
    res = client.get("/api/news/story", params={"id": URL_ID})
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("application/json")
    assert res.json()["body"] == "text"
    assert calls == [URL_ID], "the whole id reaches the store, slash and all"


def test_the_path_form_still_answers_a_plain_id(monkeypatch):
    client, calls = _client(monkeypatch, {"article_id": "abc", "body": "t"})
    res = client.get("/api/news/abc/story")
    assert res.status_code == 200
    assert calls == ["abc"]


def test_a_missing_story_is_404_and_an_empty_id_is_refused(monkeypatch):
    client, _ = _client(monkeypatch, None)
    assert client.get("/api/news/story", params={"id": "x"}).status_code == 404
    assert client.get("/api/news/story").status_code == 422
