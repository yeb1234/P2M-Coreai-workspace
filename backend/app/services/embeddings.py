"""文本向量化客户端（OpenAI 兼容 /v1/embeddings）。

默认走硅基流动的 BAAI/bge-m3（1024 维），也可通过环境变量切回本地 LM Studio。
外部商用 embedding 只需改 EMBEDDING_BASE_URL / MODEL，接口形状一致。

限流策略见 app/services/upstream_rate_limit.py：
- 请求前按 RPM/TPM 双滑动窗口主动排队，多线程共享额度；
- 429 优先遵循 Retry-After，否则指数退避 + 抖动，并设置进程内冷却；
- 仅对 408/409/425/429/5xx 与网络异常重试；400/401/403 等配置类错误立即失败。
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

import requests

from app.database import settings
from app.services.upstream_rate_limit import (
    RETRYABLE_STATUS,
    SlidingWindowLimiter,
    classify_rate_limit_reason,
    compute_backoff,
    estimate_tokens,
    get_shared_limiter,
    parse_retry_after,
)

logger = logging.getLogger(__name__)


class EmbeddingError(RuntimeError):
    """向量化失败的统一异常，调用方据此降级到纯词法检索。"""


@dataclass
class EmbeddingClient:
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    dim: int = 0
    batch_size: int = 0
    timeout_s: int = 0
    max_retries: int = 0
    rpm: int = -1
    tpm: int = -1
    retry_base_s: float = 0.0
    retry_max_s: float = 0.0
    limiter: SlidingWindowLimiter | None = field(default=None, repr=False)
    _session: requests.Session = field(default_factory=requests.Session, repr=False)
    # requests.Session 不是严格线程安全；锁只保护单次 POST，重试等待与限速在锁外，
    # 这样一个大批量回填不会把同进程的实时查询 embedding 全堵死。
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        self.base_url = (self.base_url or settings.embedding_base_url).rstrip("/")
        self.api_key = self.api_key or settings.embedding_api_key
        self.model = self.model or settings.embedding_model
        self.dim = self.dim or settings.embedding_dim
        self.batch_size = max(1, int(self.batch_size or settings.embedding_batch_size))
        self.timeout_s = self.timeout_s or settings.embedding_timeout_s
        self.max_retries = max(
            1, int(self.max_retries or settings.embedding_max_retries)
        )
        if self.rpm < 0:
            self.rpm = int(settings.embedding_rpm)
        if self.tpm < 0:
            self.tpm = int(settings.embedding_tpm)
        self.retry_base_s = float(self.retry_base_s or settings.embedding_retry_base_s)
        self.retry_max_s = float(self.retry_max_s or settings.embedding_retry_max_s)
        if self.limiter is None:
            self.limiter = get_shared_limiter(
                f"embedding:{self.base_url}",
                rpm=self.rpm,
                tpm=self.tpm,
            )

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def embed(self, texts: list[str]) -> list[list[float]]:
        """批量向量化，返回与输入等长的向量列表。

        失败按配置重试（指数退避 + 抖动）；仍失败抛 EmbeddingError 由调用方降级，
        绝不返回零向量——零向量会让相似度检索返回完全无关的结果。
        """
        if not texts:
            return []
        return self._embed_many(texts)

    def _embed_many(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            chunk = texts[start : start + self.batch_size]
            vectors.extend(self._embed_chunk(chunk))
        return vectors

    def _embed_chunk(self, chunk: list[str]) -> list[list[float]]:
        payload = {"model": self.model, "input": chunk}
        estimated_tokens = estimate_tokens(chunk)
        last_error: Exception | None = None
        assert self.limiter is not None

        for attempt in range(self.max_retries):
            # 主动控速：RPM/TPM 窗口或 429 冷却未结束时会在这里等待
            self.limiter.acquire(estimated_tokens)
            try:
                with self._lock:
                    response = self._session.post(
                        f"{self.base_url}/embeddings",
                        json=payload,
                        headers=self._headers(),
                        timeout=self.timeout_s,
                    )
            except requests.RequestException as exc:
                last_error = EmbeddingError(f"embedding 网络异常: {exc}")
                if attempt < self.max_retries - 1:
                    delay = compute_backoff(
                        attempt,
                        base_s=self.retry_base_s,
                        max_s=self.retry_max_s,
                    )
                    logger.warning(
                        "embedding 网络异常，第 %s/%s 次，%.2fs 后重试: %s",
                        attempt + 1,
                        self.max_retries,
                        delay,
                        exc,
                    )
                    time.sleep(delay)
                    continue
                break

            status = response.status_code
            if status == 429:
                body = (response.text or "")[:500]
                reason = classify_rate_limit_reason(body)
                retry_after = parse_retry_after(response.headers, body)
                delay = compute_backoff(
                    attempt,
                    base_s=self.retry_base_s,
                    max_s=self.retry_max_s,
                    retry_after=retry_after,
                )
                # 共享冷却：其他线程下一轮 acquire 也会等到冷却结束
                self.limiter.penalize(delay)
                last_error = EmbeddingError(
                    f"embedding 429 限流（{reason}），等待 {delay:.2f}s"
                )
                logger.warning(
                    "embedding 被限流 attempt=%s/%s reason=%s retry_after=%s wait=%.2fs",
                    attempt + 1,
                    self.max_retries,
                    reason,
                    retry_after,
                    delay,
                )
                if attempt < self.max_retries - 1:
                    # 等待交给下一次 acquire 里的共享冷却，避免重复 sleep
                    continue
                break

            if status in RETRYABLE_STATUS:
                last_error = EmbeddingError(f"embedding 服务临时错误 HTTP {status}")
                if attempt < self.max_retries - 1:
                    delay = compute_backoff(
                        attempt,
                        base_s=self.retry_base_s,
                        max_s=self.retry_max_s,
                        retry_after=parse_retry_after(response.headers),
                    )
                    logger.warning(
                        "embedding HTTP %s，第 %s/%s 次，%.2fs 后重试",
                        status,
                        attempt + 1,
                        self.max_retries,
                        delay,
                    )
                    time.sleep(delay)
                    continue
                break

            if status != 200:
                # 400 参数错、401/403 鉴权失败：重试没有意义，直接失败
                raise EmbeddingError(
                    f"embedding HTTP {status}: {(response.text or '')[:200]}"
                )

            try:
                data = response.json()
            except ValueError as exc:
                raise EmbeddingError(f"embedding 返回非 JSON: {exc}") from exc

            items = data.get("data")
            if not isinstance(items, list) or len(items) != len(chunk):
                raise EmbeddingError(
                    f"embedding 返回数量不匹配: 期望 {len(chunk)}, 实际 {len(items or [])}"
                )

            items = sorted(items, key=lambda item: item.get("index", 0))
            result: list[list[float]] = []
            for item in items:
                vector = item.get("embedding")
                if not isinstance(vector, list) or len(vector) != self.dim:
                    raise EmbeddingError(
                        f"向量维度异常: {len(vector) if isinstance(vector, list) else 'N/A'} != {self.dim}"
                    )
                result.append(vector)
            return result

        raise EmbeddingError(
            f"embedding 连续失败（{self.max_retries} 次尝试）: {last_error}"
        )

    def health(self) -> dict:
        started = time.perf_counter()
        try:
            self.embed(["健康检查"])
            return {
                "ok": True,
                "model": self.model,
                "dim": self.dim,
                "latency_ms": round((time.perf_counter() - started) * 1000),
            }
        except Exception as exc:
            return {"ok": False, "model": self.model, "error": str(exc)[:200]}


_default_client: EmbeddingClient | None = None


def get_embedding_client() -> EmbeddingClient:
    global _default_client
    if _default_client is None:
        _default_client = EmbeddingClient()
    return _default_client


def reset_embedding_client() -> None:
    """设置变更后重建客户端（模型/维度可能已改）。"""
    global _default_client
    _default_client = None