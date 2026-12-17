"""面试计划 / JD 生成后台任务：DB 状态源 + RQ + 独立队列。

## 为什么不再同步等

120 分钟（约 20 题）的模拟面试计划用本地模型要跑 4~10 分钟，
原先 FastAPI 同步等结果：浏览器一刷新 / 切页 / 网关超时，连接就断了，
用户拿不到结果还白扣一次每日 AI 额度。

## 结构

    interview_plan_jobs 表   ← 唯一可信状态源（user_id / status / stage / result）
            ↓ 投递
    RQ 队列 interview_plan   ← 只负责叫醒 worker；Redis 丢了也能靠 DB 恢复
            ↓ 消费
    interview-worker 容器     ← 独立于转写 worker，互不堵车

## 关键约定

1. **按用户隔离**：user_id 必填；提交去重、查询任务、取最新任务都带 user_id。
2. **同一用户同 kind 只跑一个**：DB 部分唯一索引兜底并发重复点击；重复提交
   直接返回已有活跃任务，不重复扣额度。
3. **失败退配额**：只有最终 failed（含重试次数用尽 / 崩溃恢复判定失败）才退，
   通过 quota_refunded 保证只退一次。
4. **任务可重入**：worker 用 `UPDATE ... WHERE status='queued'` 原子抢单，
   重复投递的 RQ job 第二条会直接跳过。
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.event_log import write_log
from app.database import SessionLocal
from app.models import InterviewPlanJob, InterviewPlanJobLog
from app.services import interview_generation_cache
from app.services.interview_archives import archive_from_job_result
from app.services.interview_plan import (
    generate_jd,
    generate_plan,
    normalize_llm_provider,
    provider_display_label,
)
from app.services.quota import (
    ai_daily_quota_for,
    quota_exceeded_detail,
    refund_ai_daily_quota,
)
from app.services.rq_client import get_redis_connection, interview_plan_queue

logger = logging.getLogger(__name__)

INTERVIEW_JOB_KINDS = ("plan", "jd")
INTERVIEW_JOB_KIND_LABELS = {"plan": "模拟面试计划", "jd": "面试 JD 生成"}

# 单次尝试最多重试 2 次（含首次）；失败后只重试一次，避免任务无限挂住。
INTERVIEW_JOB_MAX_ATTEMPTS = 2
# RQ 单次尝试超时：必须盖住本地计划 930s budget + 联网检索 + 入库余量；
# 超全学习版多批累计预算最长 1500s，因此统一抬到 30 分钟（1800s）。
INTERVIEW_JOB_TIMEOUT_SECONDS = 30 * 60
# 结果已经写进 DB，Redis 里的 RQ 记录只留几分钟供对账看状态即可。
INTERVIEW_JOB_RESULT_TTL_SECONDS = 300
INTERVIEW_JOB_FAILURE_TTL_SECONDS = 600

# 本地模型流式输出进度写库节流：按时间或字符数触发，避免每个 token 都开一次事务
INTERVIEW_JOB_PROGRESS_FLUSH_SECONDS = 1.5
INTERVIEW_JOB_PROGRESS_FLUSH_CHARS = 240
# 预览文本最多保留的字符数（保留尾部最新内容；完整结果仍以 result 为准）
INTERVIEW_JOB_PROGRESS_MAX_CHARS = 24000

# 阶段常量（worker 写入 stage，前端按这个显示步骤进度）
STAGE_QUEUED = "queued"
STAGE_STARTING = "starting"
STAGE_WEB_SEARCH = "web_search"
STAGE_BANK = "bank"
STAGE_GENERATING = "generating"
STAGE_RETRY_WAIT = "retry_wait"
STAGE_DONE = "done"
STAGE_FAILED = "failed"

STAGE_LABELS = {
    STAGE_QUEUED: "排队等待",
    STAGE_STARTING: "开始执行",
    STAGE_WEB_SEARCH: "联网检索岗位资料",
    STAGE_BANK: "检索个人题库参考题",
    STAGE_GENERATING: "模型生成内容",
    STAGE_RETRY_WAIT: "等待重试",
    STAGE_DONE: "生成完成",
    STAGE_FAILED: "生成失败",
}
JOB_STATUS_LABELS = {
    "queued": "排队中",
    "running": "生成中",
    "done": "已完成",
    "failed": "失败",
    "cancelled": "已取消",
}
JOB_LOG_EVENT_LABELS = {
    "submitted": "提交任务",
    "enqueued": "进入队列",
    "enqueue_failed": "投递失败",
    "started": "开始执行",
    "stage": "阶段切换",
    "first_output": "开始输出",
    "batch": "分批进度",
    "cache_hit": "命中缓存",
    "retry": "失败重试",
    "done": "生成完成",
    "failed": "生成失败",
    "recovered": "自动恢复",
}

_RECOVERY_LOCK_KEY = "ivplan:recovery:lock"
_RECOVERY_LOCK_TTL_SECONDS = 120


class InterviewJobQuotaError(Exception):
    """每日 AI 额度已用完（路由层转成 HTTP 429）。"""


class InterviewJobNotFoundError(Exception):
    """任务不存在或不属于当前用户。"""


class InterviewJobActiveError(Exception):
    """任务仍在排队/生成中，不能直接删除。"""


def _safe_message(value: Any, limit: int = 1000) -> str:
    return (str(value or "") or "（无）")[:limit]


def _append_job_log(
    job_id: str,
    user_id: int,
    level: str,
    event: str,
    message: str,
    detail: dict[str, Any] | None = None,
) -> None:
    """同时写标准 JSON 日志和任务事件表；日志失败绝不影响主流程。"""
    safe_level = level if level in ("info", "warning", "error") else "info"
    safe_message = _safe_message(message)
    safe_detail = dict(detail) if isinstance(detail, dict) else None
    # 进程日志统一走结构化事件格式（category/event/entity/detail），DB 另写任务日志表。
    write_log(
        category="interview_job",
        event=str(event),
        message=safe_message,
        level=safe_level,
        user_id=int(user_id),
        entity_type="interview_plan_job",
        entity_id=str(job_id),
        detail={"kind": "interview_job", **(safe_detail or {})},
    )
    db = SessionLocal()
    try:
        db.add(
            InterviewPlanJobLog(
                job_id=str(job_id),
                user_id=int(user_id),
                level=safe_level,
                event=str(event)[:32],
                message=safe_message,
                detail=safe_detail,
                created_at=datetime.now(),
            )
        )
        db.commit()
    except Exception:  # noqa: BLE001 —— 迁移未跑/库抖动时降级为仅标准日志
        db.rollback()
        logger.warning("写入面试任务日志表失败 job=%s event=%s", job_id, event, exc_info=True)
    finally:
        db.close()


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def job_to_dict(job: InterviewPlanJob, *, include_payload: bool = False) -> dict[str, Any]:
    """把 ORM 任务转成前端轮询用的结构；result 里合并提交时扣的配额快照。"""
    result: dict[str, Any] | None = None
    if isinstance(job.result, dict):
        result = dict(job.result)
        if job.quota_used is not None and not job.quota_refunded:
            result["quota"] = {
                "used": int(job.quota_used),
                "limit": int(job.quota_limit or 0),
            }
    payload = dict(job.payload or {})
    llm_provider = normalize_llm_provider(payload.get("llm_provider"))
    data: dict[str, Any] = {
        "id": job.id,
        "kind": job.kind,
        "status": job.status,
        "stage": job.stage or STAGE_QUEUED,
        "error": job.error or "",
        "attempts": int(job.attempts or 0),
        "createdAt": _iso(job.created_at),
        "startedAt": _iso(job.started_at),
        "finishedAt": _iso(job.finished_at),
        "progressText": job.progress_text or "",
        "cacheHit": bool(getattr(job, "cache_hit", False)),
        "reusedFromJobId": getattr(job, "reused_from_job_id", None),
        "promptVersion": getattr(job, "prompt_version", None),
        "resultVersion": getattr(job, "result_version", None),
        "llmProvider": llm_provider,
        "llmModel": str(payload.get("llm_model") or "").strip()[:120],
        "planMode": str(payload.get("plan_mode") or "standard"),
        "fullCategory": str(payload.get("full_category") or ""),
        "result": result,
    }
    if include_payload:
        data["payload"] = payload
    return data


def job_history_item(job: InterviewPlanJob) -> dict[str, Any]:
    """历史列表项：不返回完整 result / JD / 简历正文，避免列表接口过重。"""
    payload = dict(job.payload or {})
    result = job.result if isinstance(job.result, dict) else {}
    questions = result.get("questions") if isinstance(result, dict) else None
    question_count = len(questions) if isinstance(questions, list) else 0
    return {
        "id": job.id,
        "kind": job.kind,
        "status": job.status,
        "stage": job.stage or STAGE_QUEUED,
        "error": (job.error or "")[:500],
        "attempts": int(job.attempts or 0),
        "createdAt": _iso(job.created_at),
        "startedAt": _iso(job.started_at),
        "finishedAt": _iso(job.finished_at),
        "company": str(payload.get("company") or "")[:120],
        "role": str(payload.get("role") or "")[:120],
        "salary": str(payload.get("salary") or "")[:60],
        "durationMinutes": (
            int(payload.get("duration_minutes") or 60) if job.kind == "plan" else None
        ),
        "questionCount": question_count,
        "title": str(result.get("title") or "")[:200] if isinstance(result, dict) else "",
        "hasResult": isinstance(job.result, dict) and bool(job.result),
        "llmProvider": normalize_llm_provider(payload.get("llm_provider")),
        "llmModel": str(payload.get("llm_model") or "").strip()[:120],
        "planMode": str(payload.get("plan_mode") or "standard") if job.kind == "plan" else None,
        "fullCategory": str(payload.get("full_category") or "") if job.kind == "plan" else None,
        "provider": str(result.get("provider") or "")[:20] if isinstance(result, dict) else "",
        "model": str(result.get("model") or "")[:120] if isinstance(result, dict) else "",
        "cacheHit": bool(getattr(job, "cache_hit", False)),
        "promptVersion": getattr(job, "prompt_version", None),
        "resultVersion": getattr(job, "result_version", None),
    }


def job_log_to_dict(row: InterviewPlanJobLog) -> dict[str, Any]:
    return {
        "id": row.id,
        "jobId": row.job_id,
        "level": row.level,
        "event": row.event,
        "eventLabel": JOB_LOG_EVENT_LABELS.get(row.event or "", row.event or ""),
        "message": row.message or "",
        "detail": row.detail if isinstance(row.detail, dict) else None,
        "createdAt": _iso(row.created_at),
    }


def list_jobs_for_user(
    db: Session,
    user_id: int,
    *,
    kind: str | None = None,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[InterviewPlanJob], int]:
    """当前用户的历史任务（按创建时间倒序分页），严格带 user_id 过滤。"""
    query = db.query(InterviewPlanJob).filter(InterviewPlanJob.user_id == int(user_id))
    if kind:
        query = query.filter(InterviewPlanJob.kind == kind)
    if status:
        query = query.filter(InterviewPlanJob.status == status)
    total = int(query.count())
    rows = (
        query.order_by(InterviewPlanJob.created_at.desc(), InterviewPlanJob.id.desc())
        .offset(max(0, int(offset)))
        .limit(max(1, min(int(limit), 100)))
        .all()
    )
    return rows, total


def list_job_logs_for_user(
    db: Session,
    user_id: int,
    job_id: str,
    *,
    limit: int = 200,
) -> list[InterviewPlanJobLog] | None:
    """返回任务日志（按时间正序）；任务不存在/不属于该用户时返回 None。"""
    job = get_job_for_user(db, user_id, job_id)
    if job is None:
        return None
    rows = (
        db.query(InterviewPlanJobLog)
        .filter(
            InterviewPlanJobLog.job_id == job.id,
            InterviewPlanJobLog.user_id == int(user_id),
        )
        .order_by(InterviewPlanJobLog.created_at.asc(), InterviewPlanJobLog.id.asc())
        .limit(max(1, min(int(limit), 500)))
        .all()
    )
    return rows


def delete_job_for_user(db: Session, user_id: int, job_id: str) -> None:
    """删除已结束的历史任务及其日志；排队/生成中的任务不能删。"""
    job = get_job_for_user(db, user_id, job_id)
    if job is None:
        raise InterviewJobNotFoundError("任务不存在或无权操作")
    if job.status in ("queued", "running"):
        raise InterviewJobActiveError("任务仍在排队或生成中，完成或失败后才能删除")
    db.query(InterviewPlanJobLog).filter(
        InterviewPlanJobLog.job_id == job.id,
        InterviewPlanJobLog.user_id == int(user_id),
    ).delete(synchronize_session=False)
    db.delete(job)
    db.commit()


def active_job_for_user(db: Session, user_id: int, kind: str) -> InterviewPlanJob | None:
    """该用户在当前 kind 下正在排队/运行的任务（同一时间最多一个）。"""
    return (
        db.query(InterviewPlanJob)
        .filter(
            InterviewPlanJob.user_id == int(user_id),
            InterviewPlanJob.kind == kind,
            InterviewPlanJob.status.in_(("queued", "running")),
        )
        .order_by(InterviewPlanJob.created_at.desc())
        .first()
    )


def get_job_for_user(db: Session, user_id: int, job_id: str) -> InterviewPlanJob | None:
    """按任务 id 查询，但必须属于该用户 —— 别人的 job_id 一律查不到。"""
    return (
        db.query(InterviewPlanJob)
        .filter(
            InterviewPlanJob.id == str(job_id),
            InterviewPlanJob.user_id == int(user_id),
        )
        .first()
    )


def latest_job_for_user(db: Session, user_id: int, kind: str) -> InterviewPlanJob | None:
    return (
        db.query(InterviewPlanJob)
        .filter(
            InterviewPlanJob.user_id == int(user_id),
            InterviewPlanJob.kind == kind,
        )
        .order_by(InterviewPlanJob.created_at.desc(), InterviewPlanJob.id.desc())
        .first()
    )


def _safe_generation_fingerprint(
    kind: str,
    payload: dict[str, Any],
    user_id: int,
    *,
    runtime: dict[str, Any] | None = None,
):
    """构建出题缓存指纹；配置读取失败时降级为不缓存，不阻断提交。"""
    try:
        return interview_generation_cache.build_fingerprint(
            kind, payload, user_id, runtime=runtime
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("构建出题缓存指纹失败，本次跳过缓存 kind=%s: %s", kind, exc)
        return None


def _cache_done_message(kind: str, result: dict[str, Any]) -> str:
    questions = result.get("questions")
    question_count = len(questions) if isinstance(questions, list) else 0
    title = str(result.get("title") or INTERVIEW_JOB_KIND_LABELS.get(kind, "任务"))
    if kind == "plan":
        return f"复用缓存完成：{title}（共 {question_count} 题，用时 0 秒）"
    return f"复用缓存完成：{title}（用时 0 秒）"


def submit_interview_job(
    db: Session,
    *,
    user: Any,
    kind: str,
    payload: dict[str, Any],
) -> tuple[InterviewPlanJob, bool]:
    """提交一个面试任务，返回 (job, deduped)。

    - 同用户同 kind 已有 queued/running：直接返回旧任务，不扣额度；
    - 命中出题缓存（同用户同输入同版本）：直接生成 done 任务复用结果，不扣额度；
    - 否则扣一次每日 AI 额度、落库 queued、投递 RQ；
    - 数据库部分唯一索引兜底并发重复提交，冲突时退额度并返回已有任务。
    """
    if kind not in INTERVIEW_JOB_KINDS:
        raise ValueError(f"未知的面试任务类型: {kind}")
    user_id = int(user.id)

    existing = active_job_for_user(db, user_id, kind)
    if existing is not None:
        return existing, True

    fingerprint = _safe_generation_fingerprint(
        kind,
        payload,
        user_id,
        runtime=interview_generation_cache.load_runtime_settings_snapshot(db),
    )
    if fingerprint is not None and interview_generation_cache.cache_enabled():
        hit, cached_result, source_job_id = interview_generation_cache.lookup(
            kind, fingerprint, user_id=user_id
        )
        if hit and cached_result:
            now = datetime.now()
            job = InterviewPlanJob(
                id=uuid.uuid4().hex,
                user_id=user_id,
                kind=kind,
                status="done",
                stage=STAGE_DONE,
                payload=dict(payload),
                result=cached_result,
                attempts=0,
                quota_used=None,
                quota_limit=None,
                quota_refunded=False,
                input_hash=fingerprint.inputHash,
                prompt_version=fingerprint.promptVersion,
                result_version=fingerprint.resultVersion,
                cache_hit=True,
                reused_from_job_id=source_job_id,
                created_at=now,
                started_at=now,
                finished_at=now,
                updated_at=now,
            )
            db.add(job)
            try:
                db.commit()
            except Exception:  # noqa: BLE001 —— 缓存任务落库失败时退回正常排队
                db.rollback()
                logger.warning("写入缓存命中任务失败，退回正常排队 kind=%s", kind, exc_info=True)
                job = None
            if job is not None:
                db.refresh(job)
                try:
                    archive_from_job_result(
                        db,
                        user_id=user_id,
                        job_id=job.id,
                        kind=kind,
                        payload=dict(payload),
                        result=cached_result,
                    )
                    db.refresh(job)
                except Exception:  # noqa: BLE001
                    logger.warning("缓存命中自动归档失败 job=%s", job.id, exc_info=True)
                _append_job_log(
                    job.id,
                    user_id,
                    "info",
                    "cache_hit",
                    f"命中出题缓存，复用任务 {source_job_id or '（历史结果）'} 的结果（未消耗 AI 额度）",
                    {
                        "kind": kind,
                        "sourceJobId": source_job_id,
                        "promptVersion": fingerprint.promptVersion,
                        "resultVersion": fingerprint.resultVersion,
                        "inputHash": fingerprint.inputHash[:16],
                        "llmProvider": normalize_llm_provider(payload.get("llm_provider")),
                        "quotaConsumed": False,
                    },
                )
                _append_job_log(
                    job.id,
                    user_id,
                    "info",
                    "done",
                    _cache_done_message(kind, cached_result),
                    {
                        "kind": kind,
                        "attempt": 0,
                        "elapsedSeconds": 0,
                        "cached": True,
                        "sourceJobId": source_job_id,
                    },
                )
                return job, False

    quota = ai_daily_quota_for(getattr(user, "role", None))
    ok, used, limit = quota.consume(user_id)
    if not ok:
        raise InterviewJobQuotaError(
            quota_exceeded_detail(used, limit, INTERVIEW_JOB_KIND_LABELS.get(kind, "面试 AI"))
        )

    job = InterviewPlanJob(
        id=uuid.uuid4().hex,
        user_id=user_id,
        kind=kind,
        status="queued",
        stage=STAGE_QUEUED,
        payload=dict(payload),
        attempts=0,
        quota_used=int(used),
        quota_limit=int(limit),
        quota_refunded=False,
        input_hash=fingerprint.inputHash if fingerprint else None,
        prompt_version=fingerprint.promptVersion if fingerprint else None,
        result_version=fingerprint.resultVersion if fingerprint else None,
        cache_hit=False,
    )
    db.add(job)
    try:
        db.commit()
    except IntegrityError:
        # 并发双击：另一个请求先插入了活跃任务。把这次扣的额度退回去，返回已有任务。
        db.rollback()
        quota.refund(user_id)
        existing = active_job_for_user(db, user_id, kind)
        if existing is not None:
            return existing, True
        raise
    except Exception:
        db.rollback()
        quota.refund(user_id)
        raise
    db.refresh(job)

    submitted_provider = normalize_llm_provider(payload.get("llm_provider"))
    _append_job_log(
        job.id,
        user_id,
        "info",
        "submitted",
        f"已提交{INTERVIEW_JOB_KIND_LABELS.get(kind, '面试 AI')}任务（模型通道：{provider_display_label(submitted_provider)}），等待进入后台队列",
        {
            "kind": kind,
            "company": str(payload.get("company") or "")[:120],
            "role": str(payload.get("role") or "")[:120],
            "durationMinutes": payload.get("duration_minutes"),
            "llmProvider": submitted_provider,
            "llmModel": str(payload.get("llm_model") or "").strip()[:120],
            "quotaUsed": int(used),
            "quotaLimit": int(limit),
            "promptVersion": fingerprint.promptVersion if fingerprint else None,
            "resultVersion": fingerprint.resultVersion if fingerprint else None,
            "inputHash": fingerprint.inputHash[:16] if fingerprint else None,
        },
    )

    # 投递失败不影响正确性：DB 里已经是 queued，对账线程 / 启动恢复会补投。
    _push_interview_job(job.id)
    return job, False


# ── RQ 投递 ─────────────────────────────────────────────────────


def _push_interview_job(job_id: str) -> bool:
    """把 DB 里 queued 的任务投到 RQ。返回是否成功入队（失败只留日志）。"""
    db = SessionLocal()
    try:
        job = db.query(InterviewPlanJob).filter(InterviewPlanJob.id == job_id).first()
        if job is None or job.status != "queued":
            return False
        job_user_id = int(job.user_id)
        rq_job_id = f"ivplan-{job.id}-{uuid.uuid4().hex[:10]}"
    finally:
        db.close()

    try:
        interview_plan_queue().enqueue(
            "app.services.interview_plan_jobs.run_interview_plan_job",
            args=(job_id,),
            job_id=rq_job_id,
            job_timeout=INTERVIEW_JOB_TIMEOUT_SECONDS,
            result_ttl=INTERVIEW_JOB_RESULT_TTL_SECONDS,
            failure_ttl=INTERVIEW_JOB_FAILURE_TTL_SECONDS,
        )
    except Exception:  # noqa: BLE001
        logger.warning("投递面试任务到 RQ 失败，等待对账补投 job=%s", job_id, exc_info=True)
        _append_job_log(
            job_id,
            job_user_id,
            "warning",
            "enqueue_failed",
            "投递后台队列失败，系统会自动补投；若持续失败可重新提交",
        )
        return False

    db = SessionLocal()
    try:
        db.query(InterviewPlanJob).filter(InterviewPlanJob.id == job_id).update(
            {
                InterviewPlanJob.rq_job_id: rq_job_id,
                InterviewPlanJob.updated_at: datetime.now(),
            },
            synchronize_session=False,
        )
        db.commit()
    except Exception:  # noqa: BLE001
        logger.warning("记录面试任务 rq_job_id 失败 job=%s", job_id, exc_info=True)
        db.rollback()
    finally:
        db.close()
    _append_job_log(
        job_id,
        job_user_id,
        "info",
        "enqueued",
        "任务已进入后台队列，等待 worker 领取",
        {"rqJobId": rq_job_id},
    )
    return True


def _set_job_fields(job_id: str, **fields: Any) -> int:
    """短事务更新任务字段，避免长事务占着连接。"""
    db = SessionLocal()
    try:
        changed = (
            db.query(InterviewPlanJob)
            .filter(InterviewPlanJob.id == job_id)
            .update(fields, synchronize_session=False)
        )
        db.commit()
        return int(changed or 0)
    finally:
        db.close()


# ── worker 执行入口 ─────────────────────────────────────────────


def _archive_result_safe(
    *,
    user_id: int,
    job_id: str,
    kind: str,
    payload: dict[str, Any],
    result: dict[str, Any],
) -> None:
    """自动归档；失败只记警告，不影响任务完成态与缓存写入。"""
    try:
        adb = SessionLocal()
        try:
            archive_from_job_result(
                adb,
                user_id=user_id,
                job_id=job_id,
                kind=kind,
                payload=payload,
                result=result,
            )
        finally:
            adb.close()
    except Exception:  # noqa: BLE001
        logger.warning("自动归档面试资料失败 job=%s kind=%s", job_id, kind, exc_info=True)


def _finish_job_from_cache(
    *,
    job_id: str,
    user_id: int,
    kind: str,
    payload: dict[str, Any],
    attempts: int,
    fingerprint: Any,
    cached_result: dict[str, Any],
    source_job_id: str | None,
    attempt_started: float,
) -> None:
    """worker 阶段命中缓存：归档、落 done、退额度、写日志，全程不调模型。"""
    _archive_result_safe(
        user_id=user_id,
        job_id=job_id,
        kind=kind,
        payload=payload,
        result=cached_result,
    )
    now = datetime.now()
    refund_user_id: int | None = None
    db = SessionLocal()
    try:
        row = (
            db.query(InterviewPlanJob)
            .filter(InterviewPlanJob.id == job_id)
            .with_for_update()
            .first()
        )
        if row is not None:
            row.status = "done"
            row.stage = STAGE_DONE
            row.result = cached_result
            row.error = None
            row.progress_text = None
            row.finished_at = now
            row.updated_at = now
            row.cache_hit = True
            row.reused_from_job_id = source_job_id
            row.input_hash = fingerprint.inputHash
            row.prompt_version = fingerprint.promptVersion
            row.result_version = fingerprint.resultVersion
            if row.quota_used and not row.quota_refunded:
                row.quota_refunded = True
                refund_user_id = int(row.user_id)
            db.commit()
    finally:
        db.close()
    if refund_user_id is not None:
        refund_ai_daily_quota(refund_user_id)

    elapsed = round(time.monotonic() - attempt_started, 1)
    questions = cached_result.get("questions")
    question_count = len(questions) if isinstance(questions, list) else 0
    cached_provider = str(cached_result.get("provider") or "")
    cached_model = str(cached_result.get("model") or "")
    _append_job_log(
        job_id,
        user_id,
        "info",
        "cache_hit",
        f"命中出题缓存，复用任务 {source_job_id or '（历史结果）'} 的结果，跳过联网检索与模型生成",
        {
            "kind": kind,
            "attempt": attempts,
            "sourceJobId": source_job_id,
            "promptVersion": fingerprint.promptVersion,
            "resultVersion": fingerprint.resultVersion,
            "inputHash": fingerprint.inputHash[:16],
            "quotaRefunded": refund_user_id is not None,
        },
    )
    _append_job_log(
        job_id,
        user_id,
        "info",
        "done",
        _cache_done_message(kind, cached_result),
        {
            "kind": kind,
            "attempt": attempts,
            "elapsedSeconds": 0,
            "questionCount": question_count,
            "cached": True,
            "sourceJobId": source_job_id,
            "provider": cached_provider,
            "model": cached_model,
            "quotaRefunded": refund_user_id is not None,
        },
    )
    logger.info(
        "面试任务命中出题缓存 job=%s kind=%s source=%s elapsed=%.1fs",
        job_id,
        kind,
        source_job_id or "-",
        elapsed,
    )


def run_interview_plan_job(job_id: str) -> None:
    """RQ 调用的入口：原子抢单 → 调生成服务 → 写结果/重试/失败退配额。"""
    from app.core.observability import bind_request_id

    bind_request_id(f"ivplan-{job_id}"[:64])

    db = SessionLocal()
    try:
        now = datetime.now()
        # 只有 queued 能被抢；恢复重投 / 对账补投产生重复 RQ job 时，第二条直接跳过。
        claimed = (
            db.query(InterviewPlanJob)
            .filter(
                InterviewPlanJob.id == job_id,
                InterviewPlanJob.status == "queued",
            )
            .update(
                {
                    InterviewPlanJob.status: "running",
                    InterviewPlanJob.stage: STAGE_STARTING,
                    InterviewPlanJob.attempts: func.coalesce(InterviewPlanJob.attempts, 0) + 1,
                    InterviewPlanJob.started_at: now,
                    InterviewPlanJob.finished_at: None,
                    InterviewPlanJob.error: None,
                    InterviewPlanJob.progress_text: None,
                    InterviewPlanJob.updated_at: now,
                },
                synchronize_session=False,
            )
        )
        db.commit()
        if claimed != 1:
            logger.info("面试任务不处于 queued（可能已被其他 worker 抢走），跳过 job=%s", job_id)
            return
        job = db.query(InterviewPlanJob).filter(InterviewPlanJob.id == job_id).first()
        if job is None:
            return
        kind = job.kind
        user_id = int(job.user_id)
        payload = dict(job.payload or {})
        attempts = int(job.attempts or 0)
        runtime_snapshot = interview_generation_cache.load_runtime_settings_snapshot(db)
    finally:
        db.close()

    attempt_started = time.monotonic()
    _append_job_log(
        job_id,
        user_id,
        "info",
        "started",
        f"第 {attempts}/{INTERVIEW_JOB_MAX_ATTEMPTS} 次尝试开始执行"
        f"（{INTERVIEW_JOB_KIND_LABELS.get(kind, kind)}）",
        {"kind": kind, "attempt": attempts, "maxAttempts": INTERVIEW_JOB_MAX_ATTEMPTS,
         "llmProvider": normalize_llm_provider(payload.get("llm_provider")),
         "llmModel": str(payload.get("llm_model") or "").strip()[:120]},
    )

    fingerprint = _safe_generation_fingerprint(
        kind, payload, user_id, runtime=runtime_snapshot
    )
    if fingerprint is not None and interview_generation_cache.cache_enabled():
        try:
            hit, cached_result, source_job_id = interview_generation_cache.lookup(
                kind,
                fingerprint,
                job_id=job_id,
                user_id=user_id,
            )
        except Exception:  # noqa: BLE001 —— 缓存故障按 miss 处理
            hit, cached_result, source_job_id = False, None, None
            logger.warning("读取出题缓存失败 job=%s", job_id, exc_info=True)
        if hit and cached_result:
            _finish_job_from_cache(
                job_id=job_id,
                user_id=user_id,
                kind=kind,
                payload=payload,
                attempts=attempts,
                fingerprint=fingerprint,
                cached_result=cached_result,
                source_job_id=source_job_id,
                attempt_started=attempt_started,
            )
            return

    stream_parts: list[str] = []
    stream_chars = 0
    flushed_chars = 0
    last_flush = 0.0
    last_stage: str | None = None
    first_output_logged = False

    def progress(stage: str) -> None:
        nonlocal last_stage
        fields: dict[str, Any] = {"stage": stage, "updated_at": datetime.now()}
        # 刚进入生成阶段先清空上一轮/上一步的预览，留空等首个 token 到达
        if stage in (STAGE_WEB_SEARCH, STAGE_BANK, STAGE_GENERATING):
            fields["progress_text"] = None
        _set_job_fields(job_id, **fields)
        if stage != last_stage:
            last_stage = stage
            _append_job_log(
                job_id,
                user_id,
                "info",
                "stage",
                f"进入阶段：{STAGE_LABELS.get(stage, stage)}",
                {"stage": stage, "attempt": attempts},
            )

    def on_delta(piece: str) -> None:
        nonlocal stream_chars, flushed_chars, last_flush, first_output_logged
        if not piece:
            return
        if not first_output_logged:
            first_output_logged = True
            _append_job_log(
                job_id,
                user_id,
                "info",
                "first_output",
                "模型已开始流式输出内容",
                {"attempt": attempts},
            )
        stream_parts.append(piece)
        stream_chars += len(piece)
        now_m = time.monotonic()
        if (
            last_flush
            and now_m - last_flush < INTERVIEW_JOB_PROGRESS_FLUSH_SECONDS
            and stream_chars - flushed_chars < INTERVIEW_JOB_PROGRESS_FLUSH_CHARS
        ):
            return
        # 直接在增量回调里写库：worker 是同步进程，延迟 <2s，可接受
        preview = "".join(stream_parts)
        if len(preview) > INTERVIEW_JOB_PROGRESS_MAX_CHARS:
            preview = preview[-INTERVIEW_JOB_PROGRESS_MAX_CHARS:]
        _set_job_fields(job_id, progress_text=preview, updated_at=datetime.now())
        last_flush = now_m
        flushed_chars = stream_chars

    def on_event(event: str, message: str, detail: dict[str, Any] | None = None) -> None:
        """超全学习版分批进度等业务事件落到任务日志表，前端历史日志可直接查看。"""
        _append_job_log(
            job_id,
            user_id,
            "info",
            event,
            message,
            {"attempt": attempts, **(detail or {})},
        )

    requested_provider = normalize_llm_provider(payload.get("llm_provider"))
    try:
        if kind == "jd":
            result = generate_jd(
                company=str(payload.get("company") or ""),
                role=str(payload.get("role") or ""),
                salary=str(payload.get("salary") or ""),
                extra=str(payload.get("extra") or ""),
                llm_provider=requested_provider,
                llm_model=str(payload.get("llm_model") or ""),
                progress=progress,
                on_delta=on_delta,
            )
        elif kind == "plan":
            result = generate_plan(
                company=str(payload.get("company") or ""),
                role=str(payload.get("role") or ""),
                salary=str(payload.get("salary") or ""),
                jd=str(payload.get("jd") or ""),
                resume=str(payload.get("resume") or ""),
                duration_minutes=int(payload.get("duration_minutes") or 60),
                styles=list(payload.get("styles") or []),
                llm_provider=requested_provider,
                llm_model=str(payload.get("llm_model") or ""),
                plan_mode=str(payload.get("plan_mode") or "standard"),
                full_category=str(payload.get("full_category") or ""),
                progress=progress,
                on_delta=on_delta,
                on_event=on_event,
            )
        else:
            raise RuntimeError(f"未知的面试任务类型 kind={kind}")
    except Exception as exc:  # noqa: BLE001 —— 失败要落库、重试或退额度
        _handle_job_failure(job_id, attempts, exc, user_id=user_id)
        return

    now = datetime.now()
    elapsed = round(time.monotonic() - attempt_started, 1)
    result_dict = result if isinstance(result, dict) else {}
    # 先生成资料档案再落 done：前端轮询到 done 后刷新档案列表时一定查得到
    _archive_result_safe(
        user_id=user_id,
        job_id=job_id,
        kind=kind,
        payload=payload,
        result=result_dict,
    )
    done_fields: dict[str, Any] = {
        "status": "done",
        "stage": STAGE_DONE,
        "result": result,
        "error": None,
        "progress_text": None,
        "finished_at": now,
        "updated_at": now,
        "cache_hit": False,
        "reused_from_job_id": None,
    }
    if fingerprint is not None:
        done_fields.update(
            {
                "input_hash": fingerprint.inputHash,
                "prompt_version": fingerprint.promptVersion,
                "result_version": fingerprint.resultVersion,
            }
        )
    _set_job_fields(job_id, **done_fields)
    if fingerprint is not None and result_dict:
        try:
            interview_generation_cache.store(
                kind,
                fingerprint,
                job_id=job_id,
                result=result_dict,
            )
        except Exception:  # noqa: BLE001 —— 缓存写入失败不影响已完成任务
            logger.warning("写入出题缓存失败 job=%s kind=%s", job_id, kind, exc_info=True)
    questions = result_dict.get("questions")
    question_count = len(questions) if isinstance(questions, list) else 0
    title = str(result_dict.get("title") or INTERVIEW_JOB_KIND_LABELS.get(kind, "任务"))
    actual_provider = normalize_llm_provider(result_dict.get("provider"))
    actual_model = str(result_dict.get("model") or "")
    provider_note = provider_display_label(actual_provider)
    if actual_provider != "auto" and actual_model:
        provider_note = f"{provider_note} · {actual_model}"
    done_message = (
        f"生成完成：{title}（共 {question_count} 题，用时 {elapsed:.0f} 秒，{provider_note}）"
        if kind == "plan"
        else f"生成完成：{title}（用时 {elapsed:.0f} 秒，{provider_note}）"
    )
    _append_job_log(
        job_id,
        user_id,
        "info",
        "done",
        done_message,
        {
            "kind": kind,
            "attempt": attempts,
            "elapsedSeconds": elapsed,
            "questionCount": question_count,
            "cached": False,
            "llmProvider": requested_provider,
            "provider": actual_provider,
            "model": actual_model,
            "promptVersion": fingerprint.promptVersion if fingerprint else None,
            "resultVersion": fingerprint.resultVersion if fingerprint else None,
        },
    )
    logger.info("面试任务完成 job=%s kind=%s attempts=%s", job_id, kind, attempts)


def _handle_job_failure(
    job_id: str,
    attempts: int,
    exc: Exception,
    *,
    user_id: int | None = None,
) -> None:
    message = (str(exc) or exc.__class__.__name__)[:2000]
    if attempts < INTERVIEW_JOB_MAX_ATTEMPTS:
        logger.warning(
            "面试任务第 %s/%s 次尝试失败，重新排队 job=%s err=%s",
            attempts,
            INTERVIEW_JOB_MAX_ATTEMPTS,
            job_id,
            message,
        )
        if user_id is not None:
            _append_job_log(
                job_id,
                user_id,
                "warning",
                "retry",
                f"第 {attempts}/{INTERVIEW_JOB_MAX_ATTEMPTS} 次尝试失败，已重新排队重试：{message[:240]}",
                {
                    "attempt": attempts,
                    "maxAttempts": INTERVIEW_JOB_MAX_ATTEMPTS,
                    "error": message[:1000],
                },
            )
        changed = _set_job_fields(
            job_id,
            status="queued",
            stage=STAGE_RETRY_WAIT,
            error=message,
            progress_text=None,
            finished_at=None,
            rq_job_id=None,
            updated_at=datetime.now(),
        )
        if changed:
            _push_interview_job(job_id)
        return

    logger.error(
        "面试任务失败已达上限 job=%s attempts=%s err=%s",
        job_id,
        attempts,
        message,
    )
    _fail_job_and_refund(job_id, message)


def _fail_job_and_refund(job_id: str, message: str) -> None:
    """把任务置 failed，并保证配额最多退一次，同时落一条失败日志。"""
    db = SessionLocal()
    refund_user_id: int | None = None
    log_user_id: int | None = None
    log_attempts = 0
    was_already_failed = False
    log_refunded = False
    log_message = (str(message or "") or "未知错误")[:2000]
    try:
        job = (
            db.query(InterviewPlanJob)
            .filter(InterviewPlanJob.id == job_id)
            .with_for_update()
            .first()
        )
        if job is None or job.status == "done":
            return
        was_already_failed = job.status == "failed"
        log_user_id = int(job.user_id)
        log_attempts = int(job.attempts or 0)
        now = datetime.now()
        job.status = "failed"
        job.stage = STAGE_FAILED
        job.error = message
        job.progress_text = None
        job.finished_at = now
        job.updated_at = now
        if job.quota_used and not job.quota_refunded:
            job.quota_refunded = True
            refund_user_id = int(job.user_id)
            log_refunded = True
        db.commit()
    finally:
        db.close()
    if refund_user_id is not None:
        refund_ai_daily_quota(refund_user_id)
    if log_user_id is not None and not was_already_failed:
        refund_note = "，本次 AI 额度已退还" if log_refunded else ""
        _append_job_log(
            job_id,
            log_user_id,
            "error",
            "failed",
            f"生成失败（共尝试 {log_attempts} 次）{refund_note}：{log_message[:300]}",
            {
                "attempt": log_attempts,
                "maxAttempts": INTERVIEW_JOB_MAX_ATTEMPTS,
                "error": log_message[:1000],
                "quotaRefunded": bool(log_refunded),
            },
        )


# ── 启动恢复与运行期对账 ────────────────────────────────────────


def _acquire_recovery_lock() -> str | None:
    try:
        token = f"{os.getpid()}:{uuid.uuid4().hex}"
        ok = get_redis_connection().set(
            _RECOVERY_LOCK_KEY, token, nx=True, ex=_RECOVERY_LOCK_TTL_SECONDS
        )
        return token if ok else None
    except Exception:  # noqa: BLE001
        logger.warning("面试任务恢复锁获取失败，跳过本轮恢复", exc_info=True)
        return None


def _release_recovery_lock(token: str) -> None:
    try:
        conn = get_redis_connection()
        if conn.get(_RECOVERY_LOCK_KEY) == token.encode():
            conn.delete(_RECOVERY_LOCK_KEY)
    except Exception:  # noqa: BLE001
        logger.warning("释放面试任务恢复锁失败，等待 TTL 自动过期", exc_info=True)


def requeue_stale_interview_jobs() -> dict[str, int]:
    """worker 启动时调用：把 DB 里 queued/running 的面试任务重新投递。

    running → queued（上一个 worker 进程崩了，RQ 里那个 job 不会再有结果）；
    重试次数已用尽的直接标 failed 并退配额；
    queued 的重新投递（Redis 可能被清空 / 之前投递失败）。
    """
    token = _acquire_recovery_lock()
    if token is None:
        return {"skipped": 1, "requeued": 0, "failed": 0}

    requeued_ids: list[str] = []
    refund_user_ids: list[int] = []
    log_events: list[tuple[str, int, str, str, str, dict[str, Any]]] = []
    db = SessionLocal()
    try:
        jobs = (
            db.query(InterviewPlanJob)
            .filter(InterviewPlanJob.status.in_(("queued", "running")))
            .order_by(InterviewPlanJob.created_at.asc())
            .all()
        )
        now = datetime.now()
        for job in jobs:
            was_running = job.status == "running"
            if was_running:
                job.status = "queued"
                job.stage = STAGE_QUEUED
                job.started_at = None
                job.rq_job_id = None
                job.updated_at = now
            attempts = int(job.attempts or 0)
            if attempts >= INTERVIEW_JOB_MAX_ATTEMPTS:
                job.status = "failed"
                job.stage = STAGE_FAILED
                job.error = job.error or "任务重试次数已用尽"
                job.finished_at = now
                refunded = False
                if job.quota_used and not job.quota_refunded:
                    job.quota_refunded = True
                    refunded = True
                    refund_user_ids.append(int(job.user_id))
                log_events.append(
                    (
                        job.id,
                        int(job.user_id),
                        "error",
                        "failed",
                        "任务重试次数已用尽，已标记失败"
                        + ("并退还本次 AI 额度" if refunded else ""),
                        {"attempt": attempts, "quotaRefunded": refunded, "source": "startup_recovery"},
                    )
                )
            else:
                requeued_ids.append(job.id)
                if was_running:
                    log_events.append(
                        (
                            job.id,
                            int(job.user_id),
                            "warning",
                            "recovered",
                            "检测到上次 worker 中断，任务已重置并重新排队",
                            {"attempt": attempts, "source": "startup_recovery"},
                        )
                    )
                else:
                    log_events.append(
                        (
                            job.id,
                            int(job.user_id),
                            "info",
                            "recovered",
                            "启动恢复：重新投递仍在排队中的任务",
                            {"attempt": attempts, "source": "startup_recovery"},
                        )
                    )
        db.commit()
    finally:
        db.close()
        _release_recovery_lock(token)

    for user_id in refund_user_ids:
        refund_ai_daily_quota(user_id)
    for job_id in requeued_ids:
        _push_interview_job(job_id)
    for job_id, user_id, level, event, message, detail in log_events:
        _append_job_log(job_id, user_id, level, event, message, detail)

    if requeued_ids or refund_user_ids:
        logger.info(
            "面试任务恢复：重新投递 %d 个，超重试上限置失败 %d 个",
            len(requeued_ids),
            len(refund_user_ids),
        )
    return {"skipped": 0, "requeued": len(requeued_ids), "failed": len(refund_user_ids)}


def reconcile_interview_plan_jobs(limit: int = 50) -> dict[str, int]:
    """运行期校对：DB 说 queued/running、但 RQ 里已没有活着的 job 时补投。

    和 background_tasks.reconcile_background_tasks 同一套思路：
    - RQ job 仍是 QUEUED/STARTED → 不动；
    - RQ 里查不到 / 已结束且 DB 仍是 running → 视为孤儿，重置回 queued 重新投递；
    - 重试次数已用尽 → 标 failed 并退配额。
    """
    from rq.job import JobStatus

    queue = interview_plan_queue()
    now = datetime.now()
    db = SessionLocal()
    checked = 0
    requeued = 0
    alive = 0
    failed = 0
    refund_user_ids: list[int] = []
    log_events: list[tuple[str, int, str, str, str, dict[str, Any]]] = []
    try:
        candidates = (
            db.query(InterviewPlanJob)
            .filter(InterviewPlanJob.status.in_(("queued", "running")))
            .order_by(InterviewPlanJob.created_at.asc())
            .limit(limit)
            .all()
        )
        for job in candidates:
            checked += 1
            job_id = job.id
            job_user_id = int(job.user_id)
            attempts = int(job.attempts or 0)
            # 刚入队/刚重排的给正常投递流程一点时间，避免自己和自己抢。
            touched = job.updated_at or job.created_at
            if (
                job.status == "queued"
                and touched is not None
                and (now - touched).total_seconds() < 30
            ):
                continue

            if job.rq_job_id:
                try:
                    rq_job = queue.fetch_job(job.rq_job_id)
                    status = rq_job.get_status() if rq_job is not None else None
                    if status in (JobStatus.QUEUED, JobStatus.STARTED):
                        alive += 1
                        continue
                except Exception:  # noqa: BLE001 —— Redis 抖动时别误判成孤儿
                    alive += 1
                    logger.warning("查询 RQ 面试任务状态失败 job=%s", job_id, exc_info=True)
                    continue

            if attempts >= INTERVIEW_JOB_MAX_ATTEMPTS:
                job.status = "failed"
                job.stage = STAGE_FAILED
                job.error = job.error or "任务重试次数已用尽"
                job.finished_at = now
                job.updated_at = now
                refunded = False
                if job.quota_used and not job.quota_refunded:
                    job.quota_refunded = True
                    refunded = True
                    refund_user_ids.append(job_user_id)
                db.commit()
                failed += 1
                log_events.append(
                    (
                        job_id,
                        job_user_id,
                        "error",
                        "failed",
                        "运行期校对判定任务重试次数已用尽，已标记失败"
                        + ("并退还本次 AI 额度" if refunded else ""),
                        {"attempt": attempts, "quotaRefunded": refunded, "source": "reconcile"},
                    )
                )
                continue

            was_running = job.status == "running"
            if was_running:
                job.status = "queued"
                job.stage = STAGE_QUEUED
                job.started_at = None
            job.rq_job_id = None
            job.updated_at = now
            db.commit()
            _push_interview_job(job_id)
            requeued += 1
            log_events.append(
                (
                    job_id,
                    job_user_id,
                    "warning",
                    "recovered",
                    "运行期校对发现队列中没有活跃任务，已重新投递"
                    + ("（上次运行中断）" if was_running else ""),
                    {"attempt": attempts, "source": "reconcile"},
                )
            )
    finally:
        db.close()

    for user_id in refund_user_ids:
        refund_ai_daily_quota(user_id)
    for job_id, user_id, level, event, message, detail in log_events:
        _append_job_log(job_id, user_id, level, event, message, detail)
    if requeued or failed:
        logger.warning(
            "面试任务校对：检查 %d，补投 %d，仍在跑 %d，置失败 %d",
            checked,
            requeued,
            alive,
            failed,
        )
    return {
        "checked": checked,
        "requeued": requeued,
        "alive": alive,
        "failed": failed,
    }