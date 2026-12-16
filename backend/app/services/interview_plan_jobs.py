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

from app.database import SessionLocal
from app.models import InterviewPlanJob
from app.services.interview_plan import generate_jd, generate_plan
from app.services.quota import (
    ai_daily_quota_for,
    quota_exceeded_detail,
    refund_ai_daily_quota,
)
from app.services.rq_client import get_redis_connection, interview_plan_queue

logger = logging.getLogger(__name__)

INTERVIEW_JOB_KINDS = ("plan", "jd")
INTERVIEW_JOB_KIND_LABELS = {"plan": "模拟面试计划", "jd": "面试 JD 生成"}

# 单次尝试最多重试 2 次（含首次）。本地计划单次预算已到 930s，
# 再多重试会让用户干等半小时，且每次失败都要重新检索、重新生成。
INTERVIEW_JOB_MAX_ATTEMPTS = 2
# RQ 单次尝试超时：必须盖住本地计划 930s budget + 联网检索 + 入库余量。
INTERVIEW_JOB_TIMEOUT_SECONDS = 40 * 60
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

_RECOVERY_LOCK_KEY = "ivplan:recovery:lock"
_RECOVERY_LOCK_TTL_SECONDS = 120


class InterviewJobQuotaError(Exception):
    """每日 AI 额度已用完（路由层转成 HTTP 429）。"""


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def job_to_dict(job: InterviewPlanJob) -> dict[str, Any]:
    """把 ORM 任务转成前端轮询用的结构；result 里合并提交时扣的配额快照。"""
    result: dict[str, Any] | None = None
    if isinstance(job.result, dict):
        result = dict(job.result)
        if job.quota_used is not None:
            result["quota"] = {
                "used": int(job.quota_used),
                "limit": int(job.quota_limit or 0),
            }
    return {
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
        "result": result,
    }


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


def submit_interview_job(
    db: Session,
    *,
    user: Any,
    kind: str,
    payload: dict[str, Any],
) -> tuple[InterviewPlanJob, bool]:
    """提交一个面试任务，返回 (job, deduped)。

    - 同用户同 kind 已有 queued/running：直接返回旧任务，不扣额度；
    - 否则扣一次每日 AI 额度、落库 queued、投递 RQ；
    - 数据库部分唯一索引兜底并发重复提交，冲突时退额度并返回已有任务。
    """
    if kind not in INTERVIEW_JOB_KINDS:
        raise ValueError(f"未知的面试任务类型: {kind}")
    user_id = int(user.id)

    existing = active_job_for_user(db, user_id, kind)
    if existing is not None:
        return existing, True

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
        payload = dict(job.payload or {})
        attempts = int(job.attempts or 0)
    finally:
        db.close()

    stream_parts: list[str] = []
    stream_chars = 0
    flushed_chars = 0
    last_flush = 0.0

    def progress(stage: str) -> None:
        fields: dict[str, Any] = {"stage": stage, "updated_at": datetime.now()}
        # 刚进入生成阶段先清空上一轮/上一步的预览，留空等首个 token 到达
        if stage in (STAGE_WEB_SEARCH, STAGE_BANK, STAGE_GENERATING):
            fields["progress_text"] = None
        _set_job_fields(job_id, **fields)

    def on_delta(piece: str) -> None:
        nonlocal stream_chars, flushed_chars, last_flush
        if not piece:
            return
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

    try:
        if kind == "jd":
            result = generate_jd(
                company=str(payload.get("company") or ""),
                role=str(payload.get("role") or ""),
                salary=str(payload.get("salary") or ""),
                extra=str(payload.get("extra") or ""),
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
                progress=progress,
                on_delta=on_delta,
            )
        else:
            raise RuntimeError(f"未知的面试任务类型 kind={kind}")
    except Exception as exc:  # noqa: BLE001 —— 失败要落库、重试或退额度
        _handle_job_failure(job_id, attempts, exc)
        return

    now = datetime.now()
    _set_job_fields(
        job_id,
        status="done",
        stage=STAGE_DONE,
        result=result,
        error=None,
        progress_text=None,
        finished_at=now,
        updated_at=now,
    )
    logger.info("面试任务完成 job=%s kind=%s attempts=%s", job_id, kind, attempts)


def _handle_job_failure(job_id: str, attempts: int, exc: Exception) -> None:
    message = (str(exc) or exc.__class__.__name__)[:2000]
    if attempts < INTERVIEW_JOB_MAX_ATTEMPTS:
        logger.warning(
            "面试任务第 %s/%s 次尝试失败，重新排队 job=%s err=%s",
            attempts,
            INTERVIEW_JOB_MAX_ATTEMPTS,
            job_id,
            message,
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
    """把任务置 failed，并保证配额最多退一次。"""
    db = SessionLocal()
    refund_user_id: int | None = None
    try:
        job = (
            db.query(InterviewPlanJob)
            .filter(InterviewPlanJob.id == job_id)
            .with_for_update()
            .first()
        )
        if job is None or job.status == "done":
            return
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
        db.commit()
    finally:
        db.close()
    if refund_user_id is not None:
        refund_ai_daily_quota(refund_user_id)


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
            if job.status == "running":
                job.status = "queued"
                job.stage = STAGE_QUEUED
                job.started_at = None
                job.rq_job_id = None
                job.updated_at = now
            if int(job.attempts or 0) >= INTERVIEW_JOB_MAX_ATTEMPTS:
                job.status = "failed"
                job.stage = STAGE_FAILED
                job.error = job.error or "任务重试次数已用尽"
                job.finished_at = now
                if job.quota_used and not job.quota_refunded:
                    job.quota_refunded = True
                    refund_user_ids.append(int(job.user_id))
            else:
                requeued_ids.append(job.id)
        db.commit()
    finally:
        db.close()
        _release_recovery_lock(token)

    for user_id in refund_user_ids:
        refund_ai_daily_quota(user_id)
    for job_id in requeued_ids:
        _push_interview_job(job_id)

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
                    logger.warning("查询 RQ 面试任务状态失败 job=%s", job.id, exc_info=True)
                    continue

            if int(job.attempts or 0) >= INTERVIEW_JOB_MAX_ATTEMPTS:
                job.status = "failed"
                job.stage = STAGE_FAILED
                job.error = job.error or "任务重试次数已用尽"
                job.finished_at = now
                job.updated_at = now
                if job.quota_used and not job.quota_refunded:
                    job.quota_refunded = True
                    refund_user_ids.append(int(job.user_id))
                db.commit()
                failed += 1
                continue

            if job.status == "running":
                job.status = "queued"
                job.stage = STAGE_QUEUED
                job.started_at = None
            job.rq_job_id = None
            job.updated_at = now
            db.commit()
            _push_interview_job(job.id)
            requeued += 1
    finally:
        db.close()

    for user_id in refund_user_ids:
        refund_ai_daily_quota(user_id)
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