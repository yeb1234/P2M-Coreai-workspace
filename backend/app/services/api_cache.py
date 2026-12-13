"""API 读缓存：进程内 L1 + Redis L2。

设计目标不是“所有接口无脑缓存”，而是让读多写少的接口稳定命中，同时
保证写操作后能立刻失效：

- 缓存键包含规范化后的函数名、查询参数、用户维度，避免不同用户串数据；
- 命名空间带版本号，写操作只递增版本，不扫描/删除旧 key；
- TTL 加随机抖动，避免同一批 key 同时过期；
- 进程内单飞锁，热点 key 失效时只放一个请求回源；
- Redis 故障自动熔断，L1 继续工作，缓存永不阻断业务；
- 命中/回源/跳过统计，方便判断缓存到底有没有生效。

只给明确的 GET 只读接口使用。流式响应、文件响应、超大 JSON 不缓存。
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import logging
import os
import random
import threading
import time
import typing
from collections import OrderedDict
from functools import wraps
from typing import Any, Callable

from fastapi.encoders import jsonable_encoder
from starlette.responses import Response

from app.database import settings
from app.services.redis_keys import p2_key

logger = logging.getLogger(__name__)

_PREFIX = "api:cache:v1"
_L1_MAX = max(64, int(os.getenv("API_CACHE_L1_MAX", "512")))
_L1_MAX_BYTES = max(4 * 1024 * 1024, int(os.getenv("API_CACHE_L1_MAX_BYTES", str(32 * 1024 * 1024))))
_L1_TTL_CAP = max(1.0, float(os.getenv("API_CACHE_L1_TTL_CAP", "15")))
_MAX_PAYLOAD_BYTES = max(16 * 1024, int(os.getenv("API_CACHE_MAX_BYTES", str(768 * 1024))))
_VERSION_TTL = 1.5
_VERSION_KEY_TTL = 30 * 24 * 3600
_REDIS_RETRY_AFTER = 20.0

_SKIP_ARG_NAMES = {
    "db",
    "session",
    "user",
    "current_user",
    "_user",
    "_admin",
    "request",
    "response",
    "background_tasks",
}
_SKIP_CLASS_NAMES = {
    "Session",
    "AsyncSession",
    "User",
    "Request",
    "Response",
    "JSONResponse",
    "StreamingResponse",
    "FileResponse",
    "BackgroundTasks",
}

_L1: "OrderedDict[str, tuple[float, str]]" = OrderedDict()
_L1_BYTES = 0
_L1_LOCK = threading.RLock()
_VERSION_CACHE: dict[str, tuple[float, str]] = {}
_VERSION_LOCK = threading.Lock()
_LOCAL_EPOCH: dict[str, int] = {}
_KEY_LOCKS: dict[str, threading.Lock] = {}
_KEY_LOCKS_LOCK = threading.Lock()
_ASYNC_LOCKS: dict[tuple[int, str], asyncio.Lock] = {}

_REDIS = None
_REDIS_LOCK = threading.Lock()
_REDIS_DOWN_UNTIL = 0.0

_STATS = {
    "l1_hit": 0,
    "l2_hit": 0,
    "miss": 0,
    "set": 0,
    "skip": 0,
    "error": 0,
    "invalidate": 0,
    "evict": 0,
}
_STATS_LOCK = threading.Lock()


def _bump_stat(name: str, amount: int = 1) -> None:
    with _STATS_LOCK:
        _STATS[name] = int(_STATS.get(name, 0)) + amount


def _redis_client():
    """懒加载 Redis；连续失败后熔断一段时间，避免每个请求都等超时。"""
    global _REDIS, _REDIS_DOWN_UNTIL
    if time.monotonic() < _REDIS_DOWN_UNTIL:
        return None
    if _REDIS is not None:
        return _REDIS
    with _REDIS_LOCK:
        if _REDIS is not None:
            return _REDIS
        try:
            import redis

            _REDIS = redis.Redis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=0.15,
                socket_timeout=0.2,
                health_check_interval=30,
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("API 缓存 Redis 不可用: %s", exc)
            _REDIS_DOWN_UNTIL = time.monotonic() + _REDIS_RETRY_AFTER
            return None
    return _REDIS


def _mark_redis_error(exc: Exception) -> None:
    global _REDIS_DOWN_UNTIL
    _REDIS_DOWN_UNTIL = time.monotonic() + _REDIS_RETRY_AFTER
    _bump_stat("error")
    logger.debug("API 缓存 Redis 操作失败，熔断 %.0fs: %s", _REDIS_RETRY_AFTER, exc)


def _version_key(namespace: str, user_id: int | None, shared: bool) -> str:
    if shared:
        return p2_key(f"{_PREFIX}:ver:{namespace}:global")
    return p2_key(f"{_PREFIX}:ver:{namespace}:u{user_id or 0}")


def _global_version_key() -> str:
    return p2_key(f"{_PREFIX}:ver:_global")


def _read_version(key: str) -> str:
    """读版本号；Redis 不可用时退化成本进程本地 epoch。"""
    now = time.monotonic()
    with _VERSION_LOCK:
        cached = _VERSION_CACHE.get(key)
        if cached and cached[0] > now:
            return cached[1]
        local = _LOCAL_EPOCH.get(key, 0)

    remote = "0"
    client = _redis_client()
    if client is not None:
        try:
            remote = str(client.get(key) or "0")
        except Exception as exc:  # noqa: BLE001
            _mark_redis_error(exc)
    value = f"{remote}.{local}"
    with _VERSION_LOCK:
        current_local = _LOCAL_EPOCH.get(key, 0)
        if current_local != local:
            # 读 Redis 期间本进程发生了写：不能把旧版本写回缓存，否则会把
            # 刚 bump 出来的新 key 覆盖掉。保留当前 local epoch，最多多一次回源。
            value = f"{remote}.{current_local}"
        _VERSION_CACHE[key] = (now + _VERSION_TTL, value)
    return value


def _write_local_version(key: str, remote: str | None = None) -> None:
    now = time.monotonic()
    with _VERSION_LOCK:
        local = _LOCAL_EPOCH.get(key, 0) + 1
        _LOCAL_EPOCH[key] = local
        if remote is None:
            remote = _VERSION_CACHE.get(key, (0, "0"))[1].split(".", 1)[0]
        _VERSION_CACHE[key] = (now + _VERSION_TTL, f"{remote}.{local}")


def bump_api_cache(*namespaces: str, user_id: int | None = None, shared: bool = False) -> None:
    """递增命名空间版本，让相关缓存逻辑失效，不扫描旧 key。

    写接口成功后调用。用户维度缓存只影响该用户；shared=True 的写操作
    会递增全局版本，所有用户的共享缓存一起失效。
    """
    if not namespaces:
        return
    namespaces = tuple(dict.fromkeys(namespaces))
    client = _redis_client()
    for namespace in namespaces:
        key = _version_key(namespace, user_id, shared)
        remote: str | None = None
        if client is not None:
            try:
                pipe = client.pipeline()
                pipe.incr(key)
                pipe.expire(key, _VERSION_KEY_TTL)
                remote = str(pipe.execute()[0])
            except Exception as exc:  # noqa: BLE001
                _mark_redis_error(exc)
        _write_local_version(key, remote)
    if shared:
        global_key = _global_version_key()
        global_remote: str | None = None
        if client is not None:
            try:
                pipe = client.pipeline()
                pipe.incr(global_key)
                pipe.expire(global_key, _VERSION_KEY_TTL)
                global_remote = str(pipe.execute()[0])
            except Exception as exc:  # noqa: BLE001
                _mark_redis_error(exc)
        _write_local_version(global_key, global_remote)
    _bump_stat("invalidate", len(namespaces))


def clear_api_cache() -> None:
    """全站逻辑失效：递增全局版本并清空本进程 L1。"""
    client = _redis_client()
    key = _global_version_key()
    remote: str | None = None
    if client is not None:
        try:
            pipe = client.pipeline()
            pipe.incr(key)
            pipe.expire(key, _VERSION_KEY_TTL)
            remote = str(pipe.execute()[0])
        except Exception as exc:  # noqa: BLE001
            _mark_redis_error(exc)
    _write_local_version(key, remote)
    global _L1_BYTES
    with _L1_LOCK:
        _L1.clear()
        _L1_BYTES = 0
    _bump_stat("invalidate")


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
            _bump_stat("evict")


def _cache_get(key: str, ttl: float, *, count: bool = True) -> tuple[bool, str | None]:
    raw = _l1_get(key)
    if raw is not None:
        if count:
            _bump_stat("l1_hit")
        return True, raw

    client = _redis_client()
    if client is not None:
        try:
            cached = client.get(key)
            if cached is not None:
                _l1_set(key, cached, ttl)
                if count:
                    _bump_stat("l2_hit")
                return True, cached
        except Exception as exc:  # noqa: BLE001
            _mark_redis_error(exc)

    if count:
        _bump_stat("miss")
    return False, None


def _ttl_with_jitter(ttl: float) -> float:
    # ±10% 抖动，防止同一批 key 在同一秒集体过期。
    return max(1.0, float(ttl) * random.uniform(0.9, 1.1))


def _serialize_result(result: Any) -> str | None:
    if result is None or isinstance(result, Response):
        return None
    try:
        encoded = jsonable_encoder(result)
        raw = json.dumps(encoded, ensure_ascii=False, separators=(",", ":"), default=str)
    except Exception as exc:  # noqa: BLE001
        logger.debug("API 缓存序列化跳过: %s", exc)
        _bump_stat("skip")
        return None
    if len(raw.encode("utf-8")) > _MAX_PAYLOAD_BYTES:
        _bump_stat("skip")
        logger.debug("API 缓存跳过超大响应 bytes=%s", len(raw.encode("utf-8")))
        return None
    return raw


def _cache_set(key: str, result: Any, ttl: float) -> None:
    raw = _serialize_result(result)
    if raw is None:
        return
    effective_ttl = _ttl_with_jitter(ttl)
    _l1_set(key, raw, effective_ttl)
    client = _redis_client()
    if client is not None:
        try:
            client.setex(key, int(max(1, effective_ttl)), raw)
            _bump_stat("set")
        except Exception as exc:  # noqa: BLE001
            _mark_redis_error(exc)


def _key_lock(key: str) -> threading.Lock:
    with _KEY_LOCKS_LOCK:
        lock = _KEY_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _KEY_LOCKS[key] = lock
        return lock


def _async_key_lock(key: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    map_key = (id(loop), key)
    lock = _ASYNC_LOCKS.get(map_key)
    if lock is None:
        lock = asyncio.Lock()
        _ASYNC_LOCKS[map_key] = lock
    return lock


def _user_id_from_kwargs(kwargs: dict[str, Any]) -> int | None:
    for name in ("user", "current_user", "_user", "_admin"):
        candidate = kwargs.get(name)
        user_id = getattr(candidate, "id", None)
        if isinstance(user_id, int):
            return user_id
    return None


def _clean_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [_clean_value(item) for item in value]
    if isinstance(value, dict):
        return {
            str(key): _clean_value(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if value.__class__.__name__ in _SKIP_CLASS_NAMES:
        return "<skipped>"
    try:
        return jsonable_encoder(value)
    except Exception:  # noqa: BLE001
        return str(value)


def _fingerprint(func: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> str:
    payload: dict[str, Any] = {
        "fn": f"{func.__module__}.{func.__qualname__}",
        "args": [_clean_value(item) for item in args],
        "kwargs": {
            key: _clean_value(value)
            for key, value in sorted(kwargs.items())
            if key not in _SKIP_ARG_NAMES
        },
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:24]


def _resolved_signature(func: Callable[..., Any]) -> inspect.Signature:
    """把 from __future__ annotations 的字符串注解解析成真实类型。

    wrapper 的 __globals__ 属于本模块，不是原路由模块；FastAPI 如果拿到
    字符串注解，会去本模块找 User/Session，直接 NameError。显式挂一个
    已解析的 __signature__，路由依赖才能正常注册。
    """
    signature = inspect.signature(func)
    try:
        hints = typing.get_type_hints(func)
    except Exception:  # noqa: BLE001
        hints = {}
    parameters = [
        parameter.replace(annotation=hints.get(parameter.name, parameter.annotation))
        for parameter in signature.parameters.values()
    ]
    return signature.replace(
        parameters=parameters,
        return_annotation=hints.get("return", signature.return_annotation),
    )


def _cache_key(
    namespace: str,
    func: Callable[..., Any],
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    *,
    shared: bool,
) -> str:
    user_id = None if shared else _user_id_from_kwargs(kwargs)
    global_version = _read_version(_global_version_key())
    scope_version = "shared" if shared else _read_version(_version_key(namespace, user_id, False))
    scope = "shared" if shared else f"u{user_id or 0}"
    digest = _fingerprint(func, args, kwargs)
    return p2_key(
        f"{_PREFIX}:data:{namespace}:{scope}:g{global_version}:v{scope_version}:{digest}"
    )


def cached_api(namespace: str, ttl: float = 30.0, *, shared: bool = False):
    """给 GET 路由加读缓存。

    用法（必须放在 @router.get 下面、函数上面）：

        @router.get("")
        @cached_api("videos", ttl=20)
        def list_videos(...):
            ...
    """

    def decorator(func: Callable[..., Any]):
        if inspect.iscoroutinefunction(func):
            @wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any):
                key = _cache_key(namespace, func, args, kwargs, shared=shared)
                hit, raw = _cache_get(key, ttl)
                if hit and raw is not None:
                    try:
                        return json.loads(raw)
                    except json.JSONDecodeError:
                        pass
                lock = _async_key_lock(key)
                async with lock:
                    hit, raw = _cache_get(key, ttl, count=False)
                    if hit and raw is not None:
                        try:
                            return json.loads(raw)
                        except json.JSONDecodeError:
                            pass
                    result = await func(*args, **kwargs)
                    _cache_set(key, result, ttl)
                    return result

            async_wrapper.__api_cache__ = (namespace, ttl, shared)  # type: ignore[attr-defined]
            async_wrapper.__signature__ = _resolved_signature(func)  # type: ignore[attr-defined]
            return async_wrapper

        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any):
            key = _cache_key(namespace, func, args, kwargs, shared=shared)
            hit, raw = _cache_get(key, ttl)
            if hit and raw is not None:
                try:
                    return json.loads(raw)
                except json.JSONDecodeError:
                    pass
            with _key_lock(key):
                hit, raw = _cache_get(key, ttl, count=False)
                if hit and raw is not None:
                    try:
                        return json.loads(raw)
                    except json.JSONDecodeError:
                        pass
                result = func(*args, **kwargs)
                _cache_set(key, result, ttl)
                return result

        wrapper.__api_cache__ = (namespace, ttl, shared)  # type: ignore[attr-defined]
        wrapper.__signature__ = _resolved_signature(func)  # type: ignore[attr-defined]
        return wrapper

    return decorator


def invalidate_api_cache(*namespaces: str, shared: bool = False):
    """写接口成功后递增命名空间版本。

    用法（必须放在 @router.post/patch/delete 下面、函数上面）：

        @router.post("/history")
        @invalidate_api_cache("video_progress", "learning")
        def save_watch_history(...):
            ...
    """

    def decorator(func: Callable[..., Any]):
        if inspect.iscoroutinefunction(func):
            @wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any):
                result = await func(*args, **kwargs)
                bump_api_cache(
                    *namespaces,
                    user_id=_user_id_from_kwargs(kwargs),
                    shared=shared,
                )
                return result

            async_wrapper.__signature__ = _resolved_signature(func)  # type: ignore[attr-defined]
            return async_wrapper

        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any):
            result = func(*args, **kwargs)
            bump_api_cache(
                *namespaces,
                user_id=_user_id_from_kwargs(kwargs),
                shared=shared,
            )
            return result

        wrapper.__signature__ = _resolved_signature(func)  # type: ignore[attr-defined]
        return wrapper

    return decorator


def cache_stats() -> dict[str, Any]:
    with _STATS_LOCK:
        stats = dict(_STATS)
    with _L1_LOCK:
        stats["l1_size"] = len(_L1)
        stats["l1_bytes"] = _L1_BYTES
    stats["l1_max"] = _L1_MAX
    stats["l1_max_bytes"] = _L1_MAX_BYTES
    stats["redis_available"] = _redis_client() is not None
    stats["redis_retry_in"] = max(0, round(_REDIS_DOWN_UNTIL - time.monotonic(), 1))
    total = stats["l1_hit"] + stats["l2_hit"] + stats["miss"]
    stats["hit_rate"] = round((stats["l1_hit"] + stats["l2_hit"]) / total, 4) if total else 0.0
    return stats


def reset_cache_stats() -> None:
    with _STATS_LOCK:
        for key in _STATS:
            _STATS[key] = 0
