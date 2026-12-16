"""面试资料档案（JD / 题库 / 简历）回归测试。

覆盖：
- 手动保存三类档案、同内容去重、列表筛选分页、详情、删除；
- 严格按 user_id 隔离（跨用户查看/删除 404，列表互不可见）；
- 后台任务成功后自动归档，且删生成历史不会影响档案。
"""

from __future__ import annotations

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
from app.models import InterviewArchive, InterviewPlanJob, User
from app.services.interview_archives import archive_from_job_result
from app.services.interview_plan_jobs import delete_job_for_user


@pytest.fixture()
def archive_env():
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
                User(id=1, username="arc-u1", password_hash="x", role="member"),
                User(id=2, username="arc-u2", password_hash="x", role="member"),
            ]
        )
        db.commit()

    current = {"user": SimpleNamespace(id=1, role="member", username="arc-u1")}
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
    yield SimpleNamespace(Session=Session, client=client, current=current)


def test_manual_archives_dedupe_filter_detail_and_delete(archive_env):
    client = archive_env.client
    jd_text = "# AI Agent 开发工程师\n负责企业级 Agent 落地，要求熟悉 Python、FastAPI、RAG 与任务队列。"

    resp = client.post(
        "/api/interview/archives",
        json={
            "kind": "jd",
            "company": "示例公司",
            "role": "AI Agent 开发工程师",
            "salary": "20-30K",
            "jd": jd_text,
            "extra": "偏工程落地",
        },
    )
    assert resp.status_code == 201
    jd_item = resp.json()
    assert jd_item["kind"] == "jd" and jd_item["deduped"] is False
    assert jd_item["title"] == "AI Agent 开发工程师"
    assert jd_item["content"]["jd"] == jd_text
    assert jd_item["content"]["extra"] == "偏工程落地"
    assert jd_item["summary"]

    # 相同内容重复保存：复用已有档案，不产生第二条
    again = client.post(
        "/api/interview/archives",
        json={
            "kind": "jd",
            "company": "示例公司",
            "role": "AI Agent 开发工程师",
            "jd": jd_text,
            "extra": "偏工程落地",
        },
    )
    assert again.status_code == 201
    assert again.json()["id"] == jd_item["id"] and again.json()["deduped"] is True

    # 简历档案
    resume_text = "5 年海外项目经验，做过 FastAPI + Redis 后台任务队列与本地 LLM 推理链路。"
    resume_resp = client.post(
        "/api/interview/archives",
        json={
            "kind": "resume",
            "role": "AI Agent 开发工程师",
            "resume": resume_text,
            "fileName": "我的简历.md",
        },
    )
    assert resume_resp.status_code == 201
    resume_item = resume_resp.json()
    assert resume_item["title"] == "我的简历"
    assert resume_item["content"]["resume"] == resume_text
    assert "字符" in resume_item["summary"]

    # 题库（模拟面试计划）档案
    plan = {
        "title": "AI Agent 模拟面试题库",
        "company": "示例公司",
        "role": "AI Agent 开发工程师",
        "durationMinutes": 30,
        "questions": [{"question": "讲讲 P2 任务队列如何防丢"}, {"question": "如何设计重试退避"}],
        "strategy": "聚焦任务队列与工程落地",
        "quota": {"used": 3, "limit": 50},
    }
    bank_resp = client.post(
        "/api/interview/archives",
        json={"kind": "bank", "company": "示例公司", "role": "AI Agent 开发工程师", "plan": plan},
    )
    assert bank_resp.status_code == 201
    bank_item = bank_resp.json()
    assert bank_item["questionCount"] == 2 and bank_item["title"] == "AI Agent 模拟面试题库"
    assert "quota" not in bank_item["content"]["plan"]

    # 列表：默认倒序、不含正文；按 kind 过滤与分页
    listing = client.get("/api/interview/archives").json()
    assert listing["total"] == 3
    assert "content" not in listing["items"][0]
    jd_only = client.get("/api/interview/archives?kind=jd").json()
    assert jd_only["total"] == 1 and jd_only["items"][0]["id"] == jd_item["id"]
    paged = client.get("/api/interview/archives?limit=1&offset=1").json()
    assert paged["total"] == 3 and len(paged["items"]) == 1
    assert client.get("/api/interview/archives?kind=bad").status_code == 422

    # 详情带完整内容；跨用户不可见
    detail = client.get(f"/api/interview/archives/{jd_item['id']}").json()
    assert detail["content"]["jd"] == jd_text
    archive_env.current["user"] = SimpleNamespace(id=2, role="member", username="arc-u2")
    assert client.get("/api/interview/archives").json()["total"] == 0
    assert client.get(f"/api/interview/archives/{jd_item['id']}").status_code == 404
    assert client.delete(f"/api/interview/archives/{jd_item['id']}").status_code == 404

    # 本人删除后不可再查
    archive_env.current["user"] = SimpleNamespace(id=1, role="member", username="arc-u1")
    deleted = client.delete(f"/api/interview/archives/{jd_item['id']}")
    assert deleted.status_code == 200 and deleted.json()["deletedId"] == jd_item["id"]
    assert client.get(f"/api/interview/archives/{jd_item['id']}").status_code == 404
    assert client.get("/api/interview/archives").json()["total"] == 2


