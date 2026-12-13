"""API 读缓存的行为回归：命中、用户隔离、写后失效、超大响应跳过。"""

from __future__ import annotations

import pytest
from starlette.responses import Response

from app.services import api_cache


class _User:
    def __init__(self, user_id: int):
        self.id = user_id


@pytest.fixture(autouse=True)
def _isolate_cache(monkeypatch):
    monkeypatch.setattr(api_cache, "_redis_client", lambda: None)
    with api_cache._L1_LOCK:
        api_cache._L1.clear()
        api_cache._L1_BYTES = 0
    with api_cache._VERSION_LOCK:
        api_cache._VERSION_CACHE.clear()
        api_cache._LOCAL_EPOCH.clear()
    api_cache.reset_cache_stats()
    yield
    with api_cache._L1_LOCK:
        api_cache._L1.clear()
        api_cache._L1_BYTES = 0
    with api_cache._VERSION_LOCK:
        api_cache._VERSION_CACHE.clear()
        api_cache._LOCAL_EPOCH.clear()


def test_cached_api_hits_l1_and_reuses_result():
    calls = {"n": 0}

    @api_cache.cached_api("unit", ttl=60)
    def load(user):
        calls["n"] += 1
        return {"n": calls["n"], "user": user.id}

    assert load(user=_User(1)) == {"n": 1, "user": 1}
    assert load(user=_User(1)) == {"n": 1, "user": 1}
    assert calls["n"] == 1
    assert api_cache.cache_stats()["l1_hit"] == 1


def test_cached_api_isolated_by_user():
    calls = {"n": 0}

    @api_cache.cached_api("unit", ttl=60)
    def load(user):
        calls["n"] += 1
        return {"n": calls["n"]}

    assert load(user=_User(1)) == {"n": 1}
    assert load(user=_User(2)) == {"n": 2}
    assert load(user=_User(1)) == {"n": 1}
    assert calls["n"] == 2


def test_write_invalidation_bumps_namespace_version():
    calls = {"n": 0}

    @api_cache.cached_api("unit", ttl=60)
    def load(user):
        calls["n"] += 1
        return {"n": calls["n"]}

    @api_cache.invalidate_api_cache("unit")
    def write(user):
        return {"ok": True}

    assert load(user=_User(1)) == {"n": 1}
    assert load(user=_User(1)) == {"n": 1}
    assert write(user=_User(1)) == {"ok": True}
    assert load(user=_User(1)) == {"n": 2}
    assert calls["n"] == 2


def test_response_objects_are_not_cached():
    calls = {"n": 0}

    @api_cache.cached_api("unit", ttl=60)
    def load(user):
        calls["n"] += 1
        return Response(content=b"binary")

    assert isinstance(load(user=_User(1)), Response)
    assert isinstance(load(user=_User(1)), Response)
    assert calls["n"] == 2


def test_oversized_payload_is_skipped(monkeypatch):
    monkeypatch.setattr(api_cache, "_MAX_PAYLOAD_BYTES", 32)
    calls = {"n": 0}

    @api_cache.cached_api("unit", ttl=60)
    def load(user):
        calls["n"] += 1
        return {"text": "x" * 100}

    assert load(user=_User(1))["text"].startswith("x")
    assert load(user=_User(1))["text"].startswith("x")
    assert calls["n"] == 2
    assert api_cache.cache_stats()["skip"] >= 2


def test_shared_write_invalidates_every_user():
    calls = {"n": 0}

    @api_cache.cached_api("unit", ttl=60)
    def load(user):
        calls["n"] += 1
        return {"n": calls["n"]}

    @api_cache.invalidate_api_cache("unit", shared=True)
    def write():
        return {"ok": True}

    assert load(user=_User(1)) == {"n": 1}
    assert load(user=_User(2)) == {"n": 2}
    assert write() == {"ok": True}
    assert load(user=_User(1)) == {"n": 3}
    assert load(user=_User(2)) == {"n": 4}
    assert calls["n"] == 4


def test_l1_byte_budget_evicts_old_entries(monkeypatch):
    monkeypatch.setattr(api_cache, "_L1_MAX_BYTES", 40)
    api_cache._l1_set("a", "x" * 20, 60)
    api_cache._l1_set("b", "y" * 20, 60)
    api_cache._l1_set("c", "z" * 20, 60)

    stats = api_cache.cache_stats()
    assert stats["l1_bytes"] <= 40
    assert stats["l1_size"] <= 2
    assert stats["evict"] >= 1


def test_l2_read_through_repopulates_l1(monkeypatch):
    class _FakeRedis:
        def __init__(self):
            self.store = {}

        def get(self, key):
            return self.store.get(key)

        def setex(self, key, ttl, raw):
            self.store[key] = raw

    fake = _FakeRedis()
    monkeypatch.setattr(api_cache, "_redis_client", lambda: fake)
    calls = {"n": 0}

    @api_cache.cached_api("unit", ttl=60)
    def load(user):
        calls["n"] += 1
        return {"n": calls["n"]}

    assert load(user=_User(1)) == {"n": 1}
    with api_cache._L1_LOCK:
        api_cache._L1.clear()
        api_cache._L1_BYTES = 0
    assert load(user=_User(1)) == {"n": 1}
    assert calls["n"] == 1
    assert api_cache.cache_stats()["l2_hit"] == 1


def test_ttl_jitter_stays_within_bounds():
    for _ in range(100):
        value = api_cache._ttl_with_jitter(30)
        assert 27 <= value <= 33
