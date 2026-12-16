"""面试出题结果缓存：同一用户、同一输入、同一版本组合直接复用上次结果。

缓存 key 包含：
- kind（plan / jd）与规范化输入（公司、岗位、薪资、JD、简历、时长、风格）
- userId（按用户隔离，避免简历内容跨用户复用）
- promptVersion / resultSchema / 题库数据版本（plan）/ 当前模型路由指纹

提示词或题库或模型配置变化时 key 自动变化，不会拿到旧版本结果。
Redis/L1 不可用时按 miss 处理，正常走生成流程。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Any

from app.core.versions import (
    INTERVIEW_RESULT_SCHEMA_VERSION,
    OBJECT_CACHE_SCHEMA_VERSION,
    app_version,
    prompt_version as _prompt_version,
)
from app.services import cache_store

logger = logging.getLogger(__name__)

_WS_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class GenerationFingerprint:
    kind: str
    userId: int
    inputHash: str
    cacheKey: str
    promptVersion: str
    resultVersion: str
    bankVersion: str
    modelRoute: str
    cacheVersion: str
    normalizedPayload: dict[str, Any]

    def summary(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("normalizedPayload", None)
        data.pop("cacheKey", None)
        return data


def _clean(value: Any, limit: int) -> str:
    text = str(value or "").strip().replace("\r\n", "\n").replace("\r", "\n")
    text = _WS_RE.sub(" ", text)
    return text[:limit]


def _clean_multiline(value: Any, limit: int) -> str:
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    lines = [line.rstrip() for line in text.split("\n")]
    compact = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
    return compact[:limit]


def _normalize_llm_provider(value: Any) -> str:
    mode = str(value or "auto").strip().lower()
    return mode if mode in ("auto", "local", "external") else "auto"


def _normalize_llm_model(value: Any) -> str:
    return str(value or "").replace("\x00", "").strip()[:120]


def _normalize_payload(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    llm_provider = _normalize_llm_provider(
        payload.get("llm_provider", payload.get("llmProvider"))
    )
    llm_model = _normalize_llm_model(
        payload.get("llm_model", payload.get("llmModel"))
    )
    if kind == "jd":
        return {
            "company": _clean(payload.get("company"), 80),
            "role": _clean(payload.get("role"), 80),
            "salary": _clean(payload.get("salary"), 40),
            "extra": _clean(payload.get("extra"), 500),
            "llmProvider": llm_provider,
            "llmModel": llm_model,
        }
    from app.services.interview_plan import (  # 延迟导入，避免服务初始化时拉起重依赖
        MAX_JD_CHARS,
        MAX_RESUME_CHARS,
        normalize_styles,
    )

    raw_duration = payload.get("durationMinutes", payload.get("duration_minutes", 60))
    try:
        duration = max(20, min(180, int(raw_duration or 60)))
    except (TypeError, ValueError):
        duration = 60
    return {
        "company": _clean(payload.get("company"), 80),
        "role": _clean(payload.get("role"), 80),
        "salary": _clean(payload.get("salary"), 40),
        "jd": _clean_multiline(payload.get("jd"), MAX_JD_CHARS),
        "resume": _clean_multiline(payload.get("resume"), MAX_RESUME_CHARS),
        "durationMinutes": duration,
        # 风格顺序不影响出题语义，排序后做指纹，避免仅顺序不同就判为未命中
        "styles": sorted(normalize_styles(payload.get("styles") or [])),
        "llmProvider": llm_provider,
        "llmModel": llm_model,
    }


def load_runtime_settings_snapshot(db: Any = None) -> dict[str, Any]:
    """用调用方已有的 db 会话读设置页保存的模型配置（不额外建连、不阻塞提交）。

    读不到或表缺失时返回空字典，模型路由指纹回落到环境变量。
    """
    if db is None:
        return {}
    try:
        from app.models import AppSetting
        from app.services.admin_settings import ASSISTANT_RUNTIME_SETTINGS_KEY

        with db.begin_nested():
            row = (
                db.query(AppSetting)
                .filter(AppSetting.key == ASSISTANT_RUNTIME_SETTINGS_KEY)
                .first()
            )
        if row is None or not row.value:
            return {}
        data = json.loads(row.value)
        return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001 —— 设置不可读不影响出题
        logger.debug("读取助手运行时设置快照失败: %s", exc)
        return {}


def _model_route(
    runtime: dict[str, Any] | None = None,
    llm_provider: str | None = None,
    llm_model: str | None = None,
) -> str:
    """当前模型路由指纹：请求通道 + provider 顺序 + 每个通道的 model/base_url（不含密钥）。

    只读传入的运行时设置快照与环境变量，不查库、不构建模型客户端，
    避免提交任务时被数据库或上游配置拖慢。
    """
    runtime = runtime if isinstance(runtime, dict) else {}
    try:
        from app.database import settings
    except Exception:  # noqa: BLE001
        settings = None
    policy = str(
        runtime.get("llm_usage_policy") or getattr(settings, "llm_usage_policy", "") or "external_first"
    ).lower()
    if policy == "local_only":
        order = ["local"]
    elif policy == "external_only":
        order = ["external"]
    elif policy == "local_first":
        order = ["local", "external"]
    else:
        policy = "external_first"
        order = ["external", "local"]
    requested = _normalize_llm_provider(llm_provider)
    # 用户显式指定本地/外部时严格单通道；缓存指纹也必须把自动策略与实际所选通道区分开
    if requested in ("local", "external"):
        order = [requested]
        policy = f"forced_{requested}"
    model_attrs = {
        "external": ("external_model", "external_llm_model", "external_base_url", "external_llm_base_url"),
        "local": ("local_model", "openai_model", "local_base_url", "openai_base_url"),
    }
    override = _normalize_llm_model(llm_model)
    parts: list[list[str]] = [
        ["policy", policy],
        ["requested", requested],
        ["requestedModel", override],
    ]
    for provider in order:
        model_key, model_attr, base_key, base_attr = model_attrs[provider]
        model = runtime.get(model_key) or getattr(settings, model_attr, "") or ""
        if override and requested in ("local", "external") and provider == requested:
            model = override
        base_url = runtime.get(base_key) or getattr(settings, base_attr, "") or ""
        parts.append([provider, str(model), str(base_url)])
    raw = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _bank_version(kind: str) -> str:
    if kind != "plan":
        return ""
    try:
        from app.services.interview_library import data_version

        return str(data_version() or "")
    except Exception as exc:  # noqa: BLE001
        logger.debug("读取题库版本失败: %s", exc)
        return "unknown"


def cache_enabled() -> bool:
    try:
        from app.database import settings

        return bool(settings.interview_generation_cache_enabled)
    except Exception:  # noqa: BLE001
        return True


def cache_ttl() -> int:
    try:
        from app.database import settings

        return max(0, int(settings.interview_generation_cache_ttl))
    except Exception:  # noqa: BLE001
        return 7 * 24 * 3600


def build_fingerprint(
    kind: str,
    payload: dict[str, Any],
    user_id: int,
    *,
    runtime: dict[str, Any] | None = None,
) -> GenerationFingerprint:
    normalized = _normalize_payload(kind, payload if isinstance(payload, dict) else {})
    prompt_ver = _prompt_version(kind)
    bank_ver = _bank_version(kind)
    model_route = _model_route(
        runtime, normalized.get("llmProvider"), normalized.get("llmModel")
    )
    signed = {
        "kind": kind,
        "userId": int(user_id),
        "payload": normalized,
        "promptVersion": prompt_ver,
        "resultVersion": INTERVIEW_RESULT_SCHEMA_VERSION,
        "bankVersion": bank_ver,
        "modelRoute": model_route,
        "cacheVersion": OBJECT_CACHE_SCHEMA_VERSION,
    }
    raw = json.dumps(signed, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    input_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    key = cache_store.cache_key(
        f"interview_generation:{kind}",
        {"userId": int(user_id), "payload": normalized},
        version=(
            f"{OBJECT_CACHE_SCHEMA_VERSION}:{prompt_ver}:{INTERVIEW_RESULT_SCHEMA_VERSION}:"
            f"{bank_ver}:{model_route}"
        ),
    )
    return GenerationFingerprint(
        kind=kind,
        userId=int(user_id),
        inputHash=input_hash,
        cacheKey=key,
        promptVersion=prompt_ver,
        resultVersion=INTERVIEW_RESULT_SCHEMA_VERSION,
        bankVersion=bank_ver,
        modelRoute=model_route,
        cacheVersion=OBJECT_CACHE_SCHEMA_VERSION,
        normalizedPayload=normalized,
    )


def lookup(
    kind: str,
    fingerprint: GenerationFingerprint,
    *,
    job_id: str = "",
    user_id: int | None = None,
) -> tuple[bool, dict[str, Any] | None, str | None]:
    """返回 (hit, result, sourceJobId)。任何异常/脏数据都按 miss 处理。"""
    if not cache_enabled():
        return False, None, None
    hit, value = cache_store.lookup(fingerprint.cacheKey)
    if not hit or not isinstance(value, dict):
        return False, None, None
    result = value.get("result")
    if not isinstance(result, dict) or not result:
        return False, None, None
    source_job_id = str(value.get("sourceJobId") or "") or None
    logger.info(
        "面试出题缓存命中 kind=%s user=%s job=%s source=%s app=%s prompt=%s",
        kind,
        user_id if user_id is not None else fingerprint.userId,
        job_id or "-",
        source_job_id or "-",
        app_version(),
        fingerprint.promptVersion,
        extra={
            "extra_fields": {
                "cacheHit": True,
                "kind": kind,
                "sourceJobId": source_job_id,
                "promptVersion": fingerprint.promptVersion,
                "resultVersion": fingerprint.resultVersion,
                "inputHash": fingerprint.inputHash[:16],
            }
        },
    )
    return True, result, source_job_id


def store(
    kind: str,
    fingerprint: GenerationFingerprint,
    *,
    job_id: str,
    result: dict[str, Any],
) -> bool:
    if not cache_enabled():
        return False
    ttl = cache_ttl()
    if ttl <= 0 or not isinstance(result, dict) or not result:
        return False
    payload = {
        "result": result,
        "sourceJobId": job_id,
        "createdAt": datetime.now().isoformat(timespec="seconds"),
        "inputHash": fingerprint.inputHash,
        "promptVersion": fingerprint.promptVersion,
        "resultVersion": fingerprint.resultVersion,
        "bankVersion": fingerprint.bankVersion,
        "modelRoute": fingerprint.modelRoute,
    }
    saved = cache_store.put(fingerprint.cacheKey, payload, ttl)
    if saved:
        logger.info(
            "面试出题结果已写入缓存 kind=%s user=%s job=%s ttl=%s",
            kind,
            fingerprint.userId,
            job_id,
            ttl,
        )
    return saved