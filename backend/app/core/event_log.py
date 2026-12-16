"""统一事件日志：结构化 JSON 日志 + 跨领域操作日志表。

规则：
- 任务内过程日志（面试生成等）继续写各自的领域日志表，但 JSON 格式统一走这里；
- 跨模块重要动作（归档、面试安排、缓存清理）同时写 `system_event_logs`；
- 任何日志失败都不能影响主业务：DB 写失败只回退告警。
"""

from __future__ import annotations

import json
import logging
from typing import Any

from app.core.observability import request_id_var
from app.core.versions import EVENT_LOG_SCHEMA_VERSION

logger = logging.getLogger("p2.event")

_LEVELS = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "warn": logging.WARNING,
    "error": logging.ERROR,
}
_SENSITIVE_KEYS = ("password", "token", "secret", "api_key", "apikey", "authorization", "cookie")


def _clean_detail(value: Any, depth: int = 0) -> Any:
    """把 detail 限制成可安全落库/落日志的小 JSON：去敏感键、截断长文本。"""
    if depth > 4:
        return "<truncated>"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:500]
    if isinstance(value, (list, tuple)):
        return [_clean_detail(item, depth + 1) for item in list(value)[:30]]
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in list(value.items())[:40]:
            key_str = str(key)[:64]
            lowered = key_str.lower()
            if any(token in lowered for token in _SENSITIVE_KEYS):
                cleaned[key_str] = "<redacted>"
            else:
                cleaned[key_str] = _clean_detail(item, depth + 1)
        return cleaned
    return str(value)[:500]


def write_log(
    *,
    category: str,
    event: str,
    message: str = "",
    level: str = "info",
    user_id: int | None = None,
    entity_type: str = "",
    entity_id: str = "",
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """写一条标准结构化 JSON 日志，返回统一的 extra 字段供调用方复用。"""
    extra_fields: dict[str, Any] = {
        "logSchema": EVENT_LOG_SCHEMA_VERSION,
        "category": category,
        "event": event,
        "entityType": entity_type,
        "entityId": str(entity_id or ""),
    }
    if user_id is not None:
        extra_fields["userId"] = int(user_id)
    if detail:
        extra_fields["detail"] = _clean_detail(detail)
    logger.log(
        _LEVELS.get(str(level).lower(), logging.INFO),
        message or f"{category}:{event}",
        extra={"extra_fields": extra_fields},
    )
    return extra_fields


def _row_payload(
    *,
    category: str,
    event: str,
    message: str,
    level: str,
    user_id: int | None,
    entity_type: str,
    entity_id: str,
    detail: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "category": str(category)[:32],
        "level": str(level)[:16],
        "event": str(event)[:64],
        "message": str(message or "")[:2000],
        "user_id": int(user_id) if user_id is not None else None,
        "entity_type": str(entity_type or "")[:32],
        "entity_id": str(entity_id or "")[:80],
        "detail": _clean_detail(detail) if detail else None,
        "request_id": str(request_id_var.get() or "-")[:64],
        "schema_version": EVENT_LOG_SCHEMA_VERSION,
    }


def record_event(
    *,
    category: str,
    event: str,
    message: str = "",
    level: str = "info",
    user_id: int | None = None,
    entity_type: str = "",
    entity_id: str = "",
    detail: dict[str, Any] | None = None,
    db=None,
    persist: bool = True,
) -> None:
    """写结构化日志；persist=True 时额外写入 system_event_logs。

    传入 `db` 时复用调用方会话（测试的 SQLite 覆盖也能生效）；未传时用独立
    SessionLocal。日志写库失败会回滚自己的会话并吞掉异常，不影响主流程。
    """
    write_log(
        category=category,
        event=event,
        message=message,
        level=level,
        user_id=user_id,
        entity_type=entity_type,
        entity_id=entity_id,
        detail=detail,
    )
    if not persist:
        return
    payload = _row_payload(
        category=category,
        event=event,
        message=message,
        level=level,
        user_id=user_id,
        entity_type=entity_type,
        entity_id=entity_id,
        detail=detail,
    )
    try:
        from app.models import SystemEventLog

        if db is not None:
            db.add(SystemEventLog(**payload))
            db.commit()
            return
        from app.database import SessionLocal

        with SessionLocal() as session:
            session.add(SystemEventLog(**payload))
            session.commit()
    except Exception as exc:  # noqa: BLE001 —— 日志表不可用不能影响业务
        try:
            if db is not None:
                db.rollback()
        except Exception:  # noqa: BLE001
            pass
        logger.debug("事件日志写库失败 event=%s: %s", event, exc)


def event_to_dict(row) -> dict[str, Any]:
    return {
        "id": row.id,
        "category": row.category,
        "level": row.level,
        "event": row.event,
        "message": row.message or "",
        "userId": row.user_id,
        "entityType": row.entity_type or "",
        "entityId": row.entity_id or "",
        "detail": row.detail,
        "requestId": row.request_id or "-",
        "schemaVersion": row.schema_version or EVENT_LOG_SCHEMA_VERSION,
        "createdAt": row.created_at.isoformat() if row.created_at else None,
    }


def dumps_for_debug(value: Any) -> str:
    return json.dumps(_clean_detail(value), ensure_ascii=False, separators=(",", ":"))