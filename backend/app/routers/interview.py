"""面试题库后端：AI 评估、练习记录、题目学习状态。

题库数据本身留在前端静态 JSON（版本随代码走，便于面试前直接改题）。
这里只做三件需要服务端的事：
1. 调 LLM 评估答案（外部/本地两条通道 + 每日额度）
2. 把每次作答落库，支撑错题本、能力雷达、面试 Agent 的长期记忆
3. 收藏 / 掌握 / 自评状态跨设备同步

安全边界：
- 所有接口都要登录，评估接口额外限流 + 每日额度，避免连点把模型额度打爆。
- 评分是辅助，不是裁决；前端会同时展示参考答案和 rubric，不把分数当唯一标准。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import InterviewAttempt, InterviewCardState, InterviewQuestionReport, User
from app.services import interview_custom_questions, interview_library
from app.services.api_cache import cached_api, invalidate_api_cache
from app.services.interview_ai import InterviewAIError, evaluate_answer
from app.services.interview_archives import (
    InterviewArchiveNotFoundError,
    InterviewArchiveValidationError,
    archive_item,
    create_archive,
    delete_archive_for_user,
    get_archive_for_user,
    list_archives_for_user,
)
from app.services.interview_plan_jobs import (
    InterviewJobActiveError,
    InterviewJobNotFoundError,
    InterviewJobQuotaError,
    delete_job_for_user,
    get_job_for_user,
    job_history_item,
    job_log_to_dict,
    job_to_dict,
    latest_job_for_user,
    list_job_logs_for_user,
    list_jobs_for_user,
    submit_interview_job,
)
from app.services.interview_schedules import (
    InterviewScheduleError,
    InterviewScheduleNotFoundError,
    create_schedule,
    delete_schedule,
    get_schedule,
    list_schedules,
    sync_calendar,
    update_schedule,
    upsert_review,
)
from app.services.resume_parser import (
    MAX_RESUME_UPLOAD_BYTES,
    ResumeParseError,
    parse_resume_upload,
)
from app.services.interview_kb_compare import (
    KBCompareError,
    baseline_payload,
    compare_kb,
)
from app.services.quota import ai_daily_quota_for, quota_exceeded_detail
from app.services.rate_limit import ai_daily_limiter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/interview", tags=["interview"])


class EvaluateIn(BaseModel):
    question_id: str = Field(min_length=1, max_length=80)
    question: str = Field(min_length=5, max_length=2_000)
    reference: str = Field(default="", max_length=6_000)
    answer: str = Field(min_length=8, max_length=12_000)
    qtype: str = Field(default="concept", max_length=30)
    difficulty: str = Field(default="中档", max_length=20)
    title: str = Field(default="", max_length=240)
    group_key: str = Field(default="", max_length=40)
    project_context: str = Field(default="", max_length=4_000)


class KBCompareIn(BaseModel):
    profile: str = Field(min_length=20, max_length=12_000)


class GenerateJDIn(BaseModel):
    company: str = Field(default="", max_length=80)
    role: str = Field(min_length=2, max_length=80)
    salary: str = Field(default="", max_length=40)
    extra: str = Field(default="", max_length=500)
    llm_provider: Literal["auto", "local", "external"] = "auto"
    llm_model: str = Field(default="", max_length=120)


class GeneratePlanIn(BaseModel):
    company: str = Field(default="", max_length=80)
    role: str = Field(min_length=2, max_length=80)
    salary: str = Field(default="", max_length=40)
    jd: str = Field(min_length=20, max_length=8_000)
    resume: str = Field(min_length=20, max_length=12_000)
    duration_minutes: int = Field(default=60, ge=20, le=180)
    styles: list[str] = Field(default_factory=list)
    llm_provider: Literal["auto", "local", "external"] = "auto"
    llm_model: str = Field(default="", max_length=120)
    plan_mode: Literal["standard", "full"] = "standard"
    full_category: str = Field(default="", max_length=40)


class InterviewArchiveCreateIn(BaseModel):
    """手动保存一份面试资料档案（JD / 生成题库 / 候选人简历）。"""

    kind: Literal["jd", "bank", "resume"]
    title: str = Field(default="", max_length=200)
    company: str = Field(default="", max_length=120)
    role: str = Field(default="", max_length=120)
    salary: str = Field(default="", max_length=60)
    jd: str | None = Field(default=None, max_length=8_000)
    extra: str = Field(default="", max_length=500)
    resume: str | None = Field(default=None, max_length=12_000)
    fileName: str = Field(default="", max_length=240)
    plan: dict[str, Any] | None = None


class ProgressIn(BaseModel):
    question_id: str = Field(min_length=1, max_length=80)
    starred: bool | None = None
    mastered: bool | None = None
    confidence: int | None = Field(default=None, ge=0, le=2)


class QuestionReportIn(BaseModel):
    question_id: str = Field(min_length=1, max_length=80)
    reason: str = Field(min_length=1, max_length=30)
    detail: str = Field(default="", max_length=1200)


class InterviewScheduleCreateIn(BaseModel):
    """新建面试安排。scheduled_at 接受 ISO 时间字符串，服务层统一转本地 naive。"""

    company: str = Field(min_length=1, max_length=120)
    role: str = Field(min_length=1, max_length=120)
    salary: str = Field(default="", max_length=60)
    jd_text: str = Field(default="", max_length=12_000)
    jd_job_id: str | None = Field(default=None, max_length=80)
    round_type: Literal["first", "second", "third", "hr", "final", "other"] = "first"
    round_note: str = Field(default="", max_length=80)
    has_senior_leader: bool = False
    has_boss: bool = False
    interviewer_names: str = Field(default="", max_length=240)
    meeting_mode: Literal["video", "onsite", "phone"] = "video"
    location: str = Field(default="", max_length=300)
    scheduled_at: datetime
    duration_minutes: int = Field(default=60, ge=15, le=480)
    notes: str = Field(default="", max_length=4000)


class InterviewScheduleUpdateIn(BaseModel):
    company: str | None = Field(default=None, min_length=1, max_length=120)
    role: str | None = Field(default=None, min_length=1, max_length=120)
    salary: str | None = Field(default=None, max_length=60)
    jd_text: str | None = Field(default=None, max_length=12_000)
    jd_job_id: str | None = Field(default=None, max_length=80)
    round_type: Literal["first", "second", "third", "hr", "final", "other"] | None = None
    round_note: str | None = Field(default=None, max_length=80)
    has_senior_leader: bool | None = None
    has_boss: bool | None = None
    interviewer_names: str | None = Field(default=None, max_length=240)
    meeting_mode: Literal["video", "onsite", "phone"] | None = None
    location: str | None = Field(default=None, max_length=300)
    scheduled_at: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=15, le=480)
    status: Literal["scheduled", "completed", "cancelled"] | None = None
    notes: str | None = Field(default=None, max_length=4000)


class InterviewReviewIn(BaseModel):
    result: Literal["passed", "rejected", "pending", "withdrawn"] = "pending"
    overall_rating: int | None = Field(default=None, ge=1, le=5)
    difficulty_rating: int | None = Field(default=None, ge=1, le=5)
    questions_asked: str = Field(default="", max_length=8000)
    went_well: str = Field(default="", max_length=4000)
    went_poorly: str = Field(default="", max_length=4000)
    interviewer_feedback: str = Field(default="", max_length=4000)
    next_actions: str = Field(default="", max_length=4000)
    follow_up_at: datetime | None = None


# ambiguous：题干离开原书/项目背景后指代不清，放到模拟面试提问环境里看不懂在问什么。
_REPORT_REASONS = {"stem", "ambiguous", "answer", "rubric", "classification", "typo", "other"}


def _report_dict(row: InterviewQuestionReport) -> dict:
    return {
        "id": row.id,
        "questionId": row.question_id,
        "questionTitle": row.question_title,
        "reason": row.reason,
        "detail": row.detail or "",
        "status": row.status,
        "createdAt": row.created_at.isoformat() if row.created_at else None,
        "resolvedAt": row.resolved_at.isoformat() if row.resolved_at else None,
    }


class CustomQuestionCreateIn(BaseModel):
    """把模拟面试计划里的生成题加入个人题库。"""

    question: str = Field(min_length=5, max_length=4000)
    title: str = Field(default="", max_length=200)
    type: str = Field(default="", max_length=40)
    difficulty: str = Field(default="", max_length=20)
    referenceAnswer: str = Field(default="", max_length=8000)
    answerOutline: list[str] = Field(default_factory=list, max_length=8)
    assess: list[str] = Field(default_factory=list, max_length=6)
    followUps: list[str] = Field(default_factory=list, max_length=6)
    tags: list[str] = Field(default_factory=list, max_length=8)
    why: str = Field(default="", max_length=500)
    company: str = Field(default="", max_length=120)
    role: str = Field(default="", max_length=120)
    planTitle: str = Field(default="", max_length=200)
    sourceJobId: str = Field(default="", max_length=64)


@router.get("/library")
def interview_library_meta(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """题库/知识库元信息：首屏只取计数和分组，不再把整包 JSON 塞进 JS。"""
    extra = interview_custom_questions.list_user_questions(db, user.id)
    return interview_library.library_meta(extra_questions=extra)


@router.get("/questions")
def list_interview_questions(
    q: str = Query(default="", max_length=120),
    group: str = Query(default="", max_length=40),
    qtype: str = Query(default="", max_length=40),
    source: str = Query(default="", max_length=40),
    track: str = Query(default="", max_length=20),
    project: str = Query(default="", max_length=40),
    offset: int = Query(default=0, ge=0, le=10000),
    limit: int = Query(default=60, ge=1, le=1200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """分页题目摘要；参考答案只在详情接口返回。新题收藏排在静态题库之前。"""
    extra = interview_custom_questions.list_user_questions(db, user.id)
    return interview_library.list_question_summaries(
        query=q,
        group=group,
        qtype=qtype,
        source=source,
        track=track,
        project=project,
        offset=offset,
        limit=limit,
        extra_questions=extra,
    )


@router.post("/questions")
def add_interview_question(
    payload: CustomQuestionCreateIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """把生成题加入当前用户的题库新题区；重复题干幂等返回已有题。"""
    try:
        item, created = interview_custom_questions.create_user_question(
            db,
            user_id=user.id,
            question=payload.question,
            title=payload.title,
            qtype=payload.type,
            difficulty=payload.difficulty,
            reference_answer=payload.referenceAnswer,
            answer_outline=payload.answerOutline,
            assess=payload.assess,
            follow_ups=payload.followUps,
            tags=payload.tags,
            why=payload.why,
            company=payload.company,
            role=payload.role,
            plan_title=payload.planTitle,
            source_job_id=payload.sourceJobId,
        )
    except interview_custom_questions.CustomQuestionValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"created": created, "item": item}


@router.get("/questions/random")
def random_interview_question(
    track: str = Query(default="", max_length=20),
    project: str = Query(default="", max_length=40),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    extra = interview_custom_questions.list_user_questions(db, user.id)
    question = interview_library.random_question(
        track=track,
        project=project,
        extra_questions=extra,
    )
    if question is None:
        raise HTTPException(status_code=404, detail="题库为空")
    return question


@router.get("/questions/{question_id}")
def get_interview_question(
    question_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    extra = interview_custom_questions.list_user_questions(db, user.id)
    question = interview_library.question_detail(question_id, extra_questions=extra)
    if question is None:
        raise HTTPException(status_code=404, detail="题目不存在")
    return question


@router.get("/knowledge")
def list_interview_knowledge(user: User = Depends(get_current_user)):
    return interview_library.list_knowledge_summaries()


@router.get("/knowledge/{article_id}")
def get_interview_knowledge(
    article_id: str,
    user: User = Depends(get_current_user),
):
    article = interview_library.knowledge_detail(article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="知识库文章不存在")
    return article


@router.get("/search")
def search_interview_library(
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=8, ge=1, le=20),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    extra = interview_custom_questions.list_user_questions(db, user.id)
    return interview_library.search_library(q, limit=limit, extra_questions=extra)


def _get_state(db: Session, user_id: int, question_id: str) -> InterviewCardState | None:
    return (
        db.query(InterviewCardState)
        .filter(
            InterviewCardState.user_id == user_id,
            InterviewCardState.question_id == question_id,
        )
        .first()
    )


def _ensure_state(db: Session, user_id: int, question_id: str) -> InterviewCardState:
    state = _get_state(db, user_id, question_id)
    if state is None:
        state = InterviewCardState(user_id=user_id, question_id=question_id)
        db.add(state)
        db.flush()
    return state


def _state_dict(state: InterviewCardState) -> dict:
    return {
        "questionId": state.question_id,
        "starred": bool(state.starred),
        "mastered": bool(state.mastered),
        "confidence": int(state.confidence or 0),
        "lastScore": state.last_score,
        "practiceCount": int(state.practice_count or 0),
        "lastPracticedAt": state.last_practiced_at.isoformat() if state.last_practiced_at else None,
    }


@router.post("/evaluate")
@invalidate_api_cache("interview_progress")
def evaluate(
    payload: EvaluateIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """评估一次作答。同步返回，超时由前端控制；失败不扣额度。"""
    allowed, _ = ai_daily_limiter.hit(f"user:{user.id}")
    if not allowed:
        raise HTTPException(status_code=429, detail="评估请求太频繁，缓一分钟再试")

    quota = ai_daily_quota_for(user.role)
    ok, used, limit = quota.consume(user.id)
    if not ok:
        raise HTTPException(
            status_code=429,
            detail=quota_exceeded_detail(used, limit, "面试 AI 评估"),
        )

    try:
        result = evaluate_answer(
            question=payload.question,
            reference=payload.reference,
            answer=payload.answer,
            qtype=payload.qtype,
            difficulty=payload.difficulty,
            project_context=payload.project_context,
        )
    except InterviewAIError as exc:
        quota.refund(user.id)
        logger.warning("面试评估失败 user=%s question=%s: %s", user.id, payload.question_id, exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 —— 未预期错误也要退额度
        quota.refund(user.id)
        logger.exception("面试评估异常 user=%s question=%s", user.id, payload.question_id)
        raise HTTPException(status_code=502, detail="AI 评估服务异常，请稍后重试") from exc

    attempt = InterviewAttempt(
        user_id=user.id,
        question_id=payload.question_id,
        group_key=payload.group_key or None,
        question_title=(payload.title or payload.question)[:240],
        mode="evaluate",
        answer=payload.answer,
        score=int(result["score"]),
        verdict=result["verdict"],
        feedback={
            "dimensions": result["dimensions"],
            "strengths": result["strengths"],
            "gaps": result["gaps"],
            "rewrite": result["rewrite"],
            "followUps": result["followUps"],
        },
        provider=result.get("provider"),
        model=result.get("model"),
        latency_ms=result.get("latencyMs"),
    )
    db.add(attempt)

    state = _ensure_state(db, user.id, payload.question_id)
    state.last_score = int(result["score"])
    state.practice_count = int(state.practice_count or 0) + 1
    state.last_practiced_at = datetime.now()
    if result["verdict"] == "pass" and int(result["score"]) >= 80:
        # 只做「及格线以上自动标记」的弱收口；用户仍可手动改回未掌握。
        state.mastered = True
        state.confidence = max(int(state.confidence or 0), 2)

    db.commit()
    db.refresh(attempt)
    return {
        "attemptId": attempt.id,
        "score": result["score"],
        "verdict": result["verdict"],
        "dimensions": result["dimensions"],
        "strengths": result["strengths"],
        "gaps": result["gaps"],
        "rewrite": result["rewrite"],
        "followUps": result["followUps"],
        "provider": result.get("provider"),
        "model": result.get("model"),
        "latencyMs": result.get("latencyMs"),
        "state": _state_dict(state),
        "quota": {"used": used, "limit": limit},
    }


@router.post("/resume/parse")
async def parse_interview_resume(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    """把上传的简历（MD / TXT / DOCX / PDF）解析成可编辑文本，不落盘、不耗 AI 额度。"""
    del user  # 只用于登录鉴权；文件内容不持久化
    data = await file.read(MAX_RESUME_UPLOAD_BYTES + 1)
    await file.close()
    if len(data) > MAX_RESUME_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="简历文件超过 5MB，请压缩或精简后再上传")
    try:
        return parse_resume_upload(file.filename or "", data)
    except ResumeParseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _submit_interview_job_or_raise(
    db: Session,
    *,
    user: User,
    kind: str,
    payload: dict,
) -> dict:
    """提交面试后台任务；把额度不足转 429、建任务异常转 503。

    真正耗时的 LLM 生成在 interview-worker 里跑，这里只负责扣额度、落库、
    投递 RQ 并立刻返回 job。刷新/关闭页面后前端可按用户查回任务进度与结果。
    """
    try:
        job, deduped = submit_interview_job(db, user=user, kind=kind, payload=payload)
    except InterviewJobQuotaError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("创建面试后台任务失败 user=%s kind=%s", user.id, kind)
        raise HTTPException(status_code=503, detail="后台任务队列暂时不可用，请稍后重试") from exc
    body = job_to_dict(job)
    body["deduped"] = deduped
    return body


@router.post("/plan/jd", status_code=202)
def generate_interview_jd(
    payload: GenerateJDIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """提交 JD 生成任务：先入队，再由 interview-worker 联网检索 + 调 LLM。"""
    allowed, _ = ai_daily_limiter.hit(f"user:{user.id}")
    if not allowed:
        raise HTTPException(status_code=429, detail="请求太频繁，缓一分钟再试")
    return _submit_interview_job_or_raise(
        db,
        user=user,
        kind="jd",
        payload={
            "company": payload.company,
            "role": payload.role,
            "salary": payload.salary,
            "extra": payload.extra,
            "llm_provider": payload.llm_provider,
            "llm_model": (payload.llm_model or "").strip(),
        },
    )


@router.post("/plan/generate", status_code=202)
def generate_interview_plan_endpoint(
    payload: GeneratePlanIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """提交模拟面试计划任务：返回 job，耗时的联网检索 + LLM 排题在后台 worker 跑。"""
    allowed, _ = ai_daily_limiter.hit(f"user:{user.id}")
    if not allowed:
        raise HTTPException(status_code=429, detail="请求太频繁，缓一分钟再试")
    return _submit_interview_job_or_raise(
        db,
        user=user,
        kind="plan",
        payload={
            "company": payload.company,
            "role": payload.role,
            "salary": payload.salary,
            "jd": payload.jd,
            "resume": payload.resume,
            "duration_minutes": payload.duration_minutes,
            "styles": list(payload.styles),
            "llm_provider": payload.llm_provider,
            "llm_model": (payload.llm_model or "").strip(),
            "plan_mode": payload.plan_mode,
            "full_category": (payload.full_category or "").strip(),
        },
    )


@router.get("/plan/jobs")
def list_interview_jobs(
    kind: str | None = Query(default=None, pattern="^(plan|jd)$"),
    status: str | None = Query(
        default=None,
        pattern="^(queued|running|done|failed|cancelled)$",
    ),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=10000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """当前用户的历史生成记录（分页，按创建时间倒序），可按 kind/status 过滤。"""
    rows, total = list_jobs_for_user(
        db,
        user.id,
        kind=kind,
        status=status,
        limit=limit,
        offset=offset,
    )
    return {
        "items": [job_history_item(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/plan/jobs/latest")
def latest_interview_job(
    kind: str = Query(default="plan", pattern="^(plan|jd)$"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """当前用户在该类型下最新的任务；刷新页面后靠它恢复进度/结果。"""
    job = latest_job_for_user(db, user.id, kind)
    return {"job": job_to_dict(job) if job is not None else None}


@router.get("/plan/jobs/{job_id}/logs")
def get_interview_job_logs(
    job_id: str,
    limit: int = Query(default=200, ge=1, le=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """当前用户某个任务的生成事件日志；别人的任务一律 404。"""
    rows = list_job_logs_for_user(db, user.id, job_id, limit=limit)
    if rows is None:
        raise HTTPException(status_code=404, detail="任务不存在或无权查看")
    return {"jobId": job_id, "items": [job_log_to_dict(row) for row in rows]}


@router.get("/plan/jobs/{job_id}")
def get_interview_job(
    job_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """单个任务详情（含提交参数，供历史记录复用）；必须属于当前登录用户。"""
    job = get_job_for_user(db, user.id, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在或无权查看")
    return job_to_dict(job, include_payload=True)


@router.delete("/plan/jobs/{job_id}")
def delete_interview_job(
    job_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """删除当前用户已结束的历史任务及日志；排队/生成中的任务返回 409。"""
    try:
        delete_job_for_user(db, user.id, job_id)
    except InterviewJobNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InterviewJobActiveError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    logger.info("用户删除面试生成历史 user=%s job=%s", user.id, job_id)
    return {"ok": True, "deletedId": job_id}


@router.post("/archives", status_code=201)
def create_interview_archive(
    payload: InterviewArchiveCreateIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """手动保存 JD / 生成题库（面试计划）/ 简历档案；同内容重复保存复用原档案。"""
    if payload.kind == "jd":
        content: dict[str, Any] = {"jd": payload.jd, "extra": payload.extra}
    elif payload.kind == "bank":
        content = {"plan": payload.plan}
    else:
        content = {"resume": payload.resume, "fileName": payload.fileName}
    try:
        row, deduped = create_archive(
            db,
            user_id=user.id,
            kind=payload.kind,
            title=payload.title,
            company=payload.company,
            role=payload.role,
            salary=payload.salary,
            content=content,
        )
    except InterviewArchiveValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    data = archive_item(row, include_content=True)
    data["deduped"] = deduped
    return data


@router.get("/archives")
@cached_api("interview_archives", ttl=30)
def list_interview_archives(
    kind: str | None = Query(default=None, pattern="^(jd|bank|resume)$"),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=10000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """当前用户的资料档案列表（按时间倒序分页），不返回完整正文。"""
    rows, total = list_archives_for_user(
        db, user.id, kind=kind, limit=limit, offset=offset
    )
    return {
        "items": [archive_item(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/archives/{archive_id}")
@cached_api("interview_archives", ttl=30)
def get_interview_archive(
    archive_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """读取单份档案的完整内容（JD 正文 / 面试计划题库 / 简历正文）。"""
    row = get_archive_for_user(db, user.id, archive_id)
    if row is None:
        raise HTTPException(status_code=404, detail="档案不存在或无权查看")
    return archive_item(row, include_content=True)


@router.delete("/archives/{archive_id}")
def delete_interview_archive(
    archive_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """删除当前用户的单份资料档案；删除后不可恢复，不影响生成任务历史。"""
    try:
        delete_archive_for_user(db, user.id, archive_id)
    except InterviewArchiveNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    logger.info("用户删除面试资料档案 user=%s archive=%s", user.id, archive_id)
    return {"ok": True, "deletedId": archive_id}


@router.get("/kb-baseline")
def kb_baseline(user: User = Depends(get_current_user)):
    """P5 知识库复杂度基线。前端先展示基线，再让考生贴方案对比。"""
    return baseline_payload()


@router.post("/kb-compare")
def kb_compare(
    payload: KBCompareIn,
    user: User = Depends(get_current_user),
):
    """考生知识库方案 vs 我的 P5：八维评分、加权总分、胜负结论。"""
    allowed, _ = ai_daily_limiter.hit(f"user:{user.id}")
    if not allowed:
        raise HTTPException(status_code=429, detail="对标请求太频繁，缓一分钟再试")

    quota = ai_daily_quota_for(user.role)
    ok, used, limit = quota.consume(user.id)
    if not ok:
        raise HTTPException(
            status_code=429,
            detail=quota_exceeded_detail(used, limit, "P5 知识库对标"),
        )

    try:
        result = compare_kb(payload.profile)
    except KBCompareError as exc:
        quota.refund(user.id)
        logger.warning("P5 对标失败 user=%s: %s", user.id, exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        quota.refund(user.id)
        logger.exception("P5 对标异常 user=%s", user.id)
        raise HTTPException(status_code=502, detail="P5 对标服务异常，请稍后重试") from exc

    return {**result, "quota": {"used": used, "limit": limit}}


@router.get("/progress")
@cached_api("interview_progress", ttl=15)
def list_progress(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(InterviewCardState)
        .filter(InterviewCardState.user_id == user.id)
        .order_by(InterviewCardState.updated_at.desc())
        .limit(2_000)
        .all()
    )
    return {"items": [_state_dict(row) for row in rows]}


@router.post("/progress")
@invalidate_api_cache("interview_progress")
def upsert_progress(
    payload: ProgressIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    state = _ensure_state(db, user.id, payload.question_id)
    if payload.starred is not None:
        state.starred = payload.starred
    if payload.mastered is not None:
        state.mastered = payload.mastered
        if payload.mastered:
            state.confidence = max(int(state.confidence or 0), 2)
    if payload.confidence is not None:
        state.confidence = payload.confidence
        # 自评「掌握」不等于自动认定掌握；只有用户明确 mastered=true 才收口，
        # 避免误点一下就把题从复习队列里拿掉。
        if payload.confidence == 2 and payload.mastered is None:
            state.mastered = True
    db.commit()
    db.refresh(state)
    return _state_dict(state)


@router.get("/question-reports/{question_id}")
@cached_api("interview_progress", ttl=15)
def get_my_question_report(
    question_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """当前用户是否已反馈过这道题；抽屉打开时用它恢复「已反馈」状态。"""
    latest = (
        db.query(InterviewQuestionReport)
        .filter(
            InterviewQuestionReport.user_id == user.id,
            InterviewQuestionReport.question_id == question_id,
        )
        .order_by(InterviewQuestionReport.created_at.desc())
        .first()
    )
    return {"reported": latest is not None, "latest": _report_dict(latest) if latest else None}


@router.post("/question-reports")
@invalidate_api_cache("interview_progress")
def create_question_report(
    payload: QuestionReportIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """记录题目纠错反馈，保留题目快照，改题后历史反馈仍有上下文。"""
    if payload.reason not in _REPORT_REASONS:
        raise HTTPException(status_code=422, detail="不支持的错误类型")
    detail = payload.detail.strip()
    if payload.reason == "other" and len(detail) < 5:
        raise HTTPException(status_code=422, detail="选择「其他」时请补充具体问题")

    question = interview_library.question_detail(payload.question_id)
    if question is None:
        raise HTTPException(status_code=404, detail="题目不存在")

    row = InterviewQuestionReport(
        user_id=user.id,
        question_id=payload.question_id,
        question_title=str(question.get("title") or "")[:240],
        reason=payload.reason,
        detail=detail or None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"ok": True, "report": _report_dict(row)}


@router.get("/attempts")
@cached_api("interview_progress", ttl=15)
def list_attempts(
    limit: int = Query(default=20, ge=1, le=100),
    question_id: str | None = Query(default=None, max_length=80),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(InterviewAttempt).filter(InterviewAttempt.user_id == user.id)
    if question_id:
        query = query.filter(InterviewAttempt.question_id == question_id)
    rows = query.order_by(InterviewAttempt.created_at.desc()).limit(limit).all()
    return {
        "items": [
            {
                "id": row.id,
                "questionId": row.question_id,
                "questionTitle": row.question_title,
                "score": row.score,
                "verdict": row.verdict,
                "createdAt": row.created_at.isoformat() if row.created_at else None,
                "mode": row.mode,
            }
            for row in rows
        ]
    }


@router.get("/stats")
@cached_api("interview_progress", ttl=15)
def stats(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    attempts = db.query(InterviewAttempt).filter(InterviewAttempt.user_id == user.id)
    total_attempts = attempts.count()
    avg_score = attempts.with_entities(func.avg(InterviewAttempt.score)).scalar()
    distinct_questions = (
        attempts.with_entities(func.count(func.distinct(InterviewAttempt.question_id))).scalar() or 0
    )
    today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    today_attempts = attempts.filter(InterviewAttempt.created_at >= today_start).count()

    states = db.query(InterviewCardState).filter(InterviewCardState.user_id == user.id)
    mastered = states.filter(InterviewCardState.mastered.is_(True)).count()
    starred = states.filter(InterviewCardState.starred.is_(True)).count()

    # 最近 7 天活跃：用作答日期分桶，供前端画一条很小的节奏条。
    since = datetime.now() - timedelta(days=6)
    day_rows = (
        attempts.filter(InterviewAttempt.created_at >= since)
        .with_entities(
            func.date(InterviewAttempt.created_at).label("day"),
            func.count(InterviewAttempt.id).label("count"),
        )
        .group_by("day")
        .all()
    )
    by_day = {str(row.day): int(row.count) for row in day_rows}
    days = []
    for offset in range(6, -1, -1):
        day = (datetime.now() - timedelta(days=offset)).date().isoformat()
        days.append({"date": day, "count": by_day.get(day, 0)})

    return {
        "totalAttempts": total_attempts,
        "distinctQuestions": int(distinct_questions),
        "avgScore": round(float(avg_score), 1) if avg_score is not None else None,
        "todayAttempts": today_attempts,
        "mastered": mastered,
        "starred": starred,
        "days": days,
    }


# ── 面试安排与复盘助手 ────────────────────────────────────────────


def _raise_schedule_http_error(exc: Exception) -> None:
    if isinstance(exc, InterviewScheduleNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, InterviewScheduleError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise exc


@router.get("/schedules")
@cached_api("interview_schedules", ttl=15)
def list_interview_schedules(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """当前用户的全部面试安排（含复盘摘要），按面试时间倒序。"""
    return {"items": list_schedules(db, user.id)}


@router.post("/schedules", status_code=201)
@invalidate_api_cache("interview_schedules", "schedule")
def create_interview_schedule(
    payload: InterviewScheduleCreateIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return create_schedule(db, user.id, payload.model_dump())
    except Exception as exc:  # noqa: BLE001
        _raise_schedule_http_error(exc)


@router.get("/schedules/{schedule_id}")
@cached_api("interview_schedules", ttl=15)
def get_interview_schedule(
    schedule_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return get_schedule(db, user.id, schedule_id)
    except Exception as exc:  # noqa: BLE001
        _raise_schedule_http_error(exc)


@router.patch("/schedules/{schedule_id}")
@invalidate_api_cache("interview_schedules", "schedule")
def update_interview_schedule(
    schedule_id: str,
    payload: InterviewScheduleUpdateIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return update_schedule(
            db,
            user.id,
            schedule_id,
            payload.model_dump(exclude_unset=True),
        )
    except Exception as exc:  # noqa: BLE001
        _raise_schedule_http_error(exc)


@router.delete("/schedules/{schedule_id}")
@invalidate_api_cache("interview_schedules", "schedule")
def delete_interview_schedule(
    schedule_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        delete_schedule(db, user.id, schedule_id)
        return {"ok": True}
    except Exception as exc:  # noqa: BLE001
        _raise_schedule_http_error(exc)


@router.put("/schedules/{schedule_id}/review")
@invalidate_api_cache("interview_schedules", "schedule")
def save_interview_review(
    schedule_id: str,
    payload: InterviewReviewIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """写入/更新复盘；同时把安排和关联日历项置为已完成。"""
    try:
        return upsert_review(db, user.id, schedule_id, payload.model_dump())
    except Exception as exc:  # noqa: BLE001
        _raise_schedule_http_error(exc)


@router.post("/schedules/{schedule_id}/sync-calendar")
@invalidate_api_cache("interview_schedules", "schedule")
def sync_interview_schedule_calendar(
    schedule_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """手动把安排重新同步到周历（例如用户在日历里误删了时间块）。"""
    try:
        return sync_calendar(db, user.id, schedule_id)
    except Exception as exc:  # noqa: BLE001
        _raise_schedule_http_error(exc)