def test_archive_validation_rejects_invalid_payloads(archive_env):
    client = archive_env.client
    assert client.post("/api/interview/archives", json={"kind": "jd", "jd": "太短"}).status_code == 400
    assert client.post("/api/interview/archives", json={"kind": "bank", "plan": {}}).status_code == 400
    assert client.post("/api/interview/archives", json={"kind": "bank", "plan": {"questions": []}}).status_code == 400
    assert client.post("/api/interview/archives", json={"kind": "resume", "resume": "太短"}).status_code == 400
    assert client.post("/api/interview/archives", json={"kind": "video"}).status_code == 422


def test_auto_archive_from_job_is_idempotent_and_survives_job_delete(archive_env):
    Session = archive_env.Session
    with Session() as db:
        db.add(
            InterviewPlanJob(
                id="auto-job-1",
                user_id=1,
                kind="plan",
                status="done",
                stage="done",
                payload={"company": "自动归档公司", "role": "AI Agent 开发工程师", "duration_minutes": 30},
                result={"title": "自动归档题库", "questions": [{"question": "q1"}]},
                attempts=1,
            )
        )
        db.commit()
        result = {"title": "自动归档题库", "questions": [{"question": "q1"}], "quota": {"used": 1, "limit": 50}}
        payload = {"company": "自动归档公司", "role": "AI Agent 开发工程师", "duration_minutes": 30}
        row, deduped = archive_from_job_result(
            db, user_id=1, job_id="auto-job-1", kind="plan", payload=payload, result=result
        )
        assert deduped is False and row.kind == "bank" and row.source_job_id == "auto-job-1"
        assert "quota" not in row.content["plan"]
        again, deduped2 = archive_from_job_result(
            db, user_id=1, job_id="auto-job-1", kind="plan", payload=payload, result=result
        )
        assert deduped2 is True and again.id == row.id
        archive_id = row.id

        jd_row, jd_deduped = archive_from_job_result(
            db,
            user_id=1,
            job_id="auto-jd-1",
            kind="jd",
            payload={"company": "自动归档公司", "role": "AI Agent 开发工程师"},
            result={"jd": "# 自动归档 JD\n负责 Agent 开发与工程落地，要求熟悉 Python 与任务队列。", "sources": []},
        )
        assert jd_deduped is False and jd_row.kind == "jd" and jd_row.title == "自动归档 JD"

        # 删除生成历史不影响档案（档案独立表，不依赖任务外键）
        delete_job_for_user(db, 1, "auto-job-1")
        assert db.query(InterviewPlanJob).filter_by(id="auto-job-1").first() is None
        kept = db.query(InterviewArchive).filter_by(id=archive_id).first()
        assert kept is not None and kept.user_id == 1