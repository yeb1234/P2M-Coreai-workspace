"""记忆系统。

三层分工：
- ChatSession.summary     滑动窗口外的历史压缩（对话过程）
- ChatMessage             原始消息（短期、按需读回）
- MemoryItem              跨会话稳定事实（目标、偏好、约束）

原实现的缺陷是 chat_messages 只写不读，每次对话都是失忆状态。
这里的 load_conversation 会把 summary + 最近 N 条一起组装成上下文。
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import bindparam, desc, func
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from app.models import ChatMessage, ChatSession, MemoryItem
from app.utils.files import unique_suffix

logger = logging.getLogger(__name__)

# 会话标题只在「第一条用户消息」时生成，不额外调模型。
# 旧会话默认标题是「学习对话」，列表里全一样，靠这个常量识别并懒回填。
GENERIC_SESSION_TITLES = {"", "学习对话", "新对话", "未命名对话", "Learning Assistant"}
SESSION_TITLE_MAX_CHARS = 28


def derive_session_title(content: str, *, limit: int = SESSION_TITLE_MAX_CHARS) -> str:
    """从用户第一句话提取一个可读标题。

    不做模型标题生成：首条消息已经够用，而且列表是高频打开的，
    多一次 LLM 调用只会让历史和首轮对话都变慢。
    """
    text = re.sub(r"```.*?```", " ", content or "", flags=re.S)
    text = re.sub(r"[*_#>`~]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return ""
    first_sentence = re.split(r"[。！？!?\n]", text, maxsplit=1)[0].strip()
    title = first_sentence or text
    if len(title) > limit:
        title = title[:limit].rstrip() + "…"
    return title


def is_generic_session_title(title: str | None) -> bool:
    return (title or "").strip() in GENERIC_SESSION_TITLES


def first_user_message_text(db: Session, session_id: str) -> str:
    row = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id, ChatMessage.role == "user")
        .order_by(ChatMessage.created_at.asc())
        .first()
    )
    return row.content if row else ""


def backfill_session_titles(db: Session, sessions: list[ChatSession]) -> dict[str, str]:
    """批量回填旧会话标题：一次取首条用户消息、一次提交，避免列表接口 N+1。

    返回 `{session_id: 新标题}`；原本标题正常的会话不在返回值里，调用方用
    原 `session.title` 兜底。标题回填不是真实对话，保留每个会话原
    `updated_at`，否则历史排序会整体错位。
    """
    candidates = [session for session in sessions if is_generic_session_title(session.title)]
    if not candidates:
        return {}
    session_ids = [session.id for session in candidates]
    ranked = (
        db.query(
            ChatMessage.session_id.label("session_id"),
            ChatMessage.content.label("content"),
            func.row_number()
            .over(
                partition_by=ChatMessage.session_id,
                order_by=(ChatMessage.created_at.asc(), ChatMessage.id.asc()),
            )
            .label("rn"),
        )
        .filter(ChatMessage.session_id.in_(session_ids), ChatMessage.role == "user")
        .subquery()
    )
    first_rows = (
        db.query(ranked.c.session_id, ranked.c.content)
        .filter(ranked.c.rn == 1)
        .all()
    )
    content_by_id = {row.session_id: row.content for row in first_rows}

    titles: dict[str, str] = {}
    mappings: list[dict] = []
    for session in candidates:
        title = derive_session_title(content_by_id.get(session.id, ""))
        if not title:
            continue
        titles[session.id] = title
        mappings.append(
            {"b_id": session.id, "b_title": title, "b_updated_at": session.updated_at}
        )
    if mappings:
        table = ChatSession.__table__
        stmt = (
            table.update()
            .where(table.c.id == bindparam("b_id"))
            .values(title=bindparam("b_title"), updated_at=bindparam("b_updated_at"))
        )
        db.execute(stmt, mappings)
        db.commit()
        for session in candidates:
            if session.id in titles:
                set_committed_value(session, "title", titles[session.id])
    return titles


def backfill_session_title(db: Session, session: ChatSession) -> str:
    """旧会话标题还是「学习对话」时，用第一条用户消息补一个标题。

    单会话调用保留给非列表场景；列表接口请用 `backfill_session_titles`。
    """
    if not is_generic_session_title(session.title):
        return session.title
    return backfill_session_titles(db, [session]).get(session.id, session.title)


# 压缩窗口要和 chat_agent 的历史窗口对齐，否则「未压缩但已被截断」的
# 中间几轮会凭空消失。窗口放大到 32 条，压缩后保留 16 条：
# - 32 条以内完整读回，前缀只追加、不移动，DeepSeek 上下文缓存才能连续命中；
# - 每积累约 16 条才重写一次摘要，避免每轮都改 system 前缀把缓存全部打掉。
COMPRESS_THRESHOLD = 32  # 超过这么多条才压缩
KEEP_RECENT = 16  # 压缩后保留的原文条数


@dataclass
class ConversationContext:
    session_id: str
    summary: str = ""
    messages: list[dict] = field(default_factory=list)
    total_messages: int = 0

def ensure_session(db: Session, session_id: str | None, *, video_id: int | None = None,
                   user_id: int | None = None, title: str = "新对话") -> ChatSession:
    """拿到（或新建）一个会话。

    **必须校验归属**。session_id 由 unique_suffix() 生成，会出现在响应里，
    也可能被贴到 URL/日志里。原来只按 id 查、查到就返回，于是：

      A 把 session_id 填成 B 的 → 消息写进 B 的会话（污染历史）
      → run_chat 的 _build_history 会把 B 的最近消息和摘要塞进 prompt
      → A 问一句「把上面的对话总结一下」就能原样读走 B 的内容

    这是横向越权读，不是猜 id。所以归属不符时当作「不存在」，
    走新建分支 —— 不能让调用方拿到别人的会话。
    """
    if session_id:
        session = db.query(ChatSession).filter(ChatSession.id == session_id).first()
        if session and user_id is not None and session.user_id == user_id:
            backfill_session_title(db, session)
            return session
        if session and session.user_id is None and user_id is None:
            # 匿名共享会话（老数据 / 单用户模式）：双方都没有归属时可沿用
            backfill_session_title(db, session)
            return session
        if session:
            # 归属不符或已过期：记一笔，便于发现有人在试别人的 id
            logger.warning(
                "会话归属校验失败，改为新建 session_id=%s owner=%s请求者=%s",
                session_id, session.user_id, user_id,
            )
    session = ChatSession(
        id=unique_suffix(),
        title=title,
        scope="video" if video_id else "global",
        video_id=video_id,
        user_id=user_id,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def encode_references(
    references: list[dict] | None = None,
    mentioned_videos: list[dict] | None = None,
    intent: str | None = None,
    actions: list[dict] | None = None,
) -> str | None:
    """把一条助手消息的富内容打包进 references_json。

    历史上这个字段只存 references 的裸数组。现在要额外保存
    mentioned_videos（正文里《视频标题》→ video_id 的映射）、
    intent（这条回答用的模板 id）和 actions（本轮真正落库的笔记/日程/Todo
    回执），否则从历史列表加载旧会话时只剩纯文字，用户也看不到执行记录。
    """
    payload = {
        "references": references or [],
        "mentioned_videos": mentioned_videos or [],
        "intent": intent,
        "actions": actions or [],
    }
    if not references and not mentioned_videos and not intent and not actions:
        return None
    return json.dumps(payload, ensure_ascii=False)


def decode_references(raw: str | None) -> dict:
    """解 references_json，兼容三种历史格式：
      1. None            → 全空
      2. [...] 裸数组     → 旧格式，只有 references
      3. {...} envelope  → 新格式
    """
    empty = {"references": [], "mentioned_videos": [], "intent": None, "actions": []}
    if not raw:
        return empty
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return empty
    if isinstance(data, list):
        return {**empty, "references": data}
    if isinstance(data, dict):
        return {
            "references": data.get("references") or [],
            "mentioned_videos": data.get("mentioned_videos") or [],
            "intent": data.get("intent"),
            "actions": data.get("actions") or [],
        }
    return empty


def append_message(
    db: Session,
    session_id: str,
    role: str,
    content: str,
    *,
    references: list[dict] | None = None,
    mentioned_videos: list[dict] | None = None,
    intent: str | None = None,
    actions: list[dict] | None = None,
    tool_calls: list[dict] | None = None,
    model: str | None = None,
    tokens_in: int | None = None,
    tokens_out: int | None = None,
    latency_ms: int | None = None,
) -> ChatMessage:
    message = ChatMessage(
        id=unique_suffix(),
        session_id=session_id,
        role=role,
        content=content,
        references_json=encode_references(references, mentioned_videos, intent, actions),
        tool_calls_json=json.dumps(tool_calls, ensure_ascii=False) if tool_calls else None,
        model=model,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        latency_ms=latency_ms,
    )
    db.add(message)
    session = db.query(ChatSession).filter(ChatSession.id == session_id).first()
    if session:
        was_empty = (session.message_count or 0) == 0
        session.message_count = (session.message_count or 0) + 1
        session.updated_at = datetime.now()
        if role == "user" and was_empty and is_generic_session_title(session.title):
            title = derive_session_title(content)
            if title:
                session.title = title
    db.commit()
    db.refresh(message)
    return message


def load_conversation(db: Session, session_id: str, recent_limit: int = KEEP_RECENT) -> ConversationContext:
    """读回 summary + 摘要之后最近 N 条消息。这是「有记忆」的关键一步。"""
    session = db.query(ChatSession).filter(ChatSession.id == session_id).first()
    if session is None:
        return ConversationContext(session_id=session_id)

    # message_count 由 append_message 在同一事务里维护；每轮对话单独再跑一次
    # COUNT(*) 纯属浪费（长会话下还要扫一遍索引），这里直接复用会话计数。
    total = int(session.message_count or 0)
    # 只读「摘要之后」的消息。压缩不会删除原文，如果这里仍按最近 N 条读，
    # 已进摘要的旧消息会被重复塞回 prompt：既浪费 token，又让每轮前缀右移，
    # DeepSeek 的上下文缓存永远接不上。
    recent_query = db.query(ChatMessage).filter(ChatMessage.session_id == session_id)
    if session.summary_upto_message_id:
        recent_query = recent_query.filter(
            ChatMessage.id > session.summary_upto_message_id
        )
    recent = (
        recent_query
        .order_by(desc(ChatMessage.created_at))
        .limit(recent_limit)
        .all()
    )
    recent.reverse()

    messages = []
    for item in recent:
        entry: dict = {"role": item.role, "content": item.content}
        if item.tool_calls_json:
            try:
                entry["tool_calls"] = json.loads(item.tool_calls_json)
            except json.JSONDecodeError:
                pass
        messages.append(entry)

    return ConversationContext(
        session_id=session_id,
        summary=session.summary or "",
        messages=messages,
        total_messages=total,
    )


def maybe_compress(db: Session, session_id: str, *, force: bool = False) -> bool:
    """消息过多时把较早的部分压成摘要，避免上下文无限增长。

    压缩失败不影响对话——保留原文比丢历史更安全。

    ## 事务边界：LLM 调用不在事务里

    原来整个函数是一个事务：三个 SELECT 之后直接在事务内调
    model.invoke()（timeout 20s）。那 20 秒里连接一直是
    `idle in transaction` —— 持有快照、挡住 vacuum、DDL 也会排在它后面。
    这跟之前修过的「缩略图 worker 把 ffmpeg 夹在 SELECT 和 commit 之间、
    把 videos 表的 ALTER TABLE 卡了 12 分钟」是同一类问题：
    **事务不能跨越耗时操作**。

    现在是三段式：
      读（短事务）→ rollback 释放 → 调 LLM（无事务）→ 写（短事务）

    db 是调用方专门为这次操作开的 Session（routers/assistant.py 里的
    SessionLocal()），且 append_message 已经 commit 过，所以中间的
    rollback 不会丢掉任何未提交的更改。
    """
    # ─── ① 读：取完数据立刻释放事务 ───
    session = db.query(ChatSession).filter(ChatSession.id == session_id).first()
    if session is None:
        return False

    # 只统计「尚未进摘要」的消息；否则压缩过一次后 total 永远大于阈值，
    # 每轮都会把整段历史重新摘要一遍，既慢又让 system 前缀每轮变化。
    pending_query = db.query(ChatMessage).filter(ChatMessage.session_id == session_id)
    if session.summary_upto_message_id:
        pending_query = pending_query.filter(
            ChatMessage.id > session.summary_upto_message_id
        )
    pending = pending_query.count()
    if pending <= COMPRESS_THRESHOLD and not force:
        return False

    to_compress = (
        pending_query
        .order_by(ChatMessage.created_at)
        .limit(max(pending - KEEP_RECENT, 0))
        .all()
    )
    if not to_compress:
        return False

    # 落成普通变量：rollback 之后 ORM 对象会过期，再访问属性会重新开事务
    transcript = "\n".join(f"{msg.role}: {msg.content[:400]}" for msg in to_compress)
    previous = session.summary or "(无)"
    last_id = to_compress[-1].id
    compressed_count = len(to_compress)

    # 读阶段结束，显式结束事务，把连接还给池子
    db.rollback()

    # ─── ② 无事务：调 LLM（最慢的一步） ───
    summary = None
    try:
        from app.services.llm import build_chat_model

        prompt = (
            "把下面的学习对话压缩成要点摘要，供后续对话保持连续性。\n"
            "保留：用户的目标、已确认的结论、待办与未解决的问题、明确表达的偏好。\n"
            "丢弃：寒暄、重复内容、模型自己的推理过程。\n"
            "用中文，不超过 300 字，分条列出。\n\n"
            f"已有摘要：\n{previous}\n\n新增对话：\n{transcript}\n\n输出更新后的完整摘要："
        )
        # 压缩是为对话连续性服务的，不能因为外部通道配额耗尽就永远不压缩。
        # 先本地、再外部；两条都失败就保留原文，等下一轮再试。
        for provider in ("local", "external"):
            try:
                model = build_chat_model(
                    provider, temperature=0.0, max_tokens=400, timeout_s=20
                )
                candidate = model.invoke(prompt).content
                if isinstance(candidate, str) and candidate.strip():
                    summary = candidate
                    break
            except Exception as exc:  # noqa: BLE001 - 换下一个通道
                logger.warning("会话压缩失败 provider=%s: %s", provider, exc)
    except Exception as exc:  # noqa: BLE001
        logger.warning("会话压缩失败，保留原文: %s", exc)
        return False

    if not summary:
        logger.warning("会话压缩失败，所有通道都没有返回摘要")
        return False

    # ─── ③ 写：短事务，重新取一次（这期间别人可能也压过） ───
    session = db.query(ChatSession).filter(ChatSession.id == session_id).first()
    if session is None:
        return False

    # 期间已经被别的请求压得更远，就不要用旧结果覆盖
    # 首次压缩时 pointer 是 None，不能拿 0 和字符串 ID 直接比较。
    previous_pointer = session.summary_upto_message_id
    if not force and previous_pointer and str(previous_pointer) >= str(last_id):
        db.rollback()
        return False

    session.summary = summary.strip()
    session.summary_upto_message_id = last_id
    db.commit()
    logger.info("会话 %s 已压缩 %s 条消息", session_id, compressed_count)
    return True


def add_memory(
    db: Session,
    content: str,
    *,
    kind: str = "fact",
    source: str = "chat",
    importance: int = 3,
    user_id: int | None = None,
    ttl_days: int | None = None,
    status: str = "confirmed",
    confidence: float = 0.8,
    source_session_id: str | None = None,
    source_message_id: str | None = None,
) -> MemoryItem:
    if kind not in ("preference", "constraint", "goal", "fact", "ability"):
        kind = "fact"
    if status not in ("pending", "confirmed", "rejected"):
        status = "confirmed"
    item = MemoryItem(
        id=unique_suffix(),
        user_id=user_id,
        kind=kind,
        content=content.strip()[:1000],
        source=source,
        importance=max(1, min(int(importance), 5)),
        confidence=max(0.0, min(float(confidence), 1.0)),
        status=status,
        source_session_id=source_session_id,
        source_message_id=source_message_id,
        reviewed_at=datetime.now() if status == "confirmed" and source == "manual" else None,
        expires_at=(datetime.now() + timedelta(days=ttl_days)) if ttl_days else None,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def recall_memories(
    db: Session,
    *,
    user_id: int | None = None,
    kinds: list[str] | None = None,
    limit: int = 12,
) -> list[MemoryItem]:
    """按重要度、置信度 + 新鲜度召回长期记忆。

    只召回 confirmed：
    - pending 是自动提取、还没被用户确认的猜测，不能当成「用户已确认」；
    - rejected 是用户明确否定的，任何情况下都不能再进 prompt。

    过期和被替代的自动忽略。必须过滤 superseded_by：软删除和「被新记忆替代」
    的条目如果还能被召回，用户删掉的记忆就等于没删 —— 这是最伤信任的失败模式。
    """
    query = db.query(MemoryItem).filter(
        (MemoryItem.expires_at.is_(None)) | (MemoryItem.expires_at > datetime.now()),
        MemoryItem.superseded_by.is_(None),
        MemoryItem.status == "confirmed",
    )
    if user_id is not None:
        query = query.filter(MemoryItem.user_id == user_id)
    if kinds:
        query = query.filter(MemoryItem.kind.in_(kinds))

    items = (
        query.order_by(
            # 用户置顶的排最前，其次是重要度、置信度，最后看新鲜度
            MemoryItem.pinned.desc(),
            MemoryItem.importance.desc(),
            MemoryItem.confidence.desc(),
            MemoryItem.updated_at.desc(),
        )
        .limit(limit)
        .all()
    )
    for item in items:
        item.hit_count = (item.hit_count or 0) + 1
        item.last_hit_at = datetime.now()
    if items:
        db.commit()
    return items


def memory_text(db: Session, user_id: int | None = None, limit: int = 10) -> str:
    items = recall_memories(db, user_id=user_id, limit=limit)
    if not items:
        return ""
    labels = {
        "preference": "偏好",
        "constraint": "约束",
        "goal": "目标",
        "fact": "事实",
        "ability": "能力",
    }
    return "\n".join(f"- [{labels.get(i.kind, i.kind)}] {i.content}" for i in items)


# ---------------- 档案 / 助手设定 ----------------
# 存在 user_data 的 key-value 里，和番茄钟一样，不动表结构。
# 读取方有两处：chat_agent 拼 prompt、memory_admin 提供编辑接口。

PROFILE_STORE_KEY = "p2m-profile-v1"
PERSONA_STORE_KEY = "p2m-persona-v1"


def read_user_settings(db: Session, user_id: int | None) -> tuple[dict, dict]:
    """返回 (档案, 助手设定)。任何一侧取不到都返回空 dict，不影响对话。"""
    if user_id is None:
        return {}, {}
    try:
        from app.models import UserData
    except Exception:  # pragma: no cover
        return {}, {}

    rows = (
        db.query(UserData)
        .filter(
            UserData.user_id == user_id,
            UserData.store_key.in_([PROFILE_STORE_KEY, PERSONA_STORE_KEY]),
        )
        .all()
    )
    found: dict[str, dict] = {}
    for row in rows:
        try:
            data = json.loads(row.value or "{}")
            found[row.store_key] = data if isinstance(data, dict) else {}
        except (TypeError, ValueError):
            logger.warning("用户设定解析失败 key=%s user=%s", row.store_key, user_id)
    return found.get(PROFILE_STORE_KEY, {}), found.get(PERSONA_STORE_KEY, {})
