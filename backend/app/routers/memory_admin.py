"""记忆管理 API：让用户能看见、能改、能锁、能导入导出。

为什么需要这层
-------------
原来 `MemoryItem` 只有写入（`add_memory`）和召回（`recall_memories`），
用户完全看不到系统记住了什么，更没法改。这是自动记忆系统最危险的地方 ——
一旦记错，用户没有任何手段纠正，只能反复在对话里解释。

这层给五件事：
1. 看得见（列表、来源、置信度、新鲜度）
2. 改得动（正文 / 类型 / 重要度 / 状态 / 过期时间）
3. 管得住（确认、否定、置顶、软删除）
4. 对得齐（同类型条目冲突提醒）
5. 带得走（单个 JSON 文件导入导出）

自动提取先落 pending，只有 confirmed 才进 prompt。这样「系统猜的」
和「用户确认过的」不会在提示词里混成同一层。
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from app.database import SessionLocal
from app.models import MemoryItem, User, UserData
from app.auth import get_current_user
from app.services.api_cache import cached_api, invalidate_api_cache
from app.services.memory_conflicts import (
    conflict_pairs,
    conflict_reason,
    content_similarity,
    is_active_for_conflict,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/memory", tags=["memory"])

PROFILE_KEY = "p2m-profile-v1"
PERSONA_KEY = "p2m-persona-v1"

VALID_KINDS = {"fact", "preference", "goal", "constraint", "ability"}
VALID_STATUSES = {"pending", "confirmed", "rejected"}
EXPORT_SCHEMA = "p2-learning-memory"
EXPORT_VERSION = 1


# ---------------- schemas ----------------

class MemoryOut(BaseModel):
    id: str
    kind: str
    content: str
    source: str
    importance: int
    pinned: bool
    confidence: float
    hit_count: int
    status: str = "confirmed"
    expires_at: datetime | None = None
    source_session_id: str | None = None
    source_message_id: str | None = None
    reviewed_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    superseded: bool = False
    conflict_ids: list[str] = Field(default_factory=list)
    conflict_count: int = 0


class MemoryCreate(BaseModel):
    content: str = Field(min_length=1, max_length=500)
    kind: str = "fact"
    importance: int = Field(default=3, ge=1, le=5)


class MemoryUpdate(BaseModel):
    content: str | None = Field(default=None, min_length=1, max_length=500)
    kind: str | None = None
    importance: int | None = Field(default=None, ge=1, le=5)
    pinned: bool | None = None
    status: str | None = None
    # 0 = 永久有效；>0 = 从现在起再保留 N 天；None = 不修改
    ttl_days: int | None = Field(default=None, ge=0, le=3650)


class MemoryConflictOut(BaseModel):
    id: str
    content: str
    kind: str
    status: str
    source: str
    confidence: float
    similarity: float
    reason: str


class ProfilePayload(BaseModel):
    """档案：结构化，用于逻辑判断（比如按职业调整建议强度）。"""
    nickname: str = ""
    occupation: str = ""
    goal: str = ""
    learning_habits: str = Field(default="", max_length=500)
    timezone: str = "Asia/Shanghai"
    weekly_hours: int = Field(default=0, ge=0, le=70)
    language: str = "中文"


class PersonaPayload(BaseModel):
    """助手设定：控制怎么说话。freeform 会原样拼进 prompt。"""
    tone: str = "简洁"          # 简洁 / 详细 / 严厉 / 温和
    proactivity: str = "答问"    # 答问 / 反问 / 主动推进
    cite_sources: bool = True
    freeform: str = ""


class MemoryImportItem(BaseModel):
    id: str | None = None
    kind: str = "fact"
    content: str = Field(min_length=1, max_length=500)
    importance: int = Field(default=3, ge=1, le=5)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    source: str = "manual"
    status: str = "confirmed"
    pinned: bool = False
    expires_at: datetime | None = None


class MemoryImportPayload(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    # JSON 里用 "schema"，但 schema 是 Python/Dataclass 的敏感词，内部用别名。
    schema_name: str | None = Field(default=None, alias="schema")
    version: int = EXPORT_VERSION
    profile: ProfilePayload | None = None
    persona: PersonaPayload | None = None
    items: list[MemoryImportItem] = Field(default_factory=list, max_length=500)
    mode: str = "merge"       # merge / replace
    dry_run: bool = True


# ---------------- helpers ----------------

def _to_out(
    row: MemoryItem,
    *,
    conflicts: dict[str, list[tuple[MemoryItem, float]]] | None = None,
) -> MemoryOut:
    conflict_ids = [other.id for other, _ in (conflicts or {}).get(row.id, [])]
    return MemoryOut(
        id=row.id,
        kind=row.kind,
        content=row.content,
        source=row.source,
        importance=row.importance,
        pinned=bool(row.pinned),
        confidence=float(row.confidence or 0.8),
        hit_count=row.hit_count or 0,
        status=row.status or "confirmed",
        expires_at=row.expires_at,
        source_session_id=row.source_session_id,
        source_message_id=row.source_message_id,
        reviewed_at=row.reviewed_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
        superseded=bool(row.superseded_by),
        conflict_ids=conflict_ids,
        conflict_count=len(conflict_ids),
    )


def _active_conflicts(db, user_id: int, rows: list[MemoryItem] | None = None) -> dict:
    if rows is None:
        rows = (
            db.query(MemoryItem)
            .filter(
                MemoryItem.user_id == user_id,
                MemoryItem.superseded_by.is_(None),
            )
            .limit(500)
            .all()
        )
    return conflict_pairs(rows)


def _read_kv(db, user_id: int, key: str) -> dict:
    row = (
        db.query(UserData)
        .filter(UserData.user_id == user_id, UserData.store_key == key)
        .first()
    )
    if not row or not row.value:
        return {}
    try:
        data = json.loads(row.value)
        return data if isinstance(data, dict) else {}
    except (TypeError, ValueError):
        logger.warning("user_data 解析失败 key=%s user=%s", key, user_id)
        return {}


def _write_kv(db, user_id: int, key: str, payload: dict, *, commit: bool = True) -> None:
    row = (
        db.query(UserData)
        .filter(UserData.user_id == user_id, UserData.store_key == key)
        .first()
    )
    body = json.dumps(payload, ensure_ascii=False)
    if row:
        row.value = body
    else:
        db.add(UserData(user_id=user_id, store_key=key, value=body))
    if commit:
        db.commit()


def _validate_kind(kind: str) -> str:
    if kind not in VALID_KINDS:
        raise HTTPException(status_code=400, detail=f"kind 必须是 {sorted(VALID_KINDS)} 之一")
    return kind


def _validate_status(status: str) -> str:
    if status not in VALID_STATUSES:
        raise HTTPException(status_code=400, detail=f"status 必须是 {sorted(VALID_STATUSES)} 之一")
    return status


def _export_payload(db, user: User) -> dict:
    profile = ProfilePayload(**_read_kv(db, user.id, PROFILE_KEY)).model_dump()
    persona = PersonaPayload(**_read_kv(db, user.id, PERSONA_KEY)).model_dump()
    rows = (
        db.query(MemoryItem)
        .filter(
            MemoryItem.user_id == user.id,
            MemoryItem.superseded_by.is_(None),
        )
        .order_by(MemoryItem.pinned.desc(), MemoryItem.importance.desc(), MemoryItem.updated_at.desc())
        .all()
    )
    return {
        "schema": EXPORT_SCHEMA,
        "version": EXPORT_VERSION,
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "user": {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
        },
        "note": (
            "这个文件只包含可编辑的学习记忆。学习目标、学习路径、观看时长、"
            "连续天数等来自业务表，是派生数据；修改它们请在页面里操作，"
            "不要指望通过重新导入这个文件改掉。"
        ),
        "profile": profile,
        "persona": persona,
        "items": [
            {
                "id": row.id,
                "kind": row.kind,
                "content": row.content,
                "importance": row.importance,
                "confidence": row.confidence,
                "source": row.source,
                "status": row.status or "confirmed",
                "pinned": bool(row.pinned),
                "expires_at": row.expires_at.isoformat() if row.expires_at else None,
                "source_session_id": row.source_session_id,
                "source_message_id": row.source_message_id,
                "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            }
            for row in rows
        ],
    }


def _match_existing(
    existing: list[MemoryItem],
    item: MemoryImportItem,
) -> MemoryItem | None:
    if item.id:
        for row in existing:
            if row.id == item.id:
                return row
    content = item.content.strip()
    for row in existing:
        if not row.superseded_by and row.kind == item.kind and (row.content or "").strip() == content:
            return row
    return None


def _apply_import_item(
    row: MemoryItem | None,
    item: MemoryImportItem,
    user_id: int,
) -> MemoryItem:
    kind = _validate_kind(item.kind)
    status = _validate_status(item.status)
    content = item.content.strip()[:500]
    now = datetime.now()

    if row is None:
        row = MemoryItem(
            # 导入文件可能来自另一个账号，保留原 id 会撞主键；
            # 同一账号的旧条目已经在上面的 _match_existing 里按 id 命中。
            id=uuid.uuid4().hex,
            user_id=user_id,
            content=content,
            kind=kind,
            source=item.source or "manual",
            status=status,
            importance=item.importance,
            confidence=item.confidence,
            pinned=bool(item.pinned),
            expires_at=item.expires_at,
            reviewed_at=now if status != "pending" else None,
        )
    else:
        row.content = content
        row.kind = kind
        row.status = status
        row.importance = item.importance
        row.confidence = item.confidence
        row.source = item.source or row.source
        row.pinned = bool(item.pinned)
        row.expires_at = item.expires_at
        row.reviewed_at = now if status != "pending" else row.reviewed_at
        # 导入一个曾经被软删除的 id，视为恢复；但用户显式否定仍然保持否定。
        if status != "rejected":
            row.superseded_by = None
    return row


def _conflict_preview(
    existing: list[MemoryItem],
    incoming: list[MemoryImportItem],
) -> dict[int, list[str]]:
    """导入预览用：拿现有条目和本次导入条目互相比，返回下标 → 冲突 id。"""
    result: dict[int, list[str]] = {i: [] for i in range(len(incoming))}
    active = [row for row in existing if is_active_for_conflict(row)]
    for index, item in enumerate(incoming):
        if item.status == "rejected":
            continue
        for row in active:
            if row.kind != item.kind:
                continue
            if (row.content or "").strip() == item.content.strip():
                continue
            if content_similarity(row.content, item.content) >= 0.62:
                result[index].append(row.id)
        for other_index in range(index):
            other = incoming[other_index]
            if other.status == "rejected" or other.kind != item.kind:
                continue
            if other.content.strip() == item.content.strip():
                continue
            if content_similarity(other.content, item.content) >= 0.62:
                result[index].append(other.id or f"import:{other_index}")
    return result


# ---------------- items ----------------

@router.get("/items", response_model=list[MemoryOut])
@cached_api("memory", ttl=30)
def list_items(
    kind: str | None = Query(None),
    status: str | None = Query(None),
    include_superseded: bool = Query(False, description="是否包含已被替代/删除的条目"),
    user: User = Depends(get_current_user),
):
    db = SessionLocal()
    try:
        q = db.query(MemoryItem).filter(MemoryItem.user_id == user.id)
        if kind:
            q = q.filter(MemoryItem.kind == kind)
        if status:
            if status not in VALID_STATUSES:
                raise HTTPException(status_code=400, detail="status 非法")
            q = q.filter(MemoryItem.status == status)
        if not include_superseded:
            q = q.filter(MemoryItem.superseded_by.is_(None))
        rows = q.order_by(
            MemoryItem.pinned.desc(),
            MemoryItem.importance.desc(),
            MemoryItem.updated_at.desc(),
        ).limit(200).all()
        conflicts = _active_conflicts(db, user.id, rows)
        return [_to_out(r, conflicts=conflicts) for r in rows]
    finally:
        db.close()


@router.get("/items/{item_id}/conflicts", response_model=list[MemoryConflictOut])
def item_conflicts(item_id: str, user: User = Depends(get_current_user)):
    db = SessionLocal()
    try:
        item = (
            db.query(MemoryItem)
            .filter(MemoryItem.id == item_id, MemoryItem.user_id == user.id)
            .first()
        )
        if not item:
            raise HTTPException(status_code=404, detail="记忆条目不存在")
        rows = (
            db.query(MemoryItem)
            .filter(MemoryItem.user_id == user.id, MemoryItem.superseded_by.is_(None))
            .limit(500)
            .all()
        )
        pairs = conflict_pairs(rows)
        return [
            MemoryConflictOut(
                id=other.id,
                content=other.content,
                kind=other.kind,
                status=other.status or "confirmed",
                source=other.source,
                confidence=float(other.confidence or 0.8),
                similarity=round(score, 3),
                reason=conflict_reason(score),
            )
            for other, score in pairs.get(item.id, [])
        ]
    finally:
        db.close()


@router.post("/items", response_model=MemoryOut)
@invalidate_api_cache("memory", "learning")
def create_item(payload: MemoryCreate, user: User = Depends(get_current_user)):
    kind = _validate_kind(payload.kind)
    db = SessionLocal()
    try:
        row = MemoryItem(
            id=uuid.uuid4().hex,
            user_id=user.id,
            kind=kind,
            content=payload.content.strip(),
            source="manual",       # 用户手填，不是自动提取
            importance=payload.importance,
            pinned=False,
            confidence=1.0,        # 用户自己写的，置信度最高
            status="confirmed",
            reviewed_at=datetime.now(),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        conflicts = _active_conflicts(db, user.id)
        return _to_out(row, conflicts=conflicts)
    finally:
        db.close()


@router.patch("/items/{item_id}", response_model=MemoryOut)
@invalidate_api_cache("memory", "learning")
def update_item(item_id: str, payload: MemoryUpdate, user: User = Depends(get_current_user)):
    db = SessionLocal()
    try:
        row = (
            db.query(MemoryItem)
            .filter(MemoryItem.id == item_id, MemoryItem.user_id == user.id)
            .first()
        )
        if not row:
            raise HTTPException(status_code=404, detail="记忆条目不存在")

        if payload.content is not None:
            row.content = payload.content.strip()
            # 用户手改过的，来源改成 manual 并拉满置信度 ——
            # 这样后续自动提取会把它当「用户说的话」对待，不会轻易覆盖。
            row.source = "manual"
            row.confidence = 1.0
            row.status = "confirmed"
            row.reviewed_at = datetime.now()
            # 用户亲手改写过，就不该再按自动提取的 180 天倒计时。
            row.expires_at = None
        if payload.kind is not None:
            row.kind = _validate_kind(payload.kind)
        if payload.importance is not None:
            row.importance = payload.importance
        if payload.pinned is not None:
            row.pinned = payload.pinned
            if payload.pinned:
                # 锁定即确认：用户都把它钉住了，不能再留在待确认区。
                row.status = "confirmed"
                row.reviewed_at = datetime.now()
        if payload.status is not None:
            row.status = _validate_status(payload.status)
            row.reviewed_at = datetime.now()
            if row.status == "rejected":
                row.pinned = False
        if payload.ttl_days is not None:
            row.expires_at = (
                datetime.now() + timedelta(days=payload.ttl_days)
                if payload.ttl_days > 0
                else None
            )

        db.commit()
        db.refresh(row)
        conflicts = _active_conflicts(db, user.id)
        return _to_out(row, conflicts=conflicts)
    finally:
        db.close()


@router.delete("/items/{item_id}")
@invalidate_api_cache("memory", "learning")
def delete_item(item_id: str, user: User = Depends(get_current_user)):
    """软删除：标 superseded_by='__deleted__'，保留可追溯性。

    不物理删，是因为「用户删掉了什么」本身也是信息 —— 排查召回异常时有用。
    """
    db = SessionLocal()
    try:
        row = (
            db.query(MemoryItem)
            .filter(MemoryItem.id == item_id, MemoryItem.user_id == user.id)
            .first()
        )
        if not row:
            raise HTTPException(status_code=404, detail="记忆条目不存在")
        row.superseded_by = "__deleted__"
        row.pinned = False
        db.commit()
        return {"ok": True, "id": item_id}
    finally:
        db.close()


# ---------------- profile / persona ----------------

@router.get("/profile")
@cached_api("memory", ttl=30)
def get_profile(user: User = Depends(get_current_user)):
    db = SessionLocal()
    try:
        profile = ProfilePayload(**_read_kv(db, user.id, PROFILE_KEY)).model_dump()
        persona = PersonaPayload(**_read_kv(db, user.id, PERSONA_KEY)).model_dump()
        return {"profile": profile, "persona": persona}
    finally:
        db.close()


@router.put("/profile")
@invalidate_api_cache("memory", "learning")
def put_profile(
    profile: ProfilePayload,
    persona: PersonaPayload,
    user: User = Depends(get_current_user),
):
    db = SessionLocal()
    try:
        _write_kv(db, user.id, PROFILE_KEY, profile.model_dump())
        _write_kv(db, user.id, PERSONA_KEY, persona.model_dump())
        return {"ok": True}
    finally:
        db.close()


# ---------------- import / export ----------------

@router.get("/export")
def export_memory(user: User = Depends(get_current_user)):
    """导出单个 JSON 文件。文件名固定，方便人直接用编辑器改。"""
    db = SessionLocal()
    try:
        payload = _export_payload(db, user)
        body = json.dumps(payload, ensure_ascii=False, indent=2)
        return Response(
            content=body,
            media_type="application/json; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="learning-memory.json"',
                "Cache-Control": "no-store",
            },
        )
    finally:
        db.close()


@router.post("/import")
@invalidate_api_cache("memory", "learning")
def import_memory(payload: MemoryImportPayload, user: User = Depends(get_current_user)):
    """导入记忆 JSON。

    dry_run=true 只做校验和预览，不写库；前端必须让用户看过预览再提交。
    默认 merge，不删除任何现有记忆；只有显式 mode=replace 才会把本次
    文件里没有的现有条目软删除。
    """
    if payload.schema_name and payload.schema_name != EXPORT_SCHEMA:
        raise HTTPException(status_code=400, detail=f"不是 {EXPORT_SCHEMA} 文件")
    if payload.version > EXPORT_VERSION:
        raise HTTPException(status_code=400, detail="文件版本高于当前系统支持的版本")
    if payload.mode not in ("merge", "replace"):
        raise HTTPException(status_code=400, detail="mode 只能是 merge 或 replace")
    if len(payload.items) > 500:
        raise HTTPException(status_code=400, detail="一次最多导入 500 条记忆")
    # dry_run 也要先校验，否则预览能过、真导入才发现 kind/status 非法。
    for item in payload.items:
        _validate_kind(item.kind)
        _validate_status(item.status)

    db = SessionLocal()
    try:
        existing = (
            db.query(MemoryItem)
            .filter(MemoryItem.user_id == user.id)
            .order_by(MemoryItem.created_at)
            .limit(1000)
            .all()
        )
        matched: set[str] = set()
        plans = []
        for index, item in enumerate(payload.items):
            row = _match_existing(existing, item)
            if row is not None:
                matched.add(row.id)
                action = "update"
            else:
                action = "create"
            plans.append((item, row, action))

        preview_conflicts = _conflict_preview(existing, payload.items)
        extras = [
            row for row in existing
            if not row.superseded_by and row.id not in matched
        ] if payload.mode == "replace" else []

        summary = {
            "created": sum(1 for _, row, action in plans if action == "create"),
            "updated": sum(1 for _, row, action in plans if action == "update"),
            "deleted": len(extras),
            "conflicts": sum(1 for ids in preview_conflicts.values() if ids),
        }

        preview_items = [
            {
                "index": index,
                "action": action,
                "id": (row.id if row is not None else item.id),
                "content": item.content,
                "kind": item.kind,
                "status": item.status,
                "conflict_ids": preview_conflicts.get(index, []),
            }
            for index, (item, row, action) in enumerate(plans)
        ]

        if payload.dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "summary": summary,
                "items": preview_items,
                "profile_changed": payload.profile is not None,
                "persona_changed": payload.persona is not None,
            }

        now = datetime.now()
        for item, row, _ in plans:
            saved = _apply_import_item(row, item, user.id)
            if row is None:
                db.add(saved)
            if saved.reviewed_at is None and saved.status != "pending":
                saved.reviewed_at = now

        if extras:
            for row in extras:
                row.superseded_by = "__import__"
                row.pinned = False

        if payload.profile is not None:
            _write_kv(db, user.id, PROFILE_KEY, payload.profile.model_dump(), commit=False)
        if payload.persona is not None:
            _write_kv(db, user.id, PERSONA_KEY, payload.persona.model_dump(), commit=False)

        db.commit()

        rows = (
            db.query(MemoryItem)
            .filter(MemoryItem.user_id == user.id, MemoryItem.superseded_by.is_(None))
            .limit(500)
            .all()
        )
        conflicts = _active_conflicts(db, user.id, rows)
        return {
            "ok": True,
            "dry_run": False,
            "summary": summary,
            "conflict_count": sum(len(v) for v in conflicts.values()) // 2,
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("记忆导入失败")
        raise HTTPException(status_code=400, detail=f"导入失败：{exc}") from exc
    finally:
        db.close()
