"""统一对象缓存接口（L1 进程内 + L2 Redis）。

和 `api_cache`（HTTP GET 响应缓存 + 命名空间版本失效）分工：
- `api_cache` 负责路由响应缓存，写接口 bump 版本；
- `cache_store` 负责业务对象缓存（题库列表、联网检索、画像、出题结果等），
  支持显式版本 key、JSON 序列化、单进程 L1 热点、Redis 共享 L2、降级与统计。

任何缓存故障都不会向上抛错：读失败当 miss，写失败只记日志。
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import OrderedDict
from typing import Any, Callable

from app.core.versions import OBJECT_CACHE_SCHEMA_VERSION

logger = logging.getLogger(__name__)

_L1_LOCK = threading.Lock()
_L1: "OrderedDict[str, tuple[float, str]]" = OrderedDict()
_L1_BYTES = 0
_L1_MAX = 256
_L1_MAX_BYTES = 16 * 1024 * 1024
_L1_TTL_CAP = 60.0
_MAX_PAYLOAD_BYTES = 2 * 1024 * 1024

_STATS_LOCK = threading.Lock()
_STATS: dict[str, int] = {
    "l1_hit": 0,
    "l2_hit": 0,
    "miss": 0,
    "set": 0,
    "skip": 0,
    "evict": 0,
    "error": 0,
}

_REDIS_LOCK = threading.Lock()
_REDIS_CLIENT = None
_REDIS_DOWN_UNTIL = 0.0
_REDIS_RETRY_SECONDS = 20.0

_NS_RE = re.compile(r"[^a-zA-Z0-9_.:-]+")


def _bump(stat: str, amount: int = 1) -> None:
    with _STATS_LOCK:
        _STATS[stat] = _STATS.get(stat, 0) + amount


def _redis_client():
    """懒加载共享 Redis；连接失败后短暂熔断，避免每条缓存都等超时。"""
    global _REDIS_CLIENT, _REDIS_DOWN_UNTIL
    now = time.monotonic()
    if _REDIS_CLIENT is not None:
        return _REDIS_CLIENT
    if now < _REDIS_DOWN_UNTIL:
        return None
    with _REDIS_LOCK:
        if _REDIS_CLIENT is not None:
            return _REDIS_CLIENT
        if time.monotonic() < _REDIS_DOWN_UNTIL:
            return None
        try:
            import redis

            from app.database import settings

            _REDIS_CLIENT = redis.Redis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=0.15,
                socket_timeout=0.2,
            )
        except Exception as exc:  # noqa: BLE001
            _REDIS_DOWN_UNTIL = time.monotonic() + _REDIS_RETRY_SECONDS
            _bump("error")
            logger.debug("对象缓存 Redis 初始化失败: %s", exc)
            return None
    return _REDIS_CLIENT


def _mark_redis_error(exc: Exception) -> None:
    global _REDIS_CLIENT, _REDIS_DOWN_UNTIL
    _REDIS_DOWN_UNTIL = time.monotonic() + _REDIS_RETRY_SECONDS
    _REDIS_CLIENT = None
    _bump("error")
    logger.debug("对象缓存 Redis 失败，熔断 %.0fs: %s", _REDIS_RETRY_SECONDS, exc)


def _normalize_namespace(namespace: str) -> str:
    cleaned = _NS_RE.sub("_", str(namespace or "default")).strip("_")
    return (cleaned or "default")[:64]


def cache_key(namespace: str, *parts: Any, version: str = "") -> str:
    """构造带版本与参数指纹的缓存 key。

    参数按 JSON（sort_keys）规范化后取 sha256 前 24 位；任何字段变化都会得到
    新 key。`version` 建议包含 schema 版本 + 数据/提示词版本。
    """
    import hashlib

    from app.services.redis_keys import p2_key

    payload = {
        "schema": OBJECT_CACHE_SCHEMA_VERSION,
        "version": str(version or ""),
        "parts": list(parts),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return p2_key(f"obj:{OBJECT_CACHE_SCHEMA_VERSION}:{_normalize_namespace(namespace)}:{digest}")


def _l1_get(key: str) -> str | None:
    global _L1_BYTES
    now = time.monotonic()
    with _L1_LOCK:
        item = _L1.get(key)
        if item is None:
            return None
        expires_at, raw = item
        if expires_at <= now:
            _L1.pop(key, None)
            _L1_BYTES = max(0, _L1_BYTES - len(raw.encode("utf-8")))
            return None
        _L1.move_to_end(key)
        return raw


def _l1_set(key: str, raw: str, ttl: float) -> None:
    global _L1_BYTES
    size = len(raw.encode("utf-8"))
    with _L1_LOCK:
        previous = _L1.pop(key, None)
        if previous is not None:
            _L1_BYTES = max(0, _L1_BYTES - len(previous[1].encode("utf-8")))
        _L1[key] = (time.monotonic() + min(ttl, _L1_TTL_CAP), raw)
        _L1_BYTES += size
        while len(_L1) > _L1_MAX or _L1_BYTES > _L1_MAX_BYTES:
            _, (_, evicted) = _L1.popitem(last=False)
            _L1_BYTES = max(0, _L1_BYTES - len(evicted.encode("utf-8")))
            _bump("evict")


def lookup(key: str) -> tuple[bool, Any]:
    """读取 JSON 缓存，返回 (hit, value)。L1 命中后不再打 Redis。"""
    raw = _l1_get(key)
    if raw is not None:
        try:
            _bump("l1_hit")
            return True, json.loads(raw)
        except json.JSONDecodeError:
            with _L1_LOCK:
                _L1.pop(key, None)

    client = _redis_client()
    if client is not None:
        try:
            cached = client.get(key)
            if cached is not None:
                _l1_set(key, cached, _L1_TTL_CAP)
                _bump("l2_hit")
                return True, json.loads(cached)
        except Exception as exc:  # noqa: BLE001
            _mark_redis_error(exc)

    _bump("miss")
    return False, None


def put(key: str, value: Any, ttl: int | float) -> bool:
    """写入 JSON 缓存；超大对象或 ttl<=0 自动跳过。"""
    try:
        ttl_float = float(ttl)
    except (TypeError, ValueError):
        ttl_float = 0.0
    if ttl_float <= 0:
        _bump("skip")
        return False
    try:
        raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    except Exception as exc:  # noqa: BLE001
        _bump("skip")
        logger.debug("对象缓存序列化跳过: %s", exc)
        return False
    if len(raw.encode("utf-8")) > _MAX_PAYLOAD_BYTES:
        _bump("skip")
        logger.debug("对象缓存跳过超大对象 bytes=%s", len(raw.encode("utf-8")))
        return False

    _l1_set(key, raw, ttl_float)
    client = _redis_client()
    if client is not None:
        try:
            client.setex(key, int(max(1, ttl_float)), raw)
        except Exception as exc:  # noqa: BLE001
            _mark_redis_error(exc)
    _bump("set")
    return True


def remember(
    key: str,
    builder: Callable[[], Any],
    ttl: int | float,
    *,
    label: str = "",
) -> Any:
    """read-through：命中返回缓存，未命中执行 builder 并写回。"""
    hit, value = lookup(key)
    if hit:
        return value
    data = builder()
    if data is not None:
        put(key, data, ttl)
    return data


def forget(key: str) -> None:
    global _L1_BYTES
    with _L1_LOCK:
        previous = _L1.pop(key, None)
        if previous is not None:
            _L1_BYTES = max(0, _L1_BYTES - len(previous[1].encode("utf-8")))
    client = _redis_client()
    if client is not None:
        try:
            client.delete(key)
        except Exception as exc:  # noqa: BLE001
            _mark_redis_error(exc)


def clear_local() -> None:
    """清空进程内 L1 缓存（不影响 Redis）。"""
    global _L1_BYTES
    with _L1_LOCK:
        _L1.clear()
        _L1_BYTES = 0


def clear_all() -> int:
    """清空 L1 + Redis 中所有对象缓存 key，返回删除数量（管理端手动清缓存用）。"""
    clear_local()
    deleted = 0
    client = _redis_client()
    if client is None:
        return deleted
    try:
        from app.services.redis_keys import p2_key

        pattern = p2_key(f"obj:{OBJECT_CACHE_SCHEMA_VERSION}:*")
        batch: list[str] = []
        for key in client.scan_iter(match=pattern, count=500):
            batch.append(key)
            if len(batch) >= 200:
                deleted += int(client.delete(*batch) or 0)
                batch.clear()
        if batch:
            deleted += int(client.delete(*batch) or 0)
    except Exception as exc:  # noqa: BLE001
        _mark_redis_error(exc)
    return deleted


def reset_stats() -> None:
    with _STATS_LOCK:
        for key in _STATS:
            _STATS[key] = 0


def stats() -> dict[str, Any]:
    with _STATS_LOCK:
        data = dict(_STATS)
    with _L1_LOCK:
        data["l1_size"] = len(_L1)
        data["l1_bytes"] = _L1_BYTES
    data["l1_max"] = _L1_MAX
    data["l1_max_bytes"] = _L1_MAX_BYTES
    data["redis_available"] = _redis_client() is not None
    data["redis_retry_in"] = max(0, round(_REDIS_DOWN_UNTIL - time.monotonic(), 1))
    total = data["l1_hit"] + data["l2_hit"] + data["miss"]
    data["hit_rate"] = round((data["l1_hit"] + data["l2_hit"]) / total, 4) if total else 0.0
    return data