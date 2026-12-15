"""灵境小助手运行参数版本（预设）。

为什么要单独做一层：
- 本地模型和外部 API 的地址、模型名、超时经常要按场景切（离线演示、全量测试、
  线上外部通道），但 `assistant_runtime_settings` 只有一份，改本地容易顺手
  把外部通道也覆盖掉。
- 这里把参数按通道拆成可命名的版本：本地版本只包含 `local_*` 与路由策略，
  应用时只覆盖这一段，外部通道原样保留；反过来也一样。
- API Key 不进版本：版本文件只描述「怎么连、怎么退避」，密钥仍只存在运行时
  设置里，避免多一份泄露面。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime

from app.database import SessionLocal
from app.models import AppSetting

ASSISTANT_PRESETS_KEY = "assistant_runtime_presets"
MAX_PRESETS = 20
MAX_NAME_LEN = 40
MAX_NOTE_LEN = 200

LOCAL_FIELDS = (
    "local_base_url",
    "local_model",
    "local_timeout_s",
    "local_max_attempts",
    "local_retry_base_delay_s",
    "local_retry_max_delay_s",
    "local_no_reasoning",
    "local_prompt_suffix",
    "local_error_hint",
    "local_degraded_notice",
)
EXTERNAL_FIELDS = (
    "external_base_url",
    "external_model",
    "external_timeout_s",
    "external_max_attempts",
    "external_retry_base_delay_s",
    "external_retry_max_delay_s",
    "external_no_reasoning",
    "external_prompt_suffix",
    "external_error_hint",
    "external_degraded_notice",
)
SHARED_FIELDS = ("llm_usage_policy",)

SCOPE_FIELDS: dict[str, tuple[str, ...]] = {
    "local": LOCAL_FIELDS + SHARED_FIELDS,
    "external": EXTERNAL_FIELDS + SHARED_FIELDS,
    "all": LOCAL_FIELDS + EXTERNAL_FIELDS + SHARED_FIELDS,
}

SCOPE_LABELS = {"local": "本地通道", "external": "外部通道", "all": "两条通道"}


class PresetError(Exception):
    """预设业务错误，路由层统一转 4xx。"""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _empty_store() -> dict:
    return {"version": 1, "items": []}


def load_store() -> dict:
    db = SessionLocal()
    try:
        row = db.query(AppSetting).filter(AppSetting.key == ASSISTANT_PRESETS_KEY).first()
        if not row:
            return _empty_store()
        try:
            data = json.loads(row.value or "{}")
        except Exception:
            return _empty_store()
        items = data.get("items") if isinstance(data, dict) else None
        return {"version": 1, "items": items if isinstance(items, list) else []}
    finally:
        db.close()


def save_store(store: dict) -> None:
    db = SessionLocal()
    try:
        row = db.query(AppSetting).filter(AppSetting.key == ASSISTANT_PRESETS_KEY).first()
        value = json.dumps({"version": 1, "items": store.get("items") or []}, ensure_ascii=False)
        if row:
            row.value = value
            row.updated_at = datetime.now()
        else:
            db.add(AppSetting(key=ASSISTANT_PRESETS_KEY, value=value, updated_at=datetime.now()))
        db.commit()
    finally:
        db.close()


def snapshot_values(settings: dict, scope: str) -> dict:
    """按通道截取当前参数；不带任何密钥字段。"""
    if scope not in SCOPE_FIELDS:
        raise PresetError(f"未知的参数范围：{scope}")
    return {key: settings.get(key) for key in SCOPE_FIELDS[scope] if key in settings}


def merge_values(current: dict, values: dict) -> dict:
    """把版本值合并回当前设置。

    只接受已知字段，且永远不接收 api_key；这样即便库里存了脏数据，
    也不会把某条通道的密钥写坏。
    """
    allowed = set(LOCAL_FIELDS) | set(EXTERNAL_FIELDS) | set(SHARED_FIELDS)
    clean = {k: v for k, v in (values or {}).items() if k in allowed}
    return {**current, **clean}


def create_preset(current: dict, name: str, scope: str, note: str = "") -> dict:
    clean_name = str(name or "").strip()[:MAX_NAME_LEN]
    if not clean_name:
        raise PresetError("版本名不能为空")
    if scope not in SCOPE_FIELDS:
        raise PresetError(f"未知的参数范围：{scope}")
    store = load_store()
    items: list[dict] = store["items"]
    if any(item.get("name") == clean_name for item in items):
        raise PresetError(f"已有同名版本「{clean_name}」，换个名字或先删掉旧的", 409)
    if len(items) >= MAX_PRESETS:
        raise PresetError(f"最多保存 {MAX_PRESETS} 个版本，先删掉不用的", 409)
    item = {
        "id": uuid.uuid4().hex[:8],
        "name": clean_name,
        "scope": scope,
        "note": str(note or "").strip()[:MAX_NOTE_LEN],
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "values": snapshot_values(current, scope),
    }
    items.insert(0, item)
    save_store(store)
    return item


def find_preset(preset_id: str) -> dict:
    for item in load_store()["items"]:
        if item.get("id") == preset_id:
            return item
    raise PresetError("版本不存在或已被删除", 404)


def delete_preset(preset_id: str) -> None:
    store = load_store()
    before = len(store["items"])
    store["items"] = [item for item in store["items"] if item.get("id") != preset_id]
    if len(store["items"]) == before:
        raise PresetError("版本不存在或已被删除", 404)
    save_store(store)


def list_presets() -> list[dict]:
    return load_store()["items"]