"""出题缓存、统一对象缓存、版本口径与统一事件日志回归。"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import versions
from app.core.event_log import _clean_detail, record_event
from app.database import Base
from app.models import (
    AppSetting,
    InterviewArchive,
    InterviewPlanJob,
    InterviewPlanJobLog,
    SystemEventLog,
    User,
)
from app.routers import admin as admin_router
from app.services import cache_store
from app.services import interview_generation_cache as gen_cache
from app.services import interview_plan_jobs as jobs


@pytest.fixture(autouse=True)
def _isolate_cache(monkeypatch):
    """隔离内存缓存与 Redis，避免用例之间互相命中。"""
    cache_store.clear_local()
    cache_store.reset_stats()
    monkeypatch.setattr(cache_store, "_redis_client", lambda: None)
    yield
    cache_store.clear_local()


@pytest.fixture()
def env(monkeypatch):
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
                User(id=1, username="cache-u1", password_hash="x", role="member"),
                User(id=2, username="cache-u2", password_hash="x", role="member"),
                User(id=9, username="cache-admin", password_hash="x", role="admin"),
            ]
        )
        db.commit()

    quota = SimpleNamespace(
        consumed=[],
        refunded=[],
        limit=50,
    )

    def consume(user_id, cost=1):
        quota.consumed.append(int(user_id))
        return True, len(quota.consumed), quota.limit

    def refund(user_id, cost=1):
        quota.refunded.append(int(user_id))

    quota.consume = consume
    quota.refund = refund
    pushes: list[str] = []
    refunds: list[int] = []
    monkeypatch.setattr(jobs, "SessionLocal", Session)
    monkeypatch.setattr(jobs, "ai_daily_quota_for", lambda role: quota)
    monkeypatch.setattr(jobs, "refund_ai_daily_quota", lambda user_id, cost=1: refunds.append(int(user_id)))
    monkeypatch.setattr(jobs, "_push_interview_job", lambda job_id: pushes.append(job_id) or True)
    return SimpleNamespace(
        Session=Session,
        engine=engine,
        quota=quota,
        pushes=pushes,
        refunds=refunds,
    )


def _user(user_id: int):
    return SimpleNamespace(id=user_id, role="member", username=f"u{user_id}")


# ── cache_store ──


def test_cache_store_put_lookup_forget_and_stats():
    key = cache_store.cache_key("demo", {"a": 1}, version="v1")
    assert cache_store.lookup(key) == (False, None)

    assert cache_store.put(key, {"ok": True}, 30) is True
    assert cache_store.lookup(key) == (True, {"ok": True})

    # 超大数据不写缓存
    assert cache_store.put("big", {"raw": "x" * (2 * 1024 * 1024 + 1)}, 30) is False
    # ttl <= 0 跳过
    assert cache_store.put("zero", {"a": 1}, 0) is False

    stats = cache_store.stats()
    assert stats["set"] >= 1 and stats["l1_hit"] >= 1 and stats["skip"] >= 2

    cache_store.forget(key)
    assert cache_store.lookup(key) == (False, None)


def test_cache_store_ttl_expires(monkeypatch):
    now = {"t": 100.0}
    monkeypatch.setattr(cache_store.time, "monotonic", lambda: now["t"])
    key = cache_store.cache_key("ttl", 1)
    assert cache_store.put(key, {"v": 1}, 5) is True
    assert cache_store.lookup(key)[0] is True
    now["t"] += 6
    assert cache_store.lookup(key) == (False, None)


# ── 出题指纹 ──


def test_generation_fingerprint_normalizes_and_isolates():
    base = {
        "company": " 示例  公司 ",
        "role": "AI Agent   工程师",
        "salary": " 20-30K ",
        "jd": "负责 Agent 落地\r\n\r\n\r\n熟悉 Python",
        "resume": "五年经验",
        "duration_minutes": 120,
        "styles": ["scenario", "project"],
    }
    f1 = gen_cache.build_fingerprint("plan", base, 1, runtime={})
    f2 = gen_cache.build_fingerprint(
        "plan",
        {**base, "company": "示例 公司", "styles": ["project", "scenario"], "durationMinutes": 120},
        1,
        runtime={},
    )
    assert f1.cacheKey == f2.cacheKey
    assert f1.inputHash == f2.inputHash

    # 用户隔离
    assert gen_cache.build_fingerprint("plan", base, 2, runtime={}).cacheKey != f1.cacheKey
    # 输入变化
    assert gen_cache.build_fingerprint("plan", {**base, "role": "后端"}, 1, runtime={}).cacheKey != f1.cacheKey
    # 模型路由变化
    changed_route = gen_cache.build_fingerprint(
        "plan", base, 1, runtime={"external_model": "another-model", "llm_usage_policy": "external_only"}
    )
    assert changed_route.cacheKey != f1.cacheKey
    assert changed_route.modelRoute != f1.modelRoute
    # JD 与计划互不串 key
    assert gen_cache.build_fingerprint("jd", base, 1, runtime={}).cacheKey != f1.cacheKey
    # 显式本地/外部通道必须生成不同缓存 key，避免两种模型的结果互相串用
    local_fp = gen_cache.build_fingerprint(
        "plan", {**base, "llm_provider": "local"}, 1, runtime={"llm_usage_policy": "external_first"}
    )
    external_fp = gen_cache.build_fingerprint(
        "plan", {**base, "llm_provider": "external"}, 1, runtime={"llm_usage_policy": "external_first"}
    )
    auto_fp = gen_cache.build_fingerprint("plan", base, 1, runtime={"llm_usage_policy": "external_first"})
    assert local_fp.cacheKey != external_fp.cacheKey
    assert local_fp.cacheKey != auto_fp.cacheKey
    assert external_fp.cacheKey != auto_fp.cacheKey
    assert local_fp.normalizedPayload["llmProvider"] == "local"
    assert external_fp.normalizedPayload["llmProvider"] == "external"


def test_generation_cache_roundtrip_and_version_isolation(env, monkeypatch):
    fp = gen_cache.build_fingerprint("jd", {"role": "FDE"}, 1, runtime={})
    result = {"company": "示例", "role": "FDE", "jd": "岗位描述" * 10}
    assert gen_cache.store("jd", fp, job_id="src-1", result=result) is True
    hit, value, source = gen_cache.lookup("jd", fp, user_id=1)
    assert hit is True and value == result and source == "src-1"

    # 提示词版本变化 -> key 变化，不命中旧结果
    monkeypatch.setattr(gen_cache, "_prompt_version", lambda kind: "ip-jd-next")
    fp2 = gen_cache.build_fingerprint("jd", {"role": "FDE"}, 1, runtime={})
    assert fp2.cacheKey != fp.cacheKey
    assert gen_cache.lookup("jd", fp2, user_id=1)[0] is False


# ── 任务接入：提交命中与 worker 命中 ──


def test_submit_cache_hit_skips_quota_and_archives(env):
    payload = {
        "company": "示例公司",
        "role": "AI Agent 工程师",
        "salary": "20-30K",
        "jd": "负责企业级 Agent 落地，要求熟悉 Python、FastAPI、RAG 与任务队列。",
        "resume": "五年海外项目经验，做过后台任务队列与本地模型推理。",
        "duration_minutes": 60,
        "styles": ["scenario"],
    }
    cached_result = {
        "title": "60 分钟 Agent 面试计划",
        "questions": [{"id": "q1", "question": "讲讲你的任务队列设计"}],
        "provider": "external",
        "model": "deepseek-flash",
    }
    fp = gen_cache.build_fingerprint("plan", payload, 1, runtime={})
    assert gen_cache.store("plan", fp, job_id="origin-1", result=cached_result) is True

    with env.Session() as db:
        job, deduped = jobs.submit_interview_job(db, user=_user(1), kind="plan", payload=payload)
        job_id = job.id
        assert deduped is False
        assert job.status == "done" and job.stage == "done"
        assert job.cache_hit is True and job.reused_from_job_id == "origin-1"
        assert job.result["questions"][0]["id"] == "q1"
        # 缓存结果没有 quota 快照（未扣额度）
        assert "quota" not in job.result
        data = jobs.job_to_dict(job)
        assert data["cacheHit"] is True
        assert data["promptVersion"] == fp.promptVersion

        logs = (
            db.query(InterviewPlanJobLog)
            .filter_by(job_id=job_id)
            .order_by(InterviewPlanJobLog.id.asc())
            .all()
        )
        assert [row.event for row in logs] == ["cache_hit", "done"]
        archive = db.query(InterviewArchive).filter_by(source_job_id=job_id).one()
        assert archive.kind == "bank"

    # 未扣额度、未入队
    assert env.quota.consumed == []
    assert env.pushes == []

    # 同用户再次提交同样输入仍然命中缓存（不依赖活跃任务），新任务同样不扣额度
    with env.Session() as db:
        job2, _ = jobs.submit_interview_job(db, user=_user(1), kind="plan", payload=payload)
        assert job2.id != job_id and job2.status == "done" and job2.cache_hit is True
    assert env.quota.consumed == []


def test_worker_cache_hit_refunds_quota_and_skips_generation(env, monkeypatch):
    payload = {"role": "AI Agent 工程师"}
    with env.Session() as db:
        job, _ = jobs.submit_interview_job(db, user=_user(1), kind="jd", payload=payload)
        job_id = job.id
    assert env.quota.consumed == [1] and env.pushes == [job_id]

    # 任务排队后，同输入的另一个结果写入缓存（模拟其他 worker 已完成写入成功）
    fp = gen_cache.build_fingerprint("jd", payload, 1, runtime={})
    assert gen_cache.store(
        "jd",
        fp,
        job_id="other-worker-job",
        result={"company": "", "role": "AI Agent 工程师", "jd": "这是另一路生成的完整 JD 文本，足够长。"},
    )

    called = {"generate": False}

    def boom(**kwargs):
        called["generate"] = True
        raise AssertionError("命中缓存后不应再调用模型生成")

    monkeypatch.setattr(jobs, "generate_jd", boom)
    jobs.run_interview_plan_job(job_id)

    with env.Session() as db:
        row = db.query(InterviewPlanJob).filter_by(id=job_id).one()
        logs = (
            db.query(InterviewPlanJobLog)
            .filter_by(job_id=job_id)
            .order_by(InterviewPlanJobLog.id.asc())
            .all()
        )
        archive = db.query(InterviewArchive).filter_by(source_job_id=job_id).one()
    assert called["generate"] is False
    assert row.status == "done" and row.cache_hit is True
    assert row.reused_from_job_id == "other-worker-job"
    assert row.quota_refunded is True
    assert env.refunds == [1]
    assert "cache_hit" in [item.event for item in logs]
    assert archive.kind == "jd"


# ── 版本、事件日志、管理接口 ──


def test_versions_match_frontend_package_and_health_payload():
    pkg = Path(__file__).resolve().parents[2] / "frontend" / "package.json"
    expected = json.loads(pkg.read_text(encoding="utf-8"))["version"]
    assert versions.FALLBACK_APP_VERSION == expected
    payload = versions.version_payload()
    assert payload["appVersion"] == expected
    for key in (
        "apiCacheSchema",
        "objectCacheSchema",
        "eventLogSchema",
        "jobLogSchema",
        "interviewPlanPrompt",
        "interviewJdPrompt",
        "interviewResultSchema",
    ):
        assert payload[key]


def test_event_log_redacts_secrets_and_persists(env):
    cleaned = _clean_detail({"api_key": "sk-secret", "nested": {"password": "p"}, "ok": "x" * 800})
    assert cleaned["api_key"] == "<redacted>"
    assert cleaned["nested"]["password"] == "<redacted>"
    assert len(cleaned["ok"]) == 500

    with env.Session() as db:
        record_event(
            category="test",
            event="demo.created",
            message="hello",
            user_id=1,
            entity_type="demo",
            entity_id="d1",
            detail={"token": "secret", "count": 2},
            db=db,
        )
        row = db.query(SystemEventLog).one()
        assert row.category == "test" and row.event == "demo.created"
        assert row.detail["token"] == "<redacted>" and row.detail["count"] == 2
        assert row.schema_version == versions.EVENT_LOG_SCHEMA_VERSION


def test_admin_versions_and_event_logs_routes(env, monkeypatch):
    app = FastAPI()
    app.include_router(admin_router.router)
    app.dependency_overrides[admin_router.require_admin] = lambda: SimpleNamespace(id=9, role="admin")
    monkeypatch.setattr(admin_router, "SessionLocal", env.Session)

    with env.Session() as db:
        record_event(
            category="interview_archive",
            event="archive.created",
            message="新建档案",
            user_id=1,
            entity_type="interview_archive",
            entity_id="a1",
            db=db,
        )
        # 同时写入一条 AppSetting，验证指纹快照可从会话读取
        db.add(AppSetting(key="assistant_runtime_settings", value=json.dumps({"llm_usage_policy": "local_only"})))
        db.commit()

    client = TestClient(app)
    resp = client.get("/api/admin/versions")
    assert resp.status_code == 200
    assert resp.json()["appVersion"] == versions.app_version()

    resp = client.get("/api/admin/event-logs", params={"category": "interview_archive", "limit": 10})
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 1 and items[0]["event"] == "archive.created"
    assert items[0]["userId"] == 1

    # 会话内读取模型设置快照，不再额外建连查库
    with env.Session() as db:
        snapshot = gen_cache.load_runtime_settings_snapshot(db)
    assert snapshot.get("llm_usage_policy") == "local_only"