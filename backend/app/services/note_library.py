"""笔记库写入的统一入口。

聊天助手、MCP 和普通笔记接口都走这里，避免三处各自拼 `Note`。
只创建 private 笔记；shared 笔记仍然只由视频转写流程产生。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Note
from app.services.api_cache import bump_api_cache

MAX_NOTE_TITLE = 240
MAX_NOTE_CONTENT = 60_000
NOTE_SURFACES = ("sticky", "md")


def normalize_note_surface(value: str | None) -> str:
    return value if value in NOTE_SURFACES else "md"


def save_private_note(
    *,
    user_id: int,
    title: str,
    content: str,
    source: str = "assistant",
    surface: str = "md",
    video_id: int | None = None,
    db: Session | None = None,
) -> Note:
    title = (title or "").strip()[:MAX_NOTE_TITLE] or "未命名笔记"
    body = (content or "").strip()
    if len(body) > MAX_NOTE_CONTENT:
        raise ValueError(f"笔记正文太长（超过 {MAX_NOTE_CONTENT} 字符）")

    owns_session = db is None
    if db is None:
        db = SessionLocal()
    try:
        now = datetime.now()
        note = Note(
            title=title,
            content=body,
            video_id=video_id,
            user_id=user_id,
            scope="private",
            source=source,
            surface=normalize_note_surface(surface),
            created_at=now,
            updated_at=now,
        )
        db.add(note)
        db.flush()
        if owns_session:
            db.commit()
            db.refresh(note)
            db.expunge(note)
            # 独立会话已提交：让 notes 读缓存失效。外部传入 db 时由调用方
            # 在 commit 之后统一 bump，避免事务未提交就提前失效。
            bump_api_cache("notes", user_id=user_id)
        return note
    finally:
        if owns_session:
            db.close()
