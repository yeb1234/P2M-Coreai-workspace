"""用户把生成面试题加入题库：个人新题区服务。

- 静态题库仍是只读 JSON 快照，这里只持久化用户主动加入的新题；
- 按 user_id 隔离，题库读取层按「自定义新题在前 + 静态题库在后」合并；
- 题干归一化后做 content_hash 去重，同一用户重复加入同一道题返回已有题号。
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.event_log import record_event
from app.models import InterviewQuestion

ALLOWED_TYPES = {
    "concept",
    "code",
    "handwrite",
    "debug",
    "scenario",
    "compare",
    "troubleshoot",
    "system",
    "project",
    "behavioral",
}
_TYPE_ALIASES = {
    "概念": "concept",
    "基础": "concept",
    "场景": "scenario",
    "场景题": "scenario",
    "系统设计": "system",
    "项目": "project",
    "项目追问": "project",
    "项目深挖": "project",
    "手写": "handwrite",
    "手写题": "handwrite",
    "手撕": "handwrite",
    "行为面": "behavioral",
    "排障": "troubleshoot",
    "排障题": "troubleshoot",
    "对比": "compare",
    "改错": "debug",
}
_DIFFICULTIES = {"基础", "中档", "高频", "高级", "压轴"}


class CustomQuestionValidationError(ValueError):
    """加入题库的参数不合法（路由层转 400）。"""


def _clean(value: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _str_list(value: Any, limit: int, item_limit: int = 200) -> list[str]:
    if isinstance(value, str):
        raw = [part.strip() for part in re.split(r"[；;\n]", value) if part.strip()]
    elif isinstance(value, list):
        raw = [str(item).strip() for item in value if str(item or "").strip()]
    else:
        raw = []
    out: list[str] = []
    for item in raw:
        text = item[:item_limit]
        if text and text not in out:
            out.append(text)
        if len(out) >= limit:
            break
    return out


def normalize_question_type(value: Any) -> str:
    raw = _clean(value, 30).lower()
    if raw in ALLOWED_TYPES:
        return raw
    if raw in _TYPE_ALIASES:
        return _TYPE_ALIASES[raw]
    if any(word in raw for word in ("手写", "手撕", "coding", "code", "算法")):
        return "handwrite"
    if "项目" in raw or "project" in raw:
        return "project"
    if "场景" in raw or "scenario" in raw:
        return "scenario"
    if "系统" in raw or "system" in raw:
        return "system"
    if "排障" in raw or "troubleshoot" in raw:
        return "troubleshoot"
    return "concept"


def track_for_type(qtype: str) -> str:
    if qtype in {"code", "handwrite"}:
        return "handwrite"
    if qtype == "project":
        return "project"
    return "general"


def normalize_difficulty(value: Any) -> str:
    text = _clean(value, 12)
    if text in _DIFFICULTIES:
        return text
    if "压轴" in text or "专家" in text:
        return "压轴"
    if "高级" in text or "难" in text or "资深" in text:
        return "高级"
    if "基础" in text or "简单" in text:
        return "基础"
    if "高频" in text:
        return "高频"
    return "中档"


def content_hash_for(question: str) -> str:
    normalized = re.sub(r"\s+", "", str(question or "")).strip().lower()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:64]


def question_to_item(row: InterviewQuestion) -> dict[str, Any]:
    """把 DB 行转换成和静态题库完全一致的详情结构，前端零改动复用。"""
    extra = row.extra if isinstance(row.extra, dict) else {}
    return {
        "id": row.id,
        "group": row.group_key or "custom",
        "groupLabel": row.group_label or "新题收藏",
        "resumeGroup": row.resume_group or "custom",
        "resumeGroupLabel": row.resume_group_label or "AI 新增",
        "projectId": None,
        "track": row.track or "general",
        "type": row.type or "concept",
        "difficulty": row.difficulty or "中档",
        "source": row.source or "AI生成",
        "bookId": None,
        "bookPage": None,
        "chapter": row.chapter or "新题收藏",
        "title": row.title or row.question[:80],
        "question": row.question,
        "answer": row.answer or "",
        "oralAnswer": "",
        "contextNote": str(extra.get("why") or ""),
        "followUps": list(row.follow_ups or []),
        "rubric": list(row.rubric or []),
        "tags": list(row.tags or []),
        "bookTitle": None,
        "zone": row.zone or "new",
        "createdAt": row.created_at.isoformat() if row.created_at else None,
        "updatedAt": row.updated_at.isoformat() if row.updated_at else None,
        "extra": extra,
    }


def list_user_questions(db: Session, user_id: int) -> list[dict[str, Any]]:
    rows = (
        db.query(InterviewQuestion)
        .filter(
            InterviewQuestion.user_id == int(user_id),
            InterviewQuestion.status == "published",
        )
        .order_by(InterviewQuestion.created_at.desc(), InterviewQuestion.id.desc())
        .all()
    )
    return [question_to_item(row) for row in rows]


def get_user_question(db: Session, user_id: int, question_id: str) -> dict[str, Any] | None:
    row = (
        db.query(InterviewQuestion)
        .filter(
            InterviewQuestion.user_id == int(user_id),
            InterviewQuestion.id == str(question_id),
            InterviewQuestion.status == "published",
        )
        .first()
    )
    return question_to_item(row) if row is not None else None


def create_user_question(
    db: Session,
    *,
    user_id: int,
    question: str,
    title: str = "",
    qtype: str = "",
    difficulty: str = "",
    reference_answer: str = "",
    answer_outline: list[str] | None = None,
    assess: list[str] | None = None,
    follow_ups: list[str] | None = None,
    tags: list[str] | None = None,
    why: str = "",
    company: str = "",
    role: str = "",
    plan_title: str = "",
    source_job_id: str = "",
) -> tuple[dict[str, Any], bool]:
    stem = str(question or "").strip()
    if len(stem) < 5:
        raise CustomQuestionValidationError("题目内容太短，无法加入题库")
    if len(stem) > 4000:
        stem = stem[:4000]
    answer = str(reference_answer or "").strip()
    outline = _str_list(answer_outline, 8)
    if not answer and outline:
        answer = "；".join(outline)
    if not answer:
        raise CustomQuestionValidationError("这道题缺少参考答案，无法加入题库")
    if len(answer) > 8000:
        answer = answer[:8000]

    digest = content_hash_for(stem)
    existing = (
        db.query(InterviewQuestion)
        .filter(
            InterviewQuestion.user_id == int(user_id),
            InterviewQuestion.content_hash == digest,
        )
        .first()
    )
    if existing is not None:
        # 同一道题再次加入：不重复插入；若旧记录没有答案则补全一次。
        if not existing.answer and answer:
            existing.answer = answer
            existing.updated_at = datetime.now()
            db.commit()
        return question_to_item(existing), False

    normalized_type = normalize_question_type(qtype)
    normalized_difficulty = normalize_difficulty(difficulty)
    track = track_for_type(normalized_type)
    clean_assess = _str_list(assess, 6)
    clean_follow_ups = _str_list(follow_ups, 6)
    clean_tags = _str_list(tags, 8, 40)
    for hint in (company, role):
        text = _clean(hint, 40)
        if text and text not in clean_tags:
            clean_tags.append(text)
    clean_tags = clean_tags[:8]
    rubric = clean_assess or outline[:5]
    if not rubric and answer:
        rubric = [answer[:80]]
    clean_title = _clean(title, 200) or stem[:80]
    clean_company = _clean(company, 120)
    clean_role = _clean(role, 120)
    resume_label = " · ".join([part for part in (clean_company, clean_role) if part])[:120] or "AI 新增"
    chapter = "新题收藏" if not (clean_company or clean_role) else "新题收藏 · " + " / ".join(
        part for part in (clean_company, clean_role) if part
    )
    now = datetime.now()
    row = InterviewQuestion(
        id=f"NEW-{uuid.uuid4().hex[:12].upper()}",
        user_id=int(user_id),
        zone="new",
        status="published",
        track=track,
        type=normalized_type,
        difficulty=normalized_difficulty,
        source="AI生成",
        title=clean_title,
        question=stem,
        answer=answer,
        group_key="custom",
        group_label="新题收藏",
        resume_group="custom",
        resume_group_label=resume_label,
        chapter=chapter[:120],
        tags=clean_tags,
        rubric=rubric[:5],
        follow_ups=clean_follow_ups,
        extra={
            "why": _clean(why, 500),
            "assess": clean_assess,
            "answerOutline": outline,
            "company": clean_company,
            "role": clean_role,
            "planTitle": _clean(plan_title, 200),
            "sourceJobId": _clean(source_job_id, 64),
            "origin": "interview_plan",
        },
        content_hash=digest,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = (
            db.query(InterviewQuestion)
            .filter(
                InterviewQuestion.user_id == int(user_id),
                InterviewQuestion.content_hash == digest,
            )
            .first()
        )
        if existing is not None:
            return question_to_item(existing), False
        raise
    db.refresh(row)
    record_event(
        category="interview_question",
        event="question.added",
        message=f"加入题库：{row.title}",
        user_id=int(user_id),
        entity_type="interview_question",
        entity_id=row.id,
        detail={
            "questionId": row.id,
            "track": row.track,
            "type": row.type,
            "company": clean_company,
            "role": clean_role,
            "sourceJobId": _clean(source_job_id, 64),
        },
        db=db,
    )
    return question_to_item(row), True