"""上游限流、退避与 embedding/rerank 客户端重试行为测试。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import settings
from app.services import rerank_client
from app.services.embeddings import EmbeddingClient, EmbeddingError
from app.services.upstream_rate_limit import (
    SlidingWindowLimiter,
    classify_rate_limit_reason,
    compute_backoff,
    estimate_tokens,
    parse_retry_after,
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_estimate_tokens_chinese_and_english():
    assert estimate_tokens("你好世界") >= 4
    assert estimate_tokens(["hello world", "abcd" * 4]) < 10
    assert estimate_tokens([]) == 1


def test_parse_retry_after_header_and_body():
    assert parse_retry_after({"Retry-After": "3.5"}) == 3.5
    assert parse_retry_after({"retry-after": "2"}) == 2.0
    assert parse_retry_after({}, '{"retry_after": 7}') == 7.0
    assert parse_retry_after({}, '{"retry_after_ms": 1500}') == 1.5
    assert parse_retry_after({}, "请等待 4 秒后再试") == 4.0
    assert parse_retry_after({}, "no hint") is None


def test_classify_rate_limit_reason():
    assert classify_rate_limit_reason("TPM limit reached") == "TPM"
    assert classify_rate_limit_reason("RPM and TPM exceeded") == "RPM/TPM"
    assert classify_rate_limit_reason("Request was rejected due to rate limiting") == "动态限流"
    assert classify_rate_limit_reason("") == "未知指标"


def test_compute_backoff_respects_retry_after_and_cap():
    delay = compute_backoff(0, base_s=1.0, max_s=30.0, retry_after=5.0)
    assert 5.0 <= delay <= 5.3
    capped = compute_backoff(5, base_s=1.0, max_s=30.0, retry_after=120.0)
    assert capped <= 30.0
    plain = compute_backoff(2, base_s=1.0, max_s=30.0)
    assert 3.2 <= plain <= 4.9


def test_sliding_window_rpm_waits_for_window():
    fake = FakeClock()
    limiter = SlidingWindowLimiter(
        "test-rpm", rpm=2, tpm=0, window_s=60, clock=fake.clock, sleeper=fake.sleep
    )
    limiter.acquire(1)
    limiter.acquire(1)
    assert fake.now == 0.0
    limiter.acquire(1)
    assert fake.now == pytest.approx(60.0)
    assert limiter.total_requests == 3


def test_acquire_max_wait_returns_false_without_blocking_or_recording():
    fake = FakeClock()
    limiter = SlidingWindowLimiter(
        "test-budget", rpm=2, tpm=0, window_s=60, clock=fake.clock, sleeper=fake.sleep
    )
    assert limiter.acquire(1) is True
    assert limiter.acquire(1) is True
    # 下一次需要等满 60 秒，超出 1 秒预算：立即放弃、不睡、不占新窗口名额
    assert limiter.acquire(1, max_wait_s=1.0) is False
    assert fake.now == 0.0
    assert fake.sleeps == []
    assert limiter.total_requests == 2


def test_sliding_window_tpm_releases_after_oldest_expires():
    fake = FakeClock()
    limiter = SlidingWindowLimiter(
        "test-tpm", rpm=0, tpm=100, window_s=60, clock=fake.clock, sleeper=fake.sleep
    )
    limiter.acquire(60)
    limiter.acquire(40)
    limiter.acquire(50)
    assert fake.now == pytest.approx(60.0)
    assert limiter.total_tokens == 150


def test_sliding_window_penalize_sets_shared_cooldown():
    fake = FakeClock()
    limiter = SlidingWindowLimiter(
        "test-cooldown", rpm=100, tpm=10000, window_s=60, clock=fake.clock, sleeper=fake.sleep
    )
    limiter.penalize(5.0)
    limiter.acquire(1)
    assert fake.now == pytest.approx(5.0)
    assert limiter.penalty_events == 1


class _FakeResponse:
    def __init__(self, status_code: int, *, json_data=None, text: str = "", headers=None):
        self.status_code = status_code
        self._json = json_data
        self.text = text
        self.headers = headers or {}

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json


class _FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def post(self, *args, **kwargs):
        self.calls += 1
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _embedding_client(session, *, max_retries=5, fake=None):
    fake = fake or FakeClock()
    limiter = SlidingWindowLimiter(
        "embed-test", rpm=1000, tpm=1_000_000, window_s=60, clock=fake.clock, sleeper=fake.sleep
    )
    client = EmbeddingClient(
        base_url="https://example.test/v1",
        api_key="k",
        model="BAAI/bge-m3",
        dim=2,
        batch_size=2,
        timeout_s=5,
        max_retries=max_retries,
        retry_base_s=0.05,
        retry_max_s=1.0,
        limiter=limiter,
    )
    client._session = session
    return client, fake


def test_embedding_retries_429_and_honors_retry_after():
    session = _FakeSession(
        [
            _FakeResponse(
                429,
                text="Request was rejected due to rate limiting: TPM limit reached",
                headers={"Retry-After": "0.2"},
            ),
            _FakeResponse(200, json_data={"data": [{"index": 0, "embedding": [0.1, 0.2]}]}),
        ]
    )
    client, fake = _embedding_client(session)
    vectors = client.embed(["你好"])
    assert vectors == [[0.1, 0.2]]
    assert session.calls == 2
    assert client.limiter.penalty_events == 1
    # 429 的等待由共享冷却触发，实际推进了 fake clock
    assert fake.now >= 0.2


def test_embedding_does_not_retry_400():
    session = _FakeSession([_FakeResponse(400, text="bad request")])
    client, _ = _embedding_client(session)
    with pytest.raises(EmbeddingError, match="HTTP 400"):
        client.embed(["你好"])
    assert session.calls == 1


def test_embedding_exhausts_retries_on_429():
    session = _FakeSession(
        [_FakeResponse(429, text="RPM limit reached", headers={"Retry-After": "0.05"})] * 3
    )
    client, _ = _embedding_client(session, max_retries=3)
    with pytest.raises(EmbeddingError, match="连续失败"):
        client.embed(["你好"])
    assert session.calls == 3
    assert client.limiter.penalty_events == 3


def test_embedding_retries_network_error_then_succeeds(monkeypatch):
    session = _FakeSession(
        [
            requests.ConnectionError("boom"),
            _FakeResponse(200, json_data={"data": [{"index": 0, "embedding": [1.0, 2.0]}]}),
        ]
    )
    client, _ = _embedding_client(session)
    slept: list[float] = []
    monkeypatch.setattr("app.services.embeddings.time.sleep", lambda s: slept.append(s))
    assert client.embed(["hello"]) == [[1.0, 2.0]]
    assert session.calls == 2
    assert len(slept) == 1


class _NoopLimiter:
    def __init__(self):
        self.acquired = 0
        self.penalties = 0

    def acquire(self, tokens=1, *, max_wait_s=None):
        self.acquired += 1
        return True

    def penalize(self, seconds):
        self.penalties += 1


class _FakeHttpxResponse:
    def __init__(self, status_code, *, json_data=None, text="", headers=None):
        self.status_code = status_code
        self._json = json_data
        self.text = text
        self.headers = headers or {}

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json


class _FakeHttpxClient:
    responses: list = []
    calls = 0

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, *args, **kwargs):
        type(self).calls += 1
        item = type(self).responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _setup_rerank(monkeypatch):
    monkeypatch.setattr(settings, "rerank_api_key", "k")
    monkeypatch.setattr(settings, "rerank_api_url", "https://example.test/v1/rerank")
    monkeypatch.setattr(settings, "rerank_model", "BAAI/bge-reranker-v2-m3")
    monkeypatch.setattr(settings, "rerank_rpm", 300)
    monkeypatch.setattr(settings, "rerank_tpm", 100000)
    monkeypatch.setattr(settings, "rerank_max_retries", 3)
    monkeypatch.setattr(settings, "rerank_retry_base_s", 0.05)
    monkeypatch.setattr(settings, "rerank_retry_max_s", 1.0)
    limiter = _NoopLimiter()
    monkeypatch.setattr(rerank_client, "get_shared_limiter", lambda *a, **k: limiter)
    slept: list[float] = []
    monkeypatch.setattr("app.services.rerank_client.time.sleep", lambda s: slept.append(s))
    monkeypatch.setattr(rerank_client.httpx, "Client", _FakeHttpxClient)
    return limiter, slept


def test_rerank_retries_429_then_returns_sorted(monkeypatch):
    limiter, _ = _setup_rerank(monkeypatch)
    _FakeHttpxClient.responses = [
        _FakeHttpxResponse(429, text="TPM limit reached", headers={}),
        _FakeHttpxResponse(
            200,
            json_data={
                "results": [
                    {"index": 1, "relevance_score": 0.2},
                    {"index": 0, "relevance_score": 0.9},
                ]
            },
        ),
    ]
    _FakeHttpxClient.calls = 0
    result = rerank_client.rerank("query", ["doc a", "doc b"])
    assert result == [(0, 0.9), (1, 0.2)]
    assert _FakeHttpxClient.calls == 2
    assert limiter.penalties == 1


def test_rerank_400_returns_none_without_retry(monkeypatch):
    _setup_rerank(monkeypatch)
    _FakeHttpxClient.responses = [_FakeHttpxResponse(400, text="invalid model")]
    _FakeHttpxClient.calls = 0
    assert rerank_client.rerank("query", ["doc a"]) is None
    assert _FakeHttpxClient.calls == 1


def test_rerank_exhausts_429_returns_none(monkeypatch):
    limiter, _ = _setup_rerank(monkeypatch)
    _FakeHttpxClient.responses = [
        _FakeHttpxResponse(429, text="RPM limit reached") for _ in range(3)
    ]
    _FakeHttpxClient.calls = 0
    assert rerank_client.rerank("query", ["doc a"]) is None
    assert _FakeHttpxClient.calls == 3
    assert limiter.penalties == 3