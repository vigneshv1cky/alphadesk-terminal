"""A kept answer is keyed by the shape of the method's answer (2026-11-30):
#192 changed what price_targets returns, and the live panel read the copy
the old code had kept for up to six hours."""
import hashlib
import json

from alphadesk.providers import registry


def _old_key(method, args, kwargs):
    raw = json.dumps([method, args, sorted(kwargs.items())], default=str, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def test_an_unversioned_method_keeps_the_keys_already_stored():
    assert registry._arg_key("key_stats", ("OTLY",), {}) == _old_key("key_stats", ("OTLY",), {})


def test_a_raised_version_cannot_read_the_old_copy():
    assert registry.ANSWER_VERSION["price_targets"] >= 2
    assert registry._arg_key("price_targets", ("OTLY",), {}) != _old_key("price_targets", ("OTLY",), {})


def test_raising_it_again_moves_the_key_again(monkeypatch):
    before = registry._arg_key("price_targets", ("OTLY",), {})
    monkeypatch.setitem(registry.ANSWER_VERSION, "price_targets", registry.ANSWER_VERSION["price_targets"] + 1)
    assert registry._arg_key("price_targets", ("OTLY",), {}) != before
