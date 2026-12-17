"""面试计划 / JD 后台任务队列回归。

覆盖：
- 提交按用户隔离、同用户同类型去重、额度只扣一次；
- worker 成功写结果（含阶段回调）、失败重试、最终失败只退一次配额；
- 启动恢复把崩溃的 running 重置为 queued，把重试耗尽的标失败并退配额；
- 路由层刷新恢复接口（latest / jobs/{id}）严格按登录用户过滤。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.routers.interview as interview_router
from app.auth import get_current_user
from app.database import Base, get_db
from app.models import InterviewArchive, InterviewPlanJob, InterviewPlanJobLog, User
from app.services import interview_plan_jobs as jobs


class FakeQuota:
    """内存配额：只记录谁扣过、谁退过，够验证去重与失败退款。"""

    def __init__(self, limit: int = 50):
        self.limit = limit
        self.consumed: list[int] = []
        self.refunded: list[int] = []

    def consume(self, user_id: int, cost: int = 1):
        self.consumed.append(int(user_id))
        return True, len(self.consumed), self.limit

    def refund(self, user_id: int, cost: int = 1):
        self.refunded.append(int(user_id))


@pytest.fixture()
def job_env(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with Session() as db:
        db.add_all(
            [
                User(id=1, username="job-u1", password_hash="x", role="member"),
                User(id=2, username="job-u2", password_hash="x", role="member"),
            ]
        )
        db.commit()

    quota = FakeQuota()
    pushes: list[str] = []
    refunds: list[int] = []

    monkeypatch.setattr(jobs, "SessionLocal", Session)
    monkeypatch.setattr(jobs, "ai_daily_quota_for", lambda role: quota)
    monkeypatch.setattr(jobs, "refund_ai_daily_quota", lambda user_id, cost=1: refunds.append(int(user_id)))
    monkeypatch.setattr(jobs, "_push_interview_job", lambda job_id: pushes.append(job_id) or True)
    yield SimpleNamespace(Session=Session, quota=quota, pushes=pushes, refunds=refunds)


def _user(user_id: int):
    return SimpleNamespace(id=user_id, role="member", username=f"u{user_id}")


def test_submit_dedupes_same_user_kind_and_isolates_users(job_env):
    Session = job_env.Session
    quota = job_env.quota
    pushes = job_env.pushes
    with Session() as db:
        job1, deduped = jobs.submit_interview_job(
            db, user=_user(1), kind="plan", payload={"role": "AI Agent 开发工程师"}
        )
        assert deduped is False
        assert job1.status == "queued" and job1.stage == "queued"
        assert job1.user_id == 1 and job1.kind == "plan"

        again, deduped2 = jobs.submit_interview_job(
            db, user=_user(1), kind="plan", payload={"role": "AI Agent 开发工程师"}
        )
        assert deduped2 is True
        assert again.id == job1.id
        assert quota.consumed == [1]
        assert pushes == [job1.id]

        # 不同用户各自独立：用户 2 的活跃任务不会被用户 1 的挡住
        other, deduped3 = jobs.submit_interview_job(
            db, user=_user(2), kind="plan", payload={"role": "AI Agent 开发工程师"}
        )
        assert deduped3 is False and other.id != job1.id and other.user_id == 2
        assert quota.consumed == [1, 2]

        # 同用户的另一类任务（jd）互不阻塞
        jd_job, deduped4 = jobs.submit_interview_job(
            db, user=_user(1), kind="jd", payload={"role": "AI Agent 开发工程师"}
        )
        assert deduped4 is False and jd_job.kind == "jd"
        assert quota.consumed == [1, 2, 1]


def test_submit_quota_exceeded_does_not_create_job(job_env, monkeypatch):
    Session = job_env.Session
    monkeypatch.setattr(job_env.quota, "consume", lambda user_id, cost=1: (False, 9, 9))
    with Session() as db:
        with pytest.raises(jobs.InterviewJobQuotaError, match="额度用完"):
            jobs.submit_interview_job(db, user=_user(1), kind="plan", payload={})
        assert db.query(InterviewPlanJob).count() == 0
    assert job_env.pushes == []


def test_worker_success_runs_progress_and_persists_result(job_env, monkeypatch):
    Session = job_env.Session
    stages: list[str] = []
    holder: dict[str, str] = {}

    def fake_generate_plan(**kwargs):
        job_id = holder["id"]
        with Session() as db:
            assert db.query(InterviewPlanJob).filter_by(id=job_id).one().stage == "starting"
        kwargs["progress"]("web_search")
        stages.append("web_search")
        with Session() as db:
            assert db.query(InterviewPlanJob).filter_by(id=job_id).one().stage == "web_search"
        kwargs["progress"]("bank")
        stages.append("bank")
        kwargs["progress"]("generating")
        stages.append("generating")
        # 流式增量回调：首个片段立即写库，前端轮询能先看到原始输出
        kwargs["on_delta"]('{"title": "120')
        with Session() as db:
            preview_row = db.query(InterviewPlanJob).filter_by(id=job_id).one()
            assert preview_row.progress_text == '{"title": "120'
            assert jobs.job_to_dict(preview_row)["progressText"] == '{"title": "120'
        kwargs["on_delta"](' 分钟 Agent 面试计划"}')
        assert kwargs["duration_minutes"] == 120
        return {
            "title": "120 分钟 Agent 面试计划",
            "questions": [{"question": "讲讲 P2 的任务队列"}],
            "provider": "local",
        }

    monkeypatch.setattr(jobs, "generate_plan", fake_generate_plan)
    with Session() as db:
        job, _ = jobs.submit_interview_job(
            db,
            user=_user(1),
            kind="plan",
            payload={"role": "AI Agent 开发工程师", "duration_minutes": 120},
        )
        holder["id"] = job.id

    jobs.run_interview_plan_job(holder["id"])

    with Session() as db:
        row = db.query(InterviewPlanJob).filter_by(id=holder["id"]).one()
        data = jobs.job_to_dict(row)
        logs = (
            db.query(InterviewPlanJobLog)
            .filter_by(job_id=holder["id"])
            .order_by(InterviewPlanJobLog.id.asc())
            .all()
        )
        events = [log.event for log in logs]
        archive = db.query(InterviewArchive).filter_by(source_job_id=holder["id"]).one()
    assert row.status == "done" and row.stage == "done"
    # 任务完成时会自动归档题库，前端刷新资料档案即可看到
    assert archive.user_id == 1 and archive.kind == "bank"
    assert archive.content["plan"]["title"] == "120 分钟 Agent 面试计划"
    assert len(archive.content["plan"]["questions"]) == 1
    assert "quota" not in archive.content["plan"]
    assert row.attempts == 1 and row.started_at is not None and row.finished_at is not None
    assert row.error is None
    assert stages == ["web_search", "bank", "generating"]
    assert events == [
        "submitted",
        "started",
        "stage",
        "stage",
        "stage",
        "first_output",
        "done",
    ]
    assert data["result"]["title"] == "120 分钟 Agent 面试计划"
    assert data["result"]["quota"] == {"used": 1, "limit": 50}
    assert data["stage"] == "done"
    # 完成后清空流式预览，避免把中间 JSON 一直挂在任务接口上
    assert row.progress_text is None
    assert data["progressText"] == ""

    # 已完成的任任务重复投递会被原子抢单拦截，不会重跑
    jobs.run_interview_plan_job(holder["id"])
    with Session() as db:
        assert db.query(InterviewPlanJob).filter_by(id=holder["id"]).one().attempts == 1


def test_worker_retries_then_fails_and_refunds_once(job_env, monkeypatch):
    Session = job_env.Session
    pushes = job_env.pushes
    refunds = job_env.refunds

    def boom(**kwargs):
        raise RuntimeError("local: Request timed out.")

    monkeypatch.setattr(jobs, "generate_plan", boom)
    with Session() as db:
        job, _ = jobs.submit_interview_job(db, user=_user(1), kind="plan", payload={})
        job_id = job.id
    assert pushes == [job_id]

    jobs.run_interview_plan_job(job_id)
    with Session() as db:
        row = db.query(InterviewPlanJob).filter_by(id=job_id).one()
        assert row.status == "queued" and row.stage == "retry_wait"
        assert row.attempts == 1 and row.finished_at is None
        assert "Request timed out" in (row.error or "")
    # 失败且还有重试次数：重新投递一次
    assert pushes == [job_id, job_id]
    assert refunds == []

    jobs.run_interview_plan_job(job_id)
    with Session() as db:
        row = db.query(InterviewPlanJob).filter_by(id=job_id).one()
        data = jobs.job_to_dict(row)
    assert row.status == "failed" and row.stage == "failed"
    assert row.attempts == 2 and row.quota_refunded is True
    assert row.finished_at is not None
    assert data["result"] is None and "Request timed out" in data["error"]
    assert refunds == [1]

    # 再调用一次失败收口，也不会重复退额度，也不重复写 failed 日志
    jobs._fail_job_and_refund(job_id, "again")
    assert refunds == [1]
    with Session() as db:
        logs = (
            db.query(InterviewPlanJobLog)
            .filter_by(job_id=job_id)
            .order_by(InterviewPlanJobLog.id.asc())
            .all()
        )
    assert [log.event for log in logs] == ["submitted", "started", "retry", "started", "failed"]
    assert logs[-1].level == "error"
    assert "Request timed out" in logs[-1].message
    assert logs[-1].detail["quotaRefunded"] is True
    assert logs[2].level == "warning" and "已重新排队重试" in logs[2].message


def test_requeue_stale_resets_running_and_fails_exhausted(job_env, monkeypatch):
    Session = job_env.Session
    pushes = job_env.pushes
    refunds = job_env.refunds
    monkeypatch.setattr(jobs, "_acquire_recovery_lock", lambda: "test-token")
    monkeypatch.setattr(jobs, "_release_recovery_lock", lambda token: None)

    with Session() as db:
        db.add_all(
            [
                InterviewPlanJob(
                    id="crash-1",
                    user_id=1,
                    kind="plan",
                    status="running",
                    stage="generating",
                    payload={},
                    attempts=1,
                    quota_used=1,
                    quota_limit=50,
                    quota_refunded=False,
                ),
                InterviewPlanJob(
                    id="exhausted-1",
                    user_id=2,
                    kind="plan",
                    status="running",
                    stage="generating",
                    payload={},
                    attempts=2,
                    quota_used=1,
                    quota_limit=50,
                    quota_refunded=False,
                ),
            ]
        )
        db.commit()

    result = jobs.requeue_stale_interview_jobs()
    assert result == {"skipped": 0, "requeued": 1, "failed": 1}
    assert pushes == ["crash-1"]
    assert refunds == [2]
    with Session() as db:
        crashed = db.query(InterviewPlanJob).filter_by(id="crash-1").one()
        assert crashed.status == "queued" and crashed.stage == "queued"
        assert crashed.started_at is None
        exhausted = db.query(InterviewPlanJob).filter_by(id="exhausted-1").one()
        assert exhausted.status == "failed" and exhausted.quota_refunded is True
        assert exhausted.finished_at is not None


def test_routes_scope_jobs_by_user_and_support_latest(job_env, monkeypatch):
    Session = job_env.Session
    current = {"user": _user(1)}

    app = FastAPI()
    app.include_router(interview_router.router)
    app.dependency_overrides[get_current_user] = lambda: current["user"]

    def _override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    monkeypatch.setattr(interview_router.ai_daily_limiter, "hit", lambda key: (True, 0))
    client = TestClient(app)

    payload = {
        "company": "示例公司",
        "role": "AI Agent 开发工程师",
        "salary": "20-30K",
        "jd": "负责企业级 AI Agent 落地，要求熟悉 Python、FastAPI、RAG 与任务队列。",
        "resume": "5 年海外项目经验，做过 FastAPI + Redis 后台任务队列和本地 LLM 推理链路。",
        "duration_minutes": 120,
        "styles": ["scenario", "project"],
        "llm_provider": "external",
    }

    resp = client.post("/api/interview/plan/generate", json=payload)
    assert resp.status_code == 202
    job = resp.json()
    assert job["kind"] == "plan" and job["status"] == "queued"
    assert job["stage"] == "queued" and job["result"] is None
    assert job["llmProvider"] == "external"
    assert job["deduped"] is False
    job_id = job["id"]

    # 同用户双击/刷新后再次提交：返回同一个活跃任务，不重复扣额度
    resp2 = client.post("/api/interview/plan/generate", json=payload)
    assert resp2.status_code == 202
    assert resp2.json()["id"] == job_id
    assert resp2.json()["deduped"] is True
    assert job_env.quota.consumed == [1]

    # 本人可查单任务与最新任务
    assert client.get(f"/api/interview/plan/jobs/{job_id}").json()["id"] == job_id
    latest = client.get("/api/interview/plan/jobs/latest?kind=plan").json()
    assert latest["job"]["id"] == job_id
    assert client.get("/api/interview/plan/jobs/latest?kind=jd").json() == {"job": None}

    # 换用户 2：看不到用户 1 的任务，最新任务也是空的，自己能提交自己的
    current["user"] = _user(2)
    assert client.get(f"/api/interview/plan/jobs/{job_id}").status_code == 404
    assert client.get("/api/interview/plan/jobs/latest?kind=plan").json() == {"job": None}
    resp3 = client.post("/api/interview/plan/generate", json=payload)
    assert resp3.status_code == 202
    assert resp3.json()["id"] != job_id
    assert resp3.json()["deduped"] is False

    # 参数校验：kind 只接受 plan / jd；llm_provider 只接受 auto/local/external
    assert client.get("/api/interview/plan/jobs/latest?kind=video").status_code == 422
    bad_channel = {**payload, "llm_provider": "cloud"}
    assert client.post("/api/interview/plan/generate", json=bad_channel).status_code == 422
def test_history_logs_and_delete_routes_scoped_by_user(job_env):
    Session = job_env.Session
    current = {"user": _user(1)}
    app = FastAPI()
    app.include_router(interview_router.router)
    app.dependency_overrides[get_current_user] = lambda: current["user"]

    def _override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    now = datetime.now()
    with Session() as db:
        db.add_all(
            [
                InterviewPlanJob(
                    id="done-1",
                    user_id=1,
                    kind="plan",
                    status="done",
                    stage="done",
                    payload={
                        "company": "甲公司",
                        "role": "AI Agent 工程师",
                        "duration_minutes": 120,
                        "jd": "私密 JD 正文",
                        "llm_provider": "external",
                    },
                    result={
                        "title": "计划 A",
                        "questions": [{"question": "q1"}, {"question": "q2"}],
                        "provider": "external",
                        "model": "deepseek-v4.1-flash",
                    },
                    attempts=1,
                    quota_used=1,
                    quota_limit=50,
                    created_at=now - timedelta(minutes=1),
                ),
                InterviewPlanJob(
                    id="failed-1",
                    user_id=1,
                    kind="jd",
                    status="failed",
                    stage="failed",
                    payload={"company": "乙公司", "role": "后端工程师"},
                    error="local: timed out",
                    attempts=2,
                    created_at=now,
                ),
                InterviewPlanJob(
                    id="active-1",
                    user_id=1,
                    kind="plan",
                    status="queued",
                    stage="queued",
                    payload={"company": "丙公司", "role": "Agent"},
                    attempts=0,
                    created_at=now + timedelta(seconds=1),
                ),
                InterviewPlanJob(
                    id="other-1",
                    user_id=2,
                    kind="plan",
                    status="done",
                    stage="done",
                    payload={"company": "别家公司", "role": "别人"},
                    result={"title": "别人的计划", "questions": []},
                    attempts=1,
                    created_at=now,
                ),
            ]
        )
        db.add_all(
            [
                InterviewPlanJobLog(
                    job_id="done-1",
                    user_id=1,
                    level="info",
                    event="submitted",
                    message="已提交",
                    created_at=now,
                ),
                InterviewPlanJobLog(
                    job_id="done-1",
                    user_id=1,
                    level="info",
                    event="done",
                    message="生成完成",
                    detail={"questionCount": 2},
                    created_at=now + timedelta(seconds=1),
                ),
                InterviewPlanJobLog(
                    job_id="other-1",
                    user_id=2,
                    level="info",
                    event="done",
                    message="别人完成",
                    created_at=now,
                ),
            ]
        )
        db.commit()

    resp = client.get("/api/interview/plan/jobs")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 3
    assert [item["id"] for item in body["items"]] == ["active-1", "failed-1", "done-1"]
    done_item = body["items"][-1]
    assert done_item["company"] == "甲公司" and done_item["questionCount"] == 2
    assert done_item["durationMinutes"] == 120 and done_item["hasResult"] is True
    assert done_item["llmProvider"] == "external"
    assert done_item["provider"] == "external"
    assert done_item["model"] == "deepseek-v4.1-flash"
    assert "result" not in done_item and "payload" not in done_item
    assert body["items"][1]["error"] == "local: timed out"

    # 过滤与参数校验
    plan_only = client.get("/api/interview/plan/jobs?kind=plan").json()
    assert [item["id"] for item in plan_only["items"]] == ["active-1", "done-1"]
    failed_only = client.get("/api/interview/plan/jobs?status=failed").json()
    assert [item["id"] for item in failed_only["items"]] == ["failed-1"]
    paged = client.get("/api/interview/plan/jobs?limit=1&offset=1").json()
    assert paged["total"] == 3 and [item["id"] for item in paged["items"]] == ["failed-1"]
    assert client.get("/api/interview/plan/jobs?status=bad").status_code == 422
    assert client.get("/api/interview/plan/jobs?kind=video").status_code == 422

    # 单任务详情带提交参数（供历史复用），但不能看到别人的
    detail = client.get("/api/interview/plan/jobs/done-1").json()
    assert detail["payload"]["company"] == "甲公司"
    assert detail["result"]["title"] == "计划 A"
    assert client.get("/api/interview/plan/jobs/other-1").status_code == 404

    # 任务日志按用户隔离，按时间正序
    logs = client.get("/api/interview/plan/jobs/done-1/logs").json()
    assert logs["jobId"] == "done-1"
    assert [item["event"] for item in logs["items"]] == ["submitted", "done"]
    assert logs["items"][1]["detail"]["questionCount"] == 2
    assert client.get("/api/interview/plan/jobs/other-1/logs").status_code == 404

    # 进行中的任务不能删；已结束的可删，日志一并清理
    active_del = client.delete("/api/interview/plan/jobs/active-1")
    assert active_del.status_code == 409 and "生成中" in active_del.json()["detail"]
    assert client.delete("/api/interview/plan/jobs/other-1").status_code == 404
    deleted = client.delete("/api/interview/plan/jobs/done-1")
    assert deleted.status_code == 200 and deleted.json()["deletedId"] == "done-1"
    assert client.get("/api/interview/plan/jobs/done-1").status_code == 404
    assert client.get("/api/interview/plan/jobs/done-1/logs").status_code == 404
    with Session() as db:
        assert db.query(InterviewPlanJob).filter_by(id="done-1").first() is None
        assert db.query(InterviewPlanJobLog).filter_by(job_id="done-1").count() == 0

    # 切到用户 2：只能看到自己的任务
    current["user"] = _user(2)
    other_list = client.get("/api/interview/plan/jobs").json()
    assert other_list["total"] == 1
    assert [item["id"] for item in other_list["items"]] == ["other-1"]
    assert client.delete("/api/interview/plan/jobs/failed-1").status_code == 404


def test_worker_passes_explicit_provider_and_logs_actual_channel(job_env, monkeypatch):
    Session = job_env.Session
    captured: dict[str, str] = {}

    def fake_generate_plan(**kwargs):
        captured["llm_provider"] = kwargs.get("llm_provider") or ""
        return {
            "title": "外部 LLM 计划",
            "questions": [{"question": "第一题"}],
            "provider": "external",
            "model": "deepseek-v4.1-flash",
            "llmProvider": "external",
        }

    monkeypatch.setattr(jobs, "generate_plan", fake_generate_plan)
    with Session() as db:
        job, _ = jobs.submit_interview_job(
            db,
            user=_user(1),
            kind="plan",
            payload={"role": "AI Agent 开发工程师", "llm_provider": "external"},
        )
        job_id = job.id
        assert jobs.job_to_dict(job)["llmProvider"] == "external"

    jobs.run_interview_plan_job(job_id)

    assert captured["llm_provider"] == "external"
    with Session() as db:
        row = db.query(InterviewPlanJob).filter_by(id=job_id).one()
        data = jobs.job_to_dict(row)
        history = jobs.job_history_item(row)
        done_log = (
            db.query(InterviewPlanJobLog)
            .filter_by(job_id=job_id, event="done")
            .one()
        )
    assert data["llmProvider"] == "external"
    assert data["result"]["provider"] == "external"
    assert history["llmProvider"] == "external"
    assert history["provider"] == "external"
    assert history["model"] == "deepseek-v4.1-flash"
    assert "外部 LLM" in done_log.message
    assert done_log.detail["provider"] == "external"
    assert done_log.detail["model"] == "deepseek-v4.1-flash"


def test_worker_caps_progress_buffer_and_records_batch_event(job_env, monkeypatch):
    Session = job_env.Session
    holder: dict[str, str] = {}

    def fake_generate_plan(**kwargs):
        job_id = holder["id"]
        kwargs["progress"]("generating")
        # 模拟完整版跨批输出远超 24000 字：进度字段只保留尾部 24000 字预览
        kwargs["on_delta"]("A" * 10000 + "B" * 20000)
        with Session() as db:
            row = db.query(InterviewPlanJob).filter_by(id=job_id).one()
            assert row.progress_text is not None
            assert len(row.progress_text) == 24000
            assert row.progress_text.startswith("A" * 4000)
            assert row.progress_text.endswith("B" * 20000)
            assert jobs.job_to_dict(row)["progressText"] == row.progress_text
        kwargs["on_event"](
            "batch",
            "超全学习版第 1 批完成：本批 10 题，累计 10 题；下一批优先主题 3 个",
            {"batch": 1, "totalQuestions": 10, "done": False},
        )
        return {
            "title": "超全学习版测试",
            "questions": [{"question": "讲讲 P2 的任务队列"}],
            "provider": "local",
        }

    monkeypatch.setattr(jobs, "generate_plan", fake_generate_plan)
    with Session() as db:
        job, _ = jobs.submit_interview_job(
            db,
            user=_user(1),
            kind="plan",
            payload={"role": "AI Agent 开发工程师", "plan_mode": "full"},
        )
        holder["id"] = job.id

    jobs.run_interview_plan_job(holder["id"])

    with Session() as db:
        row = db.query(InterviewPlanJob).filter_by(id=holder["id"]).one()
        batch_log = (
            db.query(InterviewPlanJobLog)
            .filter_by(job_id=holder["id"], event="batch")
            .one()
        )
        events = [
            log.event
            for log in db.query(InterviewPlanJobLog)
            .filter_by(job_id=holder["id"])
            .order_by(InterviewPlanJobLog.id.asc())
            .all()
        ]
    assert row.status == "done"
    assert row.progress_text is None
    assert "batch" in events
    assert jobs.job_log_to_dict(batch_log)["eventLabel"] == "分批进度"
    assert "第 1 批完成" in batch_log.message
    assert batch_log.detail["batch"] == 1 and batch_log.detail["totalQuestions"] == 10
