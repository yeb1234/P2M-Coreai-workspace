"""专用 reranker 客户端（cross-encoder，走硅基流动 API）。

为什么换掉原来的 LLM listwise
----------------------------
原来是把 20 个候选拼进 prompt 让 LLM 排序，两个硬伤：
- 慢：实测 5 秒，因为它要先生成几百字再排序
- 不稳：概率性输出，同一条查询两次结果可能不同。实测「今天天气怎么样」
  偶尔还是会返回 3 条无关内容

cross-encoder 直接算 query-doc 的匹配分，不生成文本：
- 快：20 个候选约 100-300ms
- 确定性：同一输入同一输出
- **分数可以当绝对阈值用**：实测相关 0.99、无关 0.000016，差 6 万倍。
  这一点尤其重要 —— 向量检索的余弦分挤在 0.4-0.6，从来没法定阈值。

为什么用硅基流动而不是本地 LM Studio
----------------------------------
LM Studio 的 /v1/rerank 接口支持不好（模型能加载，但接口不暴露或不一致）。
硅基流动提供标准 /v1/rerank，模型是 BAAI/bge-reranker-v2-m3 ——
和库里 embedding 用的 bge-m3 同一家族，语义空间一致。

限流与失败策略
--------------
硅基流动 reranker 公开限流 RPM 2000 / TPM 500k，实际是动态阈值。
这里按客户端共享的 RPM/TPM 滑动窗口排队，429 优先读 Retry-After，
没有就指数退避 + 抖动；只重试 408/409/425/429/5xx 与网络异常。
重试耗尽或配置类错误（400/401/403）返回 None，由调用方 fallback 到 LLM 重排。
"""

from __future__ import annotations

import logging
import time

import httpx

from app.database import settings
from app.services.upstream_rate_limit import (
    RETRYABLE_STATUS,
    classify_rate_limit_reason,
    compute_backoff,
    estimate_tokens,
    get_shared_limiter,
    parse_retry_after,
)

logger = logging.getLogger(__name__)


def rerank_available() -> bool:
    return bool(settings.rerank_api_key and settings.rerank_api_url and settings.rerank_model)


def rerank(
    query: str,
    documents: list[str],
    *,
    top_n: int | None = None,
    timeout_s: float | None = None,
    attempt_limit: int | None = None,
    wait_limit_s: float | None = None,
) -> list[tuple[int, float]] | None:
    """返回 [(原始下标, 相关性分数)]，按分数降序。

    失败返回 None —— 调用方应当 fallback 到 LLM 重排，而不是让检索挂掉。
    attempt_limit / wait_limit_s 供回答后的补充引用等「可等可不等的非关键
    重排」收紧等待预算；默认沿用 settings 里的完整重试策略。
    """
    if not rerank_available():
        return None
    if not documents:
        return []
    query = (query or "").strip()
    if not query:
        return None

    timeout = float(timeout_s or settings.rerank_timeout_s or 12.0)
    max_attempts = max(1, int(attempt_limit or settings.rerank_max_retries or 4))
    base_s = float(settings.rerank_retry_base_s or 1.0)
    max_s = float(settings.rerank_retry_max_s or 20.0)
    check_docs = [(d or "")[:1200] for d in documents]
    estimated_tokens = estimate_tokens([query, *check_docs])
    limiter = get_shared_limiter(
        f"rerank:{settings.rerank_api_url}",
        rpm=int(settings.rerank_rpm),
        tpm=int(settings.rerank_tpm),
    )

    body = {
        "model": settings.rerank_model,
        "query": query,
        "documents": check_docs,
        "top_n": min(top_n or len(check_docs), len(check_docs)),
        "return_documents": False,
    }
    headers = {
        "Authorization": f"Bearer {settings.rerank_api_key}",
        "Content-Type": "application/json",
    }

    data = None
    last_error = "未知错误"
    for attempt in range(max_attempts):
        if not limiter.acquire(estimated_tokens, max_wait_s=wait_limit_s):
            logger.warning(
                "rerank 客户端限流等待超过 %.2fs，跳过本次重排",
                float(wait_limit_s or 0.0),
            )
            return None
        try:
            with httpx.Client(timeout=timeout) as client:
                resp = client.post(settings.rerank_api_url, json=body, headers=headers)
        except httpx.HTTPError as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < max_attempts - 1:
                delay = compute_backoff(attempt, base_s=base_s, max_s=max_s)
                logger.warning(
                    "rerank 网络异常，第 %s/%s 次，%.2fs 后重试: %s",
                    attempt + 1,
                    max_attempts,
                    delay,
                    type(exc).__name__,
                )
                time.sleep(delay)
                continue
            break

        status = resp.status_code
        if status == 429:
            text = (resp.text or "")[:500]
            reason = classify_rate_limit_reason(text)
            retry_after = parse_retry_after(resp.headers, text)
            delay = compute_backoff(
                attempt,
                base_s=base_s,
                max_s=max_s,
                retry_after=retry_after,
            )
            limiter.penalize(delay)
            last_error = f"HTTP 429 限流（{reason}）"
            logger.warning(
                "rerank 被限流 attempt=%s/%s reason=%s retry_after=%s wait=%.2fs",
                attempt + 1,
                max_attempts,
                reason,
                retry_after,
                delay,
            )
            if attempt < max_attempts - 1:
                # 共享冷却在下次 acquire 中等待
                continue
            break

        if status in RETRYABLE_STATUS:
            last_error = f"HTTP {status}"
            if attempt < max_attempts - 1:
                delay = compute_backoff(
                    attempt,
                    base_s=base_s,
                    max_s=max_s,
                    retry_after=parse_retry_after(resp.headers),
                )
                logger.warning(
                    "rerank HTTP %s，第 %s/%s 次，%.2fs 后重试",
                    status,
                    attempt + 1,
                    max_attempts,
                    delay,
                )
                time.sleep(delay)
                continue
            break

        if status != 200:
            last_error = f"HTTP {status}: {(resp.text or '')[:160]}"
            break

        try:
            data = resp.json()
        except ValueError as exc:
            last_error = f"返回非 JSON: {exc}"
            break
        break

    if data is None:
        logger.warning("rerank 调用失败（%s），返回 None 由调用方降级", last_error)
        return None

    results = data.get("results")
    if not isinstance(results, list) or not results:
        logger.warning("rerank 返回结构异常: %s", str(data)[:120])
        return None

    parsed: list[tuple[int, float]] = []
    for item in results:
        try:
            index = int(item["index"])
            score = float(item["relevance_score"])
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= index < len(documents):
            parsed.append((index, score))

    if not parsed:
        return None
    parsed.sort(key=lambda pair: pair[1], reverse=True)
    return parsed