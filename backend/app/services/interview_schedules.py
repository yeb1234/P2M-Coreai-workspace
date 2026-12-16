"""面试安排与复盘：业务规则、日历联动与序列化。

设计要点：
- 所有读写都带 user_id 过滤，跨用户一律当作不存在；
- 面试安排创建/修改/恢复时自动 upsert 一条 schedule_items（type=event, priority=high）；
- 取消/删除安排会把对应日历项软删，恢复安排时清掉 deleted_at，不留下重复事件；
- 复盘与安排一对一，保存复盘即把安排置为 completed，并同步日历项为 completed；
- 业务校验失败抛 InterviewScheduleError，由路由统一转成 422。
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.event_log import record_event
from app.models import (
    InterviewPlanJob,
    InterviewReview,
    InterviewSchedule,
    ScheduleItem,
)

ROUND_LABELS = {
    "first": "一面",
    "second": "二面",
    "third": "三面",
    "hr": "HR 面",
    "final": "终面",
    "other": "其他",
}
MEETING_MODE_LABELS = {
    "video": "视频面试",
    "onsite": "现场面试",
    "phone": "电话面试",
}
STATUS_LABELS = {
    "scheduled": "待面试",
    "completed": "已完成",
    "cancelled": "已取消",
}
REVIEW_RESULT_LABELS = {
    "passed": "通过",
    "rejected": "未通过",
    "pending": "等通知",
    "withdrawn": "未参加",
}

ALLOWED_ROUNDS = set(ROUND_LABELS)
ALLOWED_MEETING_MODES = set(MEETING_MODE_LABELS)
ALLOWED_SCHEDULE_STATUSES = set(STATUS_LABELS)
ALLOWED_REVIEW_RESULTS = set(REVIEW_RESULT_LABELS)


class InterviewScheduleError(ValueError):
    """业务校验错误（路由层转 422）。"""


class InterviewScheduleNotFoundError(LookupError):
    """安排不存在或不属于当前用户（路由层转 404）。"""


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.replace(microsecond=0).isoformat(timespec="seconds")


def _naive_local(value: datetime) -> datetime:
    """统一成本地 naive 分钟精度，与 ScheduleItem 的存储口径一致。"""
    if value.tzinfo is not None:
        value = value.astimezone().replace(tzinfo=None)
    return value.replace(second=0, microsecond=0)


def _clean_short(value: str | None, max_len: int) -> str:
    return (value or "").strip()[:max_len]


def _clean_text(value: str | None, max_len: int) -> str:
    return (value or "").strip()[:max_len]


def _round_label(round_type: str) -> str:
    return ROUND_LABELS.get(round_type, "其他")


def _meeting_label(meeting_mode: str) -> str:
    return MEETING_MODE_LABELS.get(meeting_mode, "视频面试")


def _status_label(status: str) -> str:
    return STATUS_LABELS.get(status, "待面试")


def _validate_jd_job(db: Session, user_id: int, jd_job_id: str | None) -> str | None:
    """允许为空；填了就必须是当前用户的 JD 生成任务，避免引用别人的任务 id。"""
    if jd_job_id is None:
        return None
    cleaned = jd_job_id.strip()
    if not cleaned:
        return None
    job = (
        db.query(InterviewPlanJob)
        .filter(
            InterviewPlanJob.id == cleaned,
            InterviewPlanJob.user_id == user_id,
            InterviewPlanJob.kind == "jd",
        )
        .first()
    )
    if job is None:
        raise InterviewScheduleError("关联的 JD 任务不存在或不属于当前用户")
    return cleaned


def _validate_common_fields(data: dict) -> None:
    if "company" in data:
        if not isinstance(data["company"], str) or not data["company"].strip():
            raise InterviewScheduleError("请填写公司名称")
    if "role" in data:
        if not isinstance(data["role"], str) or not data["role"].strip():
            raise InterviewScheduleError("请填写岗位名称")
    if "round_type" in data and data["round_type"] not in ALLOWED_ROUNDS:
        raise InterviewScheduleError("不支持的面试轮次")
    if "meeting_mode" in data and data["meeting_mode"] not in ALLOWED_MEETING_MODES:
        raise InterviewScheduleError("不支持的面试形式")
    if "status" in data and data["status"] not in ALLOWED_SCHEDULE_STATUSES:
        raise InterviewScheduleError("不支持的安排状态")
    if "duration_minutes" in data:
        duration = data["duration_minutes"]
        if not isinstance(duration, int) or duration < 15 or duration > 480:
            raise InterviewScheduleError("面试时长需在 15 到 480 分钟之间")
    if "scheduled_at" in data:
        if not isinstance(data["scheduled_at"], datetime):
            raise InterviewScheduleError("请填写有效的面试时间")


def calendar_item_description(schedule: InterviewSchedule) -> str:
    """生成日历时间块的说明，方便在周历里不点开也能看到关键信号。"""
    round_text = _round_label(schedule.round_type)
    if schedule.round_note:
        round_text = f"{round_text}（{schedule.round_note}）"
    lines = [
        f"面试轮次：{round_text}",
        f"面试形式：{_meeting_label(schedule.meeting_mode)}"
        + (f" · {schedule.location}" if schedule.location else ""),
        "出席："
        + "、".join(
            part
            for part in (
                "高层领导" if schedule.has_senior_leader else "",
                "老板" if schedule.has_boss else "",
            )
            if part
        )
        if (schedule.has_senior_leader or schedule.has_boss)
        else "出席：未标记高层领导 / 老板",
    ]
    if schedule.interviewer_names:
        lines.append(f"面试官：{schedule.interviewer_names}")
    if schedule.jd_text:
        compact = re.sub(r"\s+", " ", schedule.jd_text).strip()
        summary = compact[:280] + ("…" if len(compact) > 280 else "")
        lines.append(f"JD 摘要：{summary}")
    if schedule.notes:
        lines.append(f"备注：{schedule.notes[:500]}")
    lines.append("来源：面试安排（自动同步）")
    return "\n".join(lines)


def _calendar_title(schedule: InterviewSchedule) -> str:
    return f"面试｜{schedule.company} · {schedule.role} · {_round_label(schedule.round_type)}"


def _find_calendar_item(db: Session, schedule: InterviewSchedule) -> ScheduleItem | None:
    if not schedule.calendar_item_id:
        return None
    return (
        db.query(ScheduleItem)
        .filter(
            ScheduleItem.id == schedule.calendar_item_id,
            ScheduleItem.user_id == schedule.user_id,
        )
        .first()
    )


def sync_calendar_item(db: Session, schedule: InterviewSchedule) -> ScheduleItem | None:
    """把安排同步成 schedule_items 中的 event 时间块（调用方负责 commit）。"""
    now = datetime.now()
    item = _find_calendar_item(db, schedule)

    if schedule.status == "cancelled":
        if item is not None:
            item.deleted_at = now
            item.updated_at = now
        return item

    start_at = _naive_local(schedule.scheduled_at)
    due_at = start_at + timedelta(minutes=max(1, int(schedule.duration_minutes or 60)))
    title = _calendar_title(schedule)
    description = calendar_item_description(schedule)

    if item is None:
        item = ScheduleItem(
            id=uuid4().hex,
            user_id=schedule.user_id,
            type="event",
            title=title,
            description=description,
            status="pending",
            priority="high",
            start_at=start_at,
            due_at=due_at,
            reminder_at=None,
            pomodoro_count=0,
            pomodoro_rounds=0,
            total_focus_minutes=0,
            completed_at=None,
            deleted_at=None,
            sort_order=0,
            created_at=now,
            updated_at=now,
        )
        db.add(item)
        schedule.calendar_item_id = item.id
    else:
        item.type = "event"
        item.title = title
        item.description = description
        item.priority = "high"
        item.start_at = start_at
        item.due_at = due_at
        item.deleted_at = None
        item.updated_at = now

    if schedule.status == "completed":
        item.status = "completed"
        if item.completed_at is None:
            item.completed_at = _naive_local(schedule.updated_at or now)
    else:
        item.status = "pending"
        item.completed_at = None

    return item


def review_to_dict(review: InterviewReview | None) -> dict | None:
    if review is None:
        return None
    return {
        "id": review.id,
        "scheduleId": review.schedule_id,
        "result": review.result,
        "resultLabel": REVIEW_RESULT_LABELS.get(review.result, review.result),
        "overallRating": review.overall_rating,
        "difficultyRating": review.difficulty_rating,
        "questionsAsked": review.questions_asked or "",
        "wentWell": review.went_well or "",
        "wentPoorly": review.went_poorly or "",
        "interviewerFeedback": review.interviewer_feedback or "",
        "nextActions": review.next_actions or "",
        "followUpAt": _iso(review.follow_up_at),
        "createdAt": _iso(review.created_at),
        "updatedAt": _iso(review.updated_at),
    }


def schedule_to_dict(
    schedule: InterviewSchedule,
    review: InterviewReview | None = None,
    *,
    calendar_active: bool | None = None,
    now: datetime | None = None,
) -> dict:
    check_now = now or datetime.now()
    ends_at = None
    if schedule.scheduled_at is not None:
        ends_at = schedule.scheduled_at + timedelta(minutes=max(1, int(schedule.duration_minutes or 60)))
    if calendar_active is None:
        calendar_active = bool(schedule.calendar_item_id and schedule.status != "cancelled")
    return {
        "id": schedule.id,
        "company": schedule.company,
        "role": schedule.role,
        "salary": schedule.salary or "",
        "jdText": schedule.jd_text or "",
        "jdJobId": schedule.jd_job_id,
        "roundType": schedule.round_type,
        "roundLabel": _round_label(schedule.round_type),
        "roundNote": schedule.round_note or "",
        "hasSeniorLeader": bool(schedule.has_senior_leader),
        "hasBoss": bool(schedule.has_boss),
        "interviewerNames": schedule.interviewer_names or "",
        "meetingMode": schedule.meeting_mode,
        "meetingModeLabel": _meeting_label(schedule.meeting_mode),
        "location": schedule.location or "",
        "scheduledAt": _iso(schedule.scheduled_at),
        "durationMinutes": schedule.duration_minutes,
        "endsAt": _iso(ends_at),
        "status": schedule.status,
        "statusLabel": _status_label(schedule.status),
        "calendarItemId": schedule.calendar_item_id,
        "calendarLinked": bool(calendar_active),
        "notes": schedule.notes or "",
        "isPast": bool(schedule.status == "scheduled" and schedule.scheduled_at < check_now),
        "needsReview": bool(
            schedule.status != "cancelled"
            and review is None
            and schedule.scheduled_at <= check_now
        ),
        "review": review_to_dict(review),
        "createdAt": _iso(schedule.created_at),
        "updatedAt": _iso(schedule.updated_at),
    }


def _get_schedule(db: Session, user_id: int, schedule_id: str) -> InterviewSchedule | None:
    return (
        db.query(InterviewSchedule)
        .filter(
            InterviewSchedule.id == schedule_id,
            InterviewSchedule.user_id == user_id,
        )
        .first()
    )


def _get_review(db: Session, user_id: int, schedule_id: str) -> InterviewReview | None:
    return (
        db.query(InterviewReview)
        .filter(
            InterviewReview.schedule_id == schedule_id,
            InterviewReview.user_id == user_id,
        )
        .first()
    )


def _calendar_active_for(db: Session, schedule: InterviewSchedule) -> bool:
    if not schedule.calendar_item_id:
        return False
    item = _find_calendar_item(db, schedule)
    return bool(item is not None and item.deleted_at is None)


def list_schedules(db: Session, user_id: int) -> list[dict]:
    schedules = (
        db.query(InterviewSchedule)
        .filter(InterviewSchedule.user_id == user_id)
        .order_by(InterviewSchedule.scheduled_at.desc(), InterviewSchedule.created_at.desc())
        .all()
    )
    if not schedules:
        return []
    schedule_ids = [item.id for item in schedules]
    reviews = (
        db.query(InterviewReview)
        .filter(
            InterviewReview.user_id == user_id,
            InterviewReview.schedule_id.in_(schedule_ids),
        )
        .all()
    )
    review_map = {item.schedule_id: item for item in reviews}
    calendar_ids = [item.calendar_item_id for item in schedules if item.calendar_item_id]
    active_calendar_ids: set[str] = set()
    if calendar_ids:
        rows = (
            db.query(ScheduleItem.id)
            .filter(
                ScheduleItem.user_id == user_id,
                ScheduleItem.id.in_(calendar_ids),
                ScheduleItem.deleted_at.is_(None),
            )
            .all()
        )
        active_calendar_ids = {row[0] for row in rows}
    now = datetime.now()
    return [
        schedule_to_dict(
            schedule,
            review_map.get(schedule.id),
            calendar_active=bool(
                schedule.calendar_item_id in active_calendar_ids
            ) and schedule.status != "cancelled",
            now=now,
        )
        for schedule in schedules
    ]


def get_schedule(db: Session, user_id: int, schedule_id: str) -> dict:
    schedule = _get_schedule(db, user_id, schedule_id)
    if schedule is None:
        raise InterviewScheduleNotFoundError("面试安排不存在")
    return schedule_to_dict(
        schedule,
        _get_review(db, user_id, schedule_id),
        calendar_active=_calendar_active_for(db, schedule),
    )


def create_schedule(db: Session, user_id: int, data: dict) -> dict:
    _validate_common_fields(data)
    company = _clean_short(data.get("company"), 120)
    role = _clean_short(data.get("role"), 120)
    if not company or not role:
        raise InterviewScheduleError("请填写公司名称和岗位名称")
    round_type = data.get("round_type") or "first"
    meeting_mode = data.get("meeting_mode") or "video"
    scheduled_at = _naive_local(data["scheduled_at"])
    duration_minutes = int(data.get("duration_minutes") or 60)
    if duration_minutes < 15 or duration_minutes > 480:
        raise InterviewScheduleError("面试时长需在 15 到 480 分钟之间")
    jd_job_id = _validate_jd_job(db, user_id, data.get("jd_job_id"))
    now = datetime.now()

    schedule = InterviewSchedule(
        id=uuid4().hex,
        user_id=user_id,
        company=company,
        role=role,
        salary=_clean_short(data.get("salary"), 60),
        jd_text=_clean_text(data.get("jd_text"), 12000),
        jd_job_id=jd_job_id,
        round_type=round_type,
        round_note=_clean_short(data.get("round_note"), 80),
        has_senior_leader=bool(data.get("has_senior_leader")),
        has_boss=bool(data.get("has_boss")),
        interviewer_names=_clean_short(data.get("interviewer_names"), 240),
        meeting_mode=meeting_mode,
        location=_clean_short(data.get("location"), 300),
        scheduled_at=scheduled_at,
        duration_minutes=duration_minutes,
        status="scheduled",
        calendar_item_id=None,
        notes=_clean_text(data.get("notes"), 4000),
        created_at=now,
        updated_at=now,
    )
    try:
        db.add(schedule)
        db.flush()
        sync_calendar_item(db, schedule)
        db.commit()
        db.refresh(schedule)
        data = schedule_to_dict(
            schedule,
            None,
            calendar_active=_calendar_active_for(db, schedule),
            now=now,
        )
        record_event(
            category="interview_schedule",
            event="schedule.created",
            message=f"新建面试安排：{schedule.company} · {schedule.role}（{ROUND_LABELS.get(schedule.round_type, schedule.round_type)}）",
            user_id=int(user_id),
            entity_type="interview_schedule",
            entity_id=schedule.id,
            detail={
                "company": schedule.company,
                "role": schedule.role,
                "roundType": schedule.round_type,
                "scheduledAt": schedule.scheduled_at.isoformat() if schedule.scheduled_at else None,
            },
            db=db,
        )
        return data
    except Exception:
        db.rollback()
        raise


def update_schedule(db: Session, user_id: int, schedule_id: str, updates: dict) -> dict:
    schedule = _get_schedule(db, user_id, schedule_id)
    if schedule is None:
        raise InterviewScheduleNotFoundError("面试安排不存在")
    # 过滤掉不允许直接改的字段
    allowed = {
        "company",
        "role",
        "salary",
        "jd_text",
        "jd_job_id",
        "round_type",
        "round_note",
        "has_senior_leader",
        "has_boss",
        "interviewer_names",
        "meeting_mode",
        "location",
        "scheduled_at",
        "duration_minutes",
        "status",
        "notes",
    }
    clean_updates = {key: value for key, value in updates.items() if key in allowed}
    _validate_common_fields(clean_updates)
    if "jd_job_id" in clean_updates:
        clean_updates["jd_job_id"] = _validate_jd_job(
            db, user_id, clean_updates["jd_job_id"]
        )
    if "scheduled_at" in clean_updates:
        if clean_updates["scheduled_at"] is None:
            raise InterviewScheduleError("请填写有效的面试时间")
        clean_updates["scheduled_at"] = _naive_local(clean_updates["scheduled_at"])
    if "company" in clean_updates:
        clean_updates["company"] = _clean_short(clean_updates["company"], 120)
        if not clean_updates["company"]:
            raise InterviewScheduleError("请填写公司名称")
    if "role" in clean_updates:
        clean_updates["role"] = _clean_short(clean_updates["role"], 120)
        if not clean_updates["role"]:
            raise InterviewScheduleError("请填写岗位名称")
    if "salary" in clean_updates:
        clean_updates["salary"] = _clean_short(clean_updates["salary"], 60)
    if "jd_text" in clean_updates:
        clean_updates["jd_text"] = _clean_text(clean_updates["jd_text"], 12000)
    if "round_note" in clean_updates:
        clean_updates["round_note"] = _clean_short(clean_updates["round_note"], 80)
    if "interviewer_names" in clean_updates:
        clean_updates["interviewer_names"] = _clean_short(
            clean_updates["interviewer_names"], 240
        )
    if "location" in clean_updates:
        clean_updates["location"] = _clean_short(clean_updates["location"], 300)
    if "notes" in clean_updates:
        clean_updates["notes"] = _clean_text(clean_updates["notes"], 4000)
    if "has_senior_leader" in clean_updates:
        clean_updates["has_senior_leader"] = bool(clean_updates["has_senior_leader"])
    if "has_boss" in clean_updates:
        clean_updates["has_boss"] = bool(clean_updates["has_boss"])
    if "duration_minutes" in clean_updates:
        clean_updates["duration_minutes"] = int(clean_updates["duration_minutes"])

    now = datetime.now()
    try:
        for key, value in clean_updates.items():
            setattr(schedule, key, value)
        schedule.updated_at = now
        db.flush()
        sync_calendar_item(db, schedule)
        db.commit()
        db.refresh(schedule)
        data = schedule_to_dict(
            schedule,
            _get_review(db, user_id, schedule_id),
            calendar_active=_calendar_active_for(db, schedule),
            now=now,
        )
        record_event(
            category="interview_schedule",
            event="schedule.updated",
            message=f"更新面试安排：{schedule.company} · {schedule.role}（状态：{STATUS_LABELS.get(schedule.status, schedule.status)}）",
            user_id=int(user_id),
            entity_type="interview_schedule",
            entity_id=schedule.id,
            detail={
                "company": schedule.company,
                "role": schedule.role,
                "status": schedule.status,
                "changedFields": sorted(clean_updates.keys()),
            },
            db=db,
        )
        return data
    except Exception:
        db.rollback()
        raise


def upsert_review(db: Session, user_id: int, schedule_id: str, payload: dict) -> dict:
    schedule = _get_schedule(db, user_id, schedule_id)
    if schedule is None:
        raise InterviewScheduleNotFoundError("面试安排不存在")
    result = payload.get("result") or "pending"
    if result not in ALLOWED_REVIEW_RESULTS:
        raise InterviewScheduleError("不支持的复盘结果")
    for field in ("overall_rating", "difficulty_rating"):
        value = payload.get(field)
        if value is not None and (not isinstance(value, int) or value < 1 or value > 5):
            raise InterviewScheduleError("评分需在 1 到 5 之间")

    follow_up_at = payload.get("follow_up_at")
    if follow_up_at is not None:
        follow_up_at = _naive_local(follow_up_at)
    now = datetime.now()
    review = _get_review(db, user_id, schedule_id)
    try:
        if review is None:
            review = InterviewReview(
                id=uuid4().hex,
                user_id=user_id,
                schedule_id=schedule.id,
                created_at=now,
                updated_at=now,
            )
            db.add(review)
        review.result = result
        review.overall_rating = payload.get("overall_rating")
        review.difficulty_rating = payload.get("difficulty_rating")
        review.questions_asked = _clean_text(payload.get("questions_asked"), 8000)
        review.went_well = _clean_text(payload.get("went_well"), 4000)
        review.went_poorly = _clean_text(payload.get("went_poorly"), 4000)
        review.interviewer_feedback = _clean_text(
            payload.get("interviewer_feedback"), 4000
        )
        review.next_actions = _clean_text(payload.get("next_actions"), 4000)
        review.follow_up_at = follow_up_at
        review.updated_at = now

        schedule.status = "completed"
        schedule.updated_at = now
        db.flush()
        sync_calendar_item(db, schedule)
        db.commit()
        db.refresh(review)
        db.refresh(schedule)
        data = schedule_to_dict(
            schedule,
            review,
            calendar_active=_calendar_active_for(db, schedule),
            now=now,
        )
        record_event(
            category="interview_schedule",
            event="schedule.review_saved",
            message=f"保存面试复盘：{schedule.company} · {schedule.role}（{REVIEW_RESULT_LABELS.get(review.result, review.result)}）",
            user_id=int(user_id),
            entity_type="interview_schedule",
            entity_id=schedule.id,
            detail={
                "reviewId": review.id,
                "result": review.result,
                "overallRating": review.overall_rating,
                "difficultyRating": review.difficulty_rating,
            },
            db=db,
        )
        return data
    except Exception:
        db.rollback()
        raise


def delete_schedule(db: Session, user_id: int, schedule_id: str) -> None:
    schedule = _get_schedule(db, user_id, schedule_id)
    if schedule is None:
        raise InterviewScheduleNotFoundError("面试安排不存在")
    snapshot = {"id": schedule.id, "company": schedule.company, "role": schedule.role}
    now = datetime.now()
    try:
        item = _find_calendar_item(db, schedule)
        if item is not None and item.deleted_at is None:
            item.deleted_at = now
            item.updated_at = now
        review = _get_review(db, user_id, schedule_id)
        if review is not None:
            db.delete(review)
        db.flush()
        db.delete(schedule)
        db.commit()
    except Exception:
        db.rollback()
        raise
    record_event(
        category="interview_schedule",
        event="schedule.deleted",
        message=f"删除面试安排：{snapshot['company']} · {snapshot['role']}",
        user_id=int(user_id),
        entity_type="interview_schedule",
        entity_id=snapshot["id"],
        detail=snapshot,
        db=db,
    )


def sync_calendar(db: Session, user_id: int, schedule_id: str) -> dict:
    schedule = _get_schedule(db, user_id, schedule_id)
    if schedule is None:
        raise InterviewScheduleNotFoundError("面试安排不存在")
    now = datetime.now()
    try:
        sync_calendar_item(db, schedule)
        schedule.updated_at = now
        db.commit()
        db.refresh(schedule)
        return schedule_to_dict(
            schedule,
            _get_review(db, user_id, schedule_id),
            calendar_active=_calendar_active_for(db, schedule),
            now=now,
        )
    except Exception:
        db.rollback()
        raise