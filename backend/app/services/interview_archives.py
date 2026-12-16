"""面试资料档案：JD、生成题库（模拟面试计划）与候选人简历的独立存档。

和 interview_plan_jobs（生成任务历史）分开：
- 任务历史记录“每次生成的过程与日志”，删除任务不影响已经归档的资料；
- 档案按 user_id 严格隔离，支持手动保存与后台生成成功自动归档；
- 同一来源任务只归档一次；同类型同内容重复保存也会复用已有档案。
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.event_log import record_event
from app.models import InterviewArchive
from app.services.api_cache import bump_api_cache

INTERVIEW_ARCHIVE_KINDS = ("jd", "bank", "resume")
INTERVIEW_ARCHIVE_KIND_LABELS = {
    "jd": "JD 档案",
    "bank": "题库档案",
    "resume": "简历档案",
}
# 单份存档序列化后的上限，防止异常大对象拖垮列表/详情接口
ARCHIVE_MAX_CONTENT_BYTES = 800_000


class InterviewArchiveValidationError(ValueError):
    """提交的档案内容不合法（路由层转 400）。"""


class InterviewArchiveNotFoundError(Exception):
    """档案不存在或不属于当前用户（路由层转 404）。"""


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _clean_text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _plain_excerpt(text: str, limit: int = 160) -> str:
    plain = re.sub(r"[#>*`_\-\[\]()]+", " ", text or "")
    plain = re.sub(r"\s+", " ", plain).strip()
    return plain[:limit]


def _derive_jd_title(jd_text: str, company: str, role: str) -> str:
    match = re.search(r"^#\s+(.+)$", jd_text, flags=re.MULTILINE)
    if match:
        heading = match.group(1).strip()
        if heading:
            return heading[:200]
    base = role.strip() or "未填写岗位"
    if company.strip():
        return f"{company.strip()} · {base} JD"[:200]
    return f"{base} · 岗位 JD"[:200]


def _normalize_content(kind: str, content: dict[str, Any] | None) -> dict[str, Any]:
    data = dict(content) if isinstance(content, dict) else {}
    if kind == "jd":
        jd_text = str(data.get("jd") or "").strip()
        if len(jd_text) < 20:
            raise InterviewArchiveValidationError("JD 内容太短（至少 20 字），无法存档")
        if len(jd_text) > 8000:
            raise InterviewArchiveValidationError("JD 超过 8000 字，请精简后再存档")
        jd_meta = data.get("jdMeta")
        normalized: dict[str, Any] = {
            "jd": jd_text,
            "extra": _clean_text(data.get("extra"), 500),
            "jdMeta": jd_meta if isinstance(jd_meta, dict) else None,
        }
    elif kind == "bank":
        plan = data.get("plan")
        if not isinstance(plan, dict):
            raise InterviewArchiveValidationError("缺少可存档的面试计划/题库内容")
        questions = plan.get("questions")
        if not isinstance(questions, list) or not questions:
            raise InterviewArchiveValidationError("题库内容为空，无法存档")
        # 去掉临时额度快照，避免把当日额度历史写进资料档案
        clean_plan = {key: value for key, value in plan.items() if key != "quota"}
        normalized = {"plan": clean_plan}
    elif kind == "resume":
        resume_text = str(data.get("resume") or "").strip()
        if len(resume_text) < 20:
            raise InterviewArchiveValidationError("简历内容太短（至少 20 字），无法存档")
        if len(resume_text) > 12000:
            raise InterviewArchiveValidationError("简历超过 12000 字，请精简后再存档")
        normalized = {
            "resume": resume_text,
            "fileName": _clean_text(data.get("fileName"), 240),
        }
    else:
        raise InterviewArchiveValidationError(f"未知的档案类型: {kind}")

    try:
        size = len(
            json.dumps(normalized, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        )
    except (TypeError, ValueError) as exc:
        raise InterviewArchiveValidationError("存档内容不是有效的 JSON 数据") from exc
    if size > ARCHIVE_MAX_CONTENT_BYTES:
        raise InterviewArchiveValidationError("存档内容过大（超过 800KB），请精简后再试")
    return normalized


def _content_hash(kind: str, content: dict[str, Any]) -> str:
    raw = json.dumps(
        {"kind": kind, "content": content},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _default_title(
    kind: str,
    *,
    company: str,
    role: str,
    content: dict[str, Any],
    now: datetime,
) -> str:
    if kind == "jd":
        return _derive_jd_title(content["jd"], company, role)
    if kind == "bank":
        plan = content["plan"]
        title = _clean_text(plan.get("title"), 200)
        if title:
            return title
        base = role or _clean_text(plan.get("role"), 120) or "未填写岗位"
        return f"{company or _clean_text(plan.get('company'), 120) or '未指定公司'} · {base} 模拟面试题库"[:200]
    file_name = _clean_text(content.get("fileName"), 240)
    if file_name:
        stem = re.sub(r"\.[A-Za-z0-9]+$", "", file_name)[:160]
        if stem:
            return stem
    base = role or "候选人"
    return f"{base}简历 · {now.strftime('%Y-%m-%d %H:%M')}"[:200]


def _summary(kind: str, content: dict[str, Any]) -> str:
    if kind == "jd":
        return _plain_excerpt(content["jd"], 160)
    if kind == "bank":
        plan = content["plan"]
        count = len(plan.get("questions") or [])
        duration = plan.get("durationMinutes")
        parts = [f"{count} 道题"]
        if duration:
            parts.append(f"{duration} 分钟")
        excerpt = _plain_excerpt(
            str(plan.get("jobSummary") or plan.get("strategy") or ""), 120
        )
        if excerpt:
            parts.append(excerpt)
        return " · ".join(parts)[:240]
    resume_text = content["resume"]
    lines = [line.strip() for line in resume_text.splitlines() if line.strip()]
    excerpt = _plain_excerpt(lines[0] if lines else resume_text, 120)
    return f"{len(resume_text)} 字符 · {excerpt}"[:240]


def archive_item(row: InterviewArchive, *, include_content: bool = False) -> dict[str, Any]:
    """列表项只返回元数据与摘要；详情接口再带完整 content。"""
    content = row.content if isinstance(row.content, dict) else {}
    questions = None
    if row.kind == "bank" and isinstance(content.get("plan"), dict):
        questions = content["plan"].get("questions")
    data: dict[str, Any] = {
        "id": row.id,
        "kind": row.kind,
        "kindLabel": INTERVIEW_ARCHIVE_KIND_LABELS.get(row.kind, row.kind),
        "title": row.title or "",
        "company": row.company or "",
        "role": row.role or "",
        "salary": row.salary or "",
        "summary": row.summary or "",
        "questionCount": len(questions) if isinstance(questions, list) else 0,
        "sourceJobId": row.source_job_id,
        "createdAt": _iso(row.created_at),
        "updatedAt": _iso(row.updated_at),
    }
    if include_content:
        data["content"] = content
    return data


def create_archive(
    db: Session,
    *,
    user_id: int,
    kind: str,
    title: str = "",
    company: str = "",
    role: str = "",
    salary: str = "",
    content: dict[str, Any] | None = None,
    source_job_id: str | None = None,
) -> tuple[InterviewArchive, bool]:
    """新建或复用档案，返回 (archive, deduped)。

    先去重再插入；并发重复保存由唯一索引兜底，冲突后回查返回已有档案。
    """
    if kind not in INTERVIEW_ARCHIVE_KINDS:
        raise InterviewArchiveValidationError(f"未知的档案类型: {kind}")
    normalized = _normalize_content(kind, content)
    digest = _content_hash(kind, normalized)
    safe_user_id = int(user_id)
    safe_source = _clean_text(source_job_id, 64) or None

    def find_existing() -> InterviewArchive | None:
        query = db.query(InterviewArchive).filter(InterviewArchive.user_id == safe_user_id)
        if safe_source:
            found = query.filter(InterviewArchive.source_job_id == safe_source).first()
            if found is not None:
                return found
        return (
            query.filter(
                InterviewArchive.kind == kind,
                InterviewArchive.content_hash == digest,
            )
            .order_by(InterviewArchive.created_at.desc())
            .first()
        )

    existing = find_existing()
    if existing is not None:
        return existing, True

    now = datetime.now()
    safe_company = _clean_text(company, 120)
    safe_role = _clean_text(role, 120)
    row = InterviewArchive(
        user_id=safe_user_id,
        kind=kind,
        title=_clean_text(title, 200)
        or _default_title(kind, company=safe_company, role=safe_role, content=normalized, now=now),
        company=safe_company,
        role=safe_role,
        salary=_clean_text(salary, 60),
        summary=_summary(kind, normalized),
        content=normalized,
        content_hash=digest,
        source_job_id=safe_source,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = find_existing()
        if existing is not None:
            return existing, True
        raise
    db.refresh(row)
    bump_api_cache("interview_archives", user_id=safe_user_id)
    record_event(
        category="interview_archive",
        event="archive.created",
        message=f"新建{INTERVIEW_ARCHIVE_KIND_LABELS.get(kind, kind)}：{row.title}",
        user_id=safe_user_id,
        entity_type="interview_archive",
        entity_id=row.id,
        detail={
            "kind": kind,
            "title": row.title,
            "sourceJobId": safe_source,
            "contentHash": digest[:16],
            "deduped": False,
        },
        db=db,
    )
    return row, False


def archive_from_job_result(
    db: Session,
    *,
    user_id: int,
    job_id: str,
    kind: str,
    payload: dict[str, Any],
    result: dict[str, Any],
) -> tuple[InterviewArchive, bool] | None:
    """后台任务成功后自动归档；内容不完整时返回 None，不抛业务错误。"""
    company = _clean_text(payload.get("company"), 120)
    role = _clean_text(payload.get("role"), 120)
    salary = _clean_text(payload.get("salary"), 60)
    if kind == "jd":
        jd_text = str(result.get("jd") or "").strip()
        if len(jd_text) < 20:
            return None
        return create_archive(
            db,
            user_id=user_id,
            kind="jd",
            company=company,
            role=role,
            salary=salary,
            content={"jd": jd_text, "extra": payload.get("extra") or "", "jdMeta": dict(result)},
            source_job_id=job_id,
        )
    if kind == "plan":
        try:
            return create_archive(
                db,
                user_id=user_id,
                kind="bank",
                company=company,
                role=role,
                salary=salary,
                content={"plan": dict(result)},
                source_job_id=job_id,
            )
        except InterviewArchiveValidationError:
            return None
    return None


def list_archives_for_user(
    db: Session,
    user_id: int,
    *,
    kind: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[InterviewArchive], int]:
    query = db.query(InterviewArchive).filter(InterviewArchive.user_id == int(user_id))
    if kind:
        query = query.filter(InterviewArchive.kind == kind)
    total = int(query.count())
    rows = (
        query.order_by(InterviewArchive.created_at.desc(), InterviewArchive.id.desc())
        .offset(max(0, int(offset)))
        .limit(max(1, min(int(limit), 100)))
        .all()
    )
    return rows, total


def get_archive_for_user(db: Session, user_id: int, archive_id: str) -> InterviewArchive | None:
    return (
        db.query(InterviewArchive)
        .filter(
            InterviewArchive.id == str(archive_id),
            InterviewArchive.user_id == int(user_id),
        )
        .first()
    )


def delete_archive_for_user(db: Session, user_id: int, archive_id: str) -> None:
    row = get_archive_for_user(db, user_id, archive_id)
    if row is None:
        raise InterviewArchiveNotFoundError("档案不存在或无权操作")
    safe_user_id = int(user_id)
    snapshot = {"id": row.id, "kind": row.kind, "title": row.title or ""}
    db.delete(row)
    db.commit()
    bump_api_cache("interview_archives", user_id=safe_user_id)
    record_event(
        category="interview_archive",
        event="archive.deleted",
        message=f"删除{INTERVIEW_ARCHIVE_KIND_LABELS.get(snapshot['kind'], snapshot['kind'])}：{snapshot['title']}",
        user_id=safe_user_id,
        entity_type="interview_archive",
        entity_id=snapshot["id"],
        detail={"kind": snapshot["kind"], "title": snapshot["title"]},
        db=db,
    )