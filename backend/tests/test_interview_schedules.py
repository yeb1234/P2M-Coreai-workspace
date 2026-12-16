"""面试安排与复盘助手回归。

覆盖：
- 新建安排自动在 schedule_items 生成 event 时间块，并写入关键说明；
- 修改时间/取消/恢复会同步同一条日历项，不产生重复事件；
- 复盘一对一 upsert，保存后安排与日历项都置 completed；
- 用户隔离：列表、详情、修改、删除、复盘跨用户一律 404；
- 参数校验：轮次/状态/评分/时长/空公司/借用他人 JD 任务 id 均被拒绝。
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
from app.models import (
    InterviewPlanJob,
    InterviewReview,
    InterviewSchedule,
    ScheduleItem,
    User,
)
from app.services.api_cache import bump_api_cache


@pytest.fixture()
def schedule_env():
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
                User(id=1, username="sched-u1", password_hash="x", role="member"),
                User(id=2, username="sched-u2", password_hash="x", role="member"),
            ]
        )
        db.commit()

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
    bump_api_cache("interview_schedules", user_id=1)
    bump_api_cache("interview_schedules", user_id=2)
    client = TestClient(app)
    return SimpleNamespace(Session=Session, current=current, client=client)


def _user(user_id: int):
    return SimpleNamespace(id=user_id, role="member", username=f"sched-u{user_id}")


def _iso(value: datetime) -> str:
    return value.replace(second=0, microsecond=0).isoformat(timespec="seconds")


def _base_payload(**overrides):
    start = datetime.now().replace(hour=14, minute=0, second=0, microsecond=0) + timedelta(days=3)
    payload = {
        "company": "示例智能科技",
        "role": "AI Agent FDE 工程师",
        "salary": "25-35K",
        "jd_text": "负责制造业客户现场 Agent 交付，要求熟悉 Python、FastAPI、RAG 与任务队列。",
        "round_type": "second",
        "round_note": "技术交叉面",
        "has_senior_leader": True,
        "has_boss": True,
        "interviewer_names": "李总、王工",
        "meeting_mode": "onsite",
        "location": "深圳南山科技园",
        "scheduled_at": _iso(start),
        "duration_minutes": 90,
        "notes": "带作品集和三份项目架构图",
    }
    payload.update(overrides)
    return payload, start


def test_create_schedule_creates_linked_calendar_item_and_isolates_users(schedule_env):
    Session = schedule_env.Session
    client = schedule_env.client
    payload, start = _base_payload()

    resp = client.post("/api/interview/schedules", json=payload)
    assert resp.status_code == 201, resp.text
    created = resp.json()
    assert created["company"] == "示例智能科技"
    assert created["roundLabel"] == "二面"
    assert created["meetingModeLabel"] == "现场面试"
    assert created["endsAt"] == _iso(start + timedelta(minutes=90))
    assert created["calendarLinked"] is True
    assert created["calendarItemId"]
    assert created["needsReview"] is False
    assert created["review"] is None

    with Session() as db:
        item = db.query(ScheduleItem).filter_by(id=created["calendarItemId"]).one()
        assert item.user_id == 1
        assert item.type == "event"
        assert item.priority == "high"
        assert item.status == "pending"
        assert item.start_at == start
        assert item.due_at == start + timedelta(minutes=90)
        assert item.deleted_at is None
        assert "二面" in item.title and "示例智能科技" in item.title
        assert "高层领导" in item.description and "老板" in item.description
        assert "深圳南山科技园" in item.description
        assert "JD 摘要" in item.description

    # 本人可查列表与详情
    listed = client.get("/api/interview/schedules").json()["items"]
    assert [row["id"] for row in listed] == [created["id"]]
    assert client.get(f"/api/interview/schedules/{created['id']}").status_code == 200

    # 换用户 2：列表看不到、详情/修改/复盘/删除全部 404
    schedule_env.current["user"] = _user(2)
    assert client.get("/api/interview/schedules").json()["items"] == []
    assert client.get(f"/api/interview/schedules/{created['id']}").status_code == 404
    assert client.patch(
        f"/api/interview/schedules/{created['id']}",
        json={"company": "篡改公司"},
    ).status_code == 404
    assert client.put(
        f"/api/interview/schedules/{created['id']}/review",
        json={"result": "passed"},
    ).status_code == 404
    assert client.delete(f"/api/interview/schedules/{created['id']}").status_code == 404


def test_update_cancel_restore_and_resync_keep_single_calendar_item(schedule_env):
    Session = schedule_env.Session
    client = schedule_env.client
    payload, start = _base_payload()
    created = client.post("/api/interview/schedules", json=payload).json()
    schedule_id = created["id"]
    calendar_id = created["calendarItemId"]

    next_start = start + timedelta(days=1, hours=2)
    resp = client.patch(
        f"/api/interview/schedules/{schedule_id}",
        json={
            "scheduled_at": _iso(next_start),
            "duration_minutes": 45,
            "round_type": "final",
            "has_boss": False,
        },
    )
    assert resp.status_code == 200, resp.text
    updated = resp.json()
    assert updated["calendarItemId"] == calendar_id
    assert updated["roundLabel"] == "终面"
    assert updated["hasBoss"] is False
    assert updated["endsAt"] == _iso(next_start + timedelta(minutes=45))

    with Session() as db:
        assert db.query(ScheduleItem).filter_by(user_id=1).count() == 1
        item = db.query(ScheduleItem).filter_by(id=calendar_id).one()
        assert item.start_at == next_start
        assert item.due_at == next_start + timedelta(minutes=45)
        assert "终面" in item.title
        assert "老板" not in item.description.split("出席：", 1)[1].split("\n", 1)[0]

    cancelled = client.patch(
        f"/api/interview/schedules/{schedule_id}",
        json={"status": "cancelled"},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["calendarLinked"] is False
    with Session() as db:
        assert db.query(ScheduleItem).filter_by(id=calendar_id).one().deleted_at is not None

    restored = client.patch(
        f"/api/interview/schedules/{schedule_id}",
        json={"status": "scheduled"},
    )
    assert restored.status_code == 200
    assert restored.json()["calendarLinked"] is True
    with Session() as db:
        assert db.query(ScheduleItem).filter_by(id=calendar_id).one().deleted_at is None

    # 模拟用户在周历里误删了时间块，再点「重新同步」应恢复同一条日历项
    with Session() as db:
        item = db.query(ScheduleItem).filter_by(id=calendar_id).one()
        item.deleted_at = datetime.now()
        db.commit()
    resynced = client.post(f"/api/interview/schedules/{schedule_id}/sync-calendar")
    assert resynced.status_code == 200
    assert resynced.json()["calendarLinked"] is True
    with Session() as db:
        assert db.query(ScheduleItem).filter_by(id=calendar_id).one().deleted_at is None
        assert db.query(ScheduleItem).filter_by(user_id=1).count() == 1


def test_review_upsert_completes_schedule_and_delete_cleans_history(schedule_env):
    Session = schedule_env.Session
    client = schedule_env.client
    payload, _ = _base_payload()
    created = client.post("/api/interview/schedules", json=payload).json()
    schedule_id = created["id"]
    calendar_id = created["calendarItemId"]

    review_payload = {
        "result": "passed",
        "overall_rating": 4,
        "difficulty_rating": 3,
        "questions_asked": "Agent 如何做幂等？\nRAG 召回效果怎么评估？",
        "went_well": "项目指标讲清楚了",
        "went_poorly": "成本估算不够细",
        "interviewer_feedback": "期望下一轮能看到团队协作细节",
        "next_actions": "补一版成本模型，准备二面项目深挖",
        "follow_up_at": _iso(datetime.now() + timedelta(days=2)),
    }
    resp = client.put(f"/api/interview/schedules/{schedule_id}/review", json=review_payload)
    assert resp.status_code == 200, resp.text
    done = resp.json()
    assert done["status"] == "completed"
    assert done["review"]["result"] == "passed"
    assert done["review"]["resultLabel"] == "通过"
    assert done["review"]["overallRating"] == 4
    assert done["review"]["difficultyRating"] == 3
    review_id = done["review"]["id"]

    with Session() as db:
        assert db.query(InterviewReview).filter_by(schedule_id=schedule_id).count() == 1
        item = db.query(ScheduleItem).filter_by(id=calendar_id).one()
        assert item.status == "completed"
        assert item.completed_at is not None

    # 再次保存复盘应覆盖同一条，不新增第二条
    resp2 = client.put(
        f"/api/interview/schedules/{schedule_id}/review",
        json={"result": "pending", "overall_rating": 3, "difficulty_rating": 4, "next_actions": "等 HR 通知"},
    )
    assert resp2.status_code == 200
    second = resp2.json()
    assert second["review"]["id"] == review_id
    assert second["review"]["result"] == "pending"
    assert second["review"]["wentWell"] == ""
    assert second["status"] == "completed"
    with Session() as db:
        assert db.query(InterviewReview).filter_by(schedule_id=schedule_id).count() == 1

    # 删除安排：安排与复盘都清掉，日历项软删保留可回滚记录
    delete_resp = client.delete(f"/api/interview/schedules/{schedule_id}")
    assert delete_resp.status_code == 200
    with Session() as db:
        assert db.query(InterviewSchedule).count() == 0
        assert db.query(InterviewReview).count() == 0
        item = db.query(ScheduleItem).filter_by(id=calendar_id).one()
        assert item.deleted_at is not None


def test_validation_and_jd_job_ownership(schedule_env):
    Session = schedule_env.Session
    client = schedule_env.client

    # 用户 2 的 JD 任务，用户 1 不能拿来关联
    with Session() as db:
        db.add(
            InterviewPlanJob(
                id="jd-user2",
                user_id=2,
                kind="jd",
                status="done",
                stage="done",
                payload={"role": "AI Agent"},
                result={"jd": "岗位 JD 文本"},
            )
        )
        db.add(
            InterviewPlanJob(
                id="jd-user1",
                user_id=1,
                kind="jd",
                status="done",
                stage="done",
                payload={"role": "AI Agent"},
                result={"jd": "岗位 JD 文本"},
            )
        )
        db.commit()

    payload, _ = _base_payload(jd_job_id="jd-user2")
    assert client.post("/api/interview/schedules", json=payload).status_code == 422

    payload, _ = _base_payload(jd_job_id="jd-user1")
    ok = client.post("/api/interview/schedules", json=payload)
    assert ok.status_code == 201
    assert ok.json()["jdJobId"] == "jd-user1"

    # 字段级校验
    bad_round, _ = _base_payload(round_type="campus")
    assert client.post("/api/interview/schedules", json=bad_round).status_code == 422

    short_duration, _ = _base_payload(duration_minutes=10)
    assert client.post("/api/interview/schedules", json=short_duration).status_code == 422

    no_time, _ = _base_payload()
    no_time.pop("scheduled_at")
    assert client.post("/api/interview/schedules", json=no_time).status_code == 422

    blank_company, _ = _base_payload(company="   ")
    assert client.post("/api/interview/schedules", json=blank_company).status_code == 422

    schedule_id = ok.json()["id"]
    assert client.put(
        f"/api/interview/schedules/{schedule_id}/review",
        json={"result": "passed", "overall_rating": 6},
    ).status_code == 422
    assert client.put(
        f"/api/interview/schedules/{schedule_id}/review",
        json={"result": "unknown"},
    ).status_code == 422
    assert client.patch(
        f"/api/interview/schedules/{schedule_id}",
        json={"status": "archived"},
    ).status_code == 422