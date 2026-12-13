"""Langfuse v4 观测接入（OpenTelemetry 数据模型）。

## 为什么单独一层

主链路（FastAPI / LangGraph / RQ worker）不能因为观测后端不可用而挂掉。
所以这里所有入口都是 **fail-open**：没配、连不上、SDK 导入失败，一律退化成
no-op，只在日志里留一次原因。业务代码只认 `enabled()` / `span()` / `chat_scope()`。

## v4 与 v3 的差别（决定这里怎么写）

- v4 是 observations-first：user_id / session_id / tags / metadata 要挂在
  **每条 observation** 上，靠 `propagate_attributes()` 传播，而不是在 trace 上
  事后 `update_current_trace()`。
- LangChain / LangGraph 通过 `langfuse.langchain.CallbackHandler` 接入；
  handler 继承当前上下文里的 trace，所以调用方要先进入 `chat_scope()`。
- 默认只导出「LLM / 工具 / 显式 span」，不再全量转发 HTTP/DB 内部 span。
  这正好符合我们需要：检索、生成、任务三条线，不要噪声。

## 脱敏

`mask=` 在 SDK 序列化之后、发送之前执行：
1. 复用 `observability.redact()` 盖掉密码 / token / JWT / sk- 开头的 key；
2. `langfuse_capture_content=false` 时，把 input/output/messages/content 整体替换为
   `[hidden]`，只保留结构、耗时、token 与元数据。

## 关闭时的行为

`LANGFUSE_ENABLED=false`（默认）→ `init()` 直接返回 False，`handler()` 返回 None，
`span()` 产出 `_NullSpan`，`with_callbacks()` 原样返回配置。零网络、零依赖。
"""

from __future__ import annotations

import atexit
import contextlib
import logging
import threading
from typing import Any, Iterator

logger = logging.getLogger(__name__)

_lock = threading.RLock()
_state: dict[str, Any] = {
    "initialized": False,
    "enabled": False,
    "reason": "not_initialized",
    "client": None,
    "handler": None,
    "service": "",
    "host": "",
    "environment": "",
    "sdk": "",
}
_warned: set[str] = set()

# 命中这些键名就整值替换。不要加 "token"：tokens_in / tokens_out 是有用的
# 用量字段，误伤会让成本看板失真。
_SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "secret",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "jwt",
)


class _NullSpan:
    """关闭观测时的占位 span：调用方不用写 if。"""

    def update(self, **_kwargs: Any) -> "_NullSpan":
        return self

    def end(self, **_kwargs: Any) -> None:
        return None

    def score_trace(self, **_kwargs: Any) -> None:
        return None

    def score(self, **_kwargs: Any) -> None:
        return None


def _warn_once(key: str, message: str, *args: Any) -> None:
    if key in _warned:
        return
    _warned.add(key)
    logger.warning(message, *args)


def _settings() -> Any:
    from app.database import settings

    return settings


def _trim(value: Any, depth: int = 0) -> Any:
    """递归脱敏 + 截断，避免超长字幕把 trace 撑爆。"""
    from app.core.observability import redact

    if depth > 6:
        return str(value)[:200]
    if isinstance(value, str):
        return redact(value)[:8000]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in list(value.items())[:60]:
            key = str(k)
            # 按键名兜底：redact() 只认值里的已知前缀，密码字段本身不敏感
            # 但值可能是任意字符串，必须在键这一层拦住。
            if any(part in key.lower() for part in _SENSITIVE_KEY_PARTS):
                out[key] = "***"
            else:
                out[key] = _trim(v, depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [_trim(v, depth + 1) for v in list(value)[:60]]
    return value


def _mask(data: Any) -> Any:
    """传给 Langfuse SDK 的 mask 回调。"""
    try:
        if not getattr(_settings(), "langfuse_capture_content", True):
            return _mask_content_free(data, 0)
        return _trim(data)
    except Exception:  # mask 自己不能抛
        return "[mask-error]"


def _mask_content_free(value: Any, depth: int) -> Any:
    hidden = {"input", "output", "messages", "content", "prompt", "completion"}
    if depth > 6:
        return "[hidden]"
    if isinstance(value, dict):
        return {
            str(k): ("[hidden]" if str(k).lower() in hidden else _mask_content_free(v, depth + 1))
            for k, v in list(value.items())[:60]
        }
    if isinstance(value, (list, tuple)):
        return [_mask_content_free(v, depth + 1) for v in list(value)[:60]]
    if isinstance(value, str) and len(value) > 300:
        return "[hidden]"
    return value


def init(service: str = "backend") -> bool:
    """进程启动时调一次。返回是否真正启用。"""
    with _lock:
        if _state["initialized"]:
            return bool(_state["enabled"])
        _state["initialized"] = True
        _state["service"] = service

        try:
            cfg = _settings()
        except Exception as exc:  # 导入期还没准备好配置
            _state["reason"] = f"settings_unavailable:{type(exc).__name__}"
            _warn_once("settings", "Langfuse 未启用：配置读取失败 %s", exc)
            return False

        if not getattr(cfg, "langfuse_enabled", False):
            _state["reason"] = "disabled"
            return False

        public_key = (getattr(cfg, "langfuse_public_key", "") or "").strip()
        secret_key = (getattr(cfg, "langfuse_secret_key", "") or "").strip()
        if not public_key or not secret_key:
            _state["reason"] = "missing_keys"
            _warn_once("keys", "Langfuse 已开启但缺少 PUBLIC/SECRET KEY，按关闭处理")
            return False

        host = (getattr(cfg, "langfuse_base_url", "") or "").strip().rstrip("/")
        environment = (getattr(cfg, "langfuse_environment", "") or "").strip() or (
            "p2-lite" if getattr(cfg, "is_lite", False) else "p2-media"
        )
        try:
            import langfuse
            from langfuse import Langfuse

            client = Langfuse(
                public_key=public_key,
                secret_key=secret_key,
                base_url=host,
                environment=environment,
                release=(getattr(cfg, "langfuse_release", "") or None),
                sample_rate=float(getattr(cfg, "langfuse_sample_rate", 1.0) or 1.0),
                tracing_enabled=True,
                timeout=int(getattr(cfg, "langfuse_timeout_s", 5) or 5),
                mask=_mask,
            )
        except Exception as exc:
            _state["reason"] = f"init_failed:{type(exc).__name__}"
            _warn_once("init", "Langfuse 初始化失败，按关闭处理：%s", exc)
            return False

        _state.update(
            enabled=True,
            reason="ok",
            client=client,
            host=host,
            environment=environment,
            sdk=getattr(langfuse, "__version__", ""),
        )
        atexit.register(shutdown)
        logger.info(
            "Langfuse tracing 已启用",
            extra={
                "extra_fields": {
                    "langfuse_host": host,
                    "langfuse_environment": environment,
                    "langfuse_sdk": _state["sdk"],
                    "service": service,
                }
            },
        )
        return True


def enabled() -> bool:
    return bool(_state["enabled"])


def status() -> dict[str, Any]:
    """给 /api/ops 用的只读状态，不包含任何 key。"""
    return {
        "enabled": bool(_state["enabled"]),
        "reason": _state["reason"],
        "host": _state["host"],
        "environment": _state["environment"],
        "service": _state["service"],
        "sdk": _state["sdk"],
    }


def _client():
    client = _state.get("client")
    if client is None:
        raise RuntimeError("langfuse client not initialized")
    return client


def probe() -> dict[str, Any]:
    """真实打一次鉴权请求，用于 ops 自检（不要在健康检查里默认调）。"""
    if not enabled():
        return {"ok": False, "reason": _state["reason"]}
    try:
        return {"ok": bool(_client().auth_check()), "reason": "ok"}
    except Exception as exc:
        return {"ok": False, "reason": f"{type(exc).__name__}: {exc}"[:300]}


def langchain_handler():
    """LangChain / LangGraph 回调；不可用时返回 None。"""
    if not enabled():
        return None
    with _lock:
        if _state["handler"] is not None:
            return _state["handler"]
        try:
            from langfuse.langchain import CallbackHandler

            _state["handler"] = CallbackHandler()
        except Exception as exc:
            _state["enabled"] = False
            _state["reason"] = f"langchain_handler_unavailable:{type(exc).__name__}"
            _warn_once("handler", "Langfuse LangChain handler 不可用，关闭追踪：%s", exc)
            return None
        return _state["handler"]


def with_callbacks(config: dict | None = None) -> dict:
    """把 CallbackHandler 合并进 LangChain 的 config。关闭时原样返回。"""
    cfg = dict(config or {})
    handler = langchain_handler()
    if handler is None:
        return cfg
    callbacks = list(cfg.get("callbacks") or [])
    callbacks.append(handler)
    cfg["callbacks"] = callbacks
    return cfg


@contextlib.contextmanager
def propagate(
    *,
    user_id: str | int | None = None,
    session_id: str | None = None,
    tags: list[str] | None = None,
    metadata: dict | None = None,
    trace_name: str | None = None,
) -> Iterator[None]:
    """v4 的 trace 属性传播；关闭 / 失败时退化为普通上下文。"""
    if not enabled():
        yield
        return
    try:
        from langfuse import propagate_attributes

        ctx = propagate_attributes(
            user_id=str(user_id) if user_id is not None else None,
            session_id=session_id or None,
            tags=tags or None,
            metadata=_trim(metadata) if metadata else None,
            trace_name=trace_name,
        )
    except Exception as exc:
        _warn_once("propagate", "Langfuse propagate_attributes 不可用：%s", exc)
        yield
        return
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(ctx)
        except Exception as exc:
            _warn_once("propagate-enter", "Langfuse 属性传播失败：%s", exc)
            yield
            return
        yield


@contextlib.contextmanager
def span(
    name: str,
    *,
    as_type: str = "span",
    input: Any = None,
    metadata: dict | None = None,
    model: str | None = None,
) -> Iterator[Any]:
    """显式 observation。关闭时给 _NullSpan，调用方无需分支。"""
    if not enabled():
        yield _NullSpan()
        return
    try:
        cm = _client().start_as_current_observation(
            name=name,
            as_type=as_type,
            input=_trim(input) if input is not None else None,
            metadata=_trim(metadata) if metadata else None,
            model=model,
        )
    except Exception as exc:
        _warn_once("span", "Langfuse span 创建失败：%s", exc)
        yield _NullSpan()
        return
    # 业务异常交给 SDK 的 context manager 记录到 observation，再原样抛出。
    with cm as observation:
        yield observation


@contextlib.contextmanager
def chat_scope(
    *,
    user_id: str | int | None = None,
    session_id: str | None = None,
    intent: str | None = None,
    message: str | None = None,
    channel: str = "chat",
) -> Iterator[Any]:
    """一轮对话的根 observation + trace 属性。

    先建 span 再传播属性：这样根 span 本身也在 trace 里，而后续的
    LangGraph / 检索 / 工具 observation 都能继承 user_id 与 session_id。
    """
    if not enabled():
        yield _NullSpan()
        return
    tags = ["p2", channel]
    if intent:
        tags.append(str(intent))
    with span(
        "assistant.chat",
        as_type="agent",
        input={"message": message} if message else None,
        metadata={"intent": intent, "channel": channel},
    ) as observation:
        with propagate(
            user_id=user_id,
            session_id=session_id,
            tags=tags,
            metadata={"intent": intent, "channel": channel},
            trace_name="assistant.chat",
        ):
            yield observation


@contextlib.contextmanager
def job_scope(*, job_id: str, kind: str = "ai_job", user_id: str | int | None = None) -> Iterator[Any]:
    """worker 任务根 observation。job_id 同时作为检索日志的 request_id。"""
    if not enabled():
        yield _NullSpan()
        return
    with span(
        f"job.{kind}",
        as_type="span",
        input={"job_id": job_id},
        metadata={"job_id": job_id, "kind": kind},
    ) as observation:
        with propagate(
            user_id=user_id,
            tags=["p2", "worker", kind],
            metadata={"job_id": job_id},
            trace_name=f"job.{kind}",
        ):
            yield observation


def score_current(
    name: str,
    value: float | str,
    *,
    comment: str | None = None,
    data_type: str | None = None,
) -> None:
    """给当前 trace 打分（用户反馈 / 自动评估）。"""
    if not enabled():
        return
    try:
        _client().score_current_trace(
            name=name,
            value=value,
            comment=comment,
            data_type=data_type,
        )
    except Exception as exc:
        _warn_once("score", "Langfuse 打分失败：%s", exc)


def current_trace_id() -> str | None:
    if not enabled():
        return None
    try:
        return _client().get_current_trace_id()
    except Exception:
        return None


def flush() -> None:
    if not enabled():
        return
    try:
        _client().flush()
    except Exception:
        pass


def shutdown() -> None:
    """进程退出前把缓冲区刷出去；重复调用安全。"""
    if not _state.get("enabled"):
        return
    try:
        _client().shutdown()
    except Exception:
        pass
    finally:
        _state["enabled"] = False


def reset_for_tests() -> None:
    """测试用：把单例打回未初始化。"""
    with _lock:
        for key in ("initialized", "enabled", "client", "handler"):
            _state[key] = False if key in ("initialized", "enabled") else None
        _state["reason"] = "not_initialized"
        _state["service"] = ""
        _state["host"] = ""
        _state["environment"] = ""
        _state["sdk"] = ""
        _warned.clear()
