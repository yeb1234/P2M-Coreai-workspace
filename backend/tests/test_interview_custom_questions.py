"""把模拟面试生成题加入个人题库（新题收藏）回归测试。

覆盖：
- POST /api/interview/questions 写入新题区、字段归一化与幂等去重；
- 题库列表 / 元信息 / 详情 / 搜索对当前用户合并新题，新题排在静态题库之前；
- 严格按 user_id 隔离；缺少参考答案时 400。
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
from app.models import User
from app.services import interview_library


@pytest.fixture()
def bank_env():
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
                User(id=1, username="bank-u1", password_hash="x", role="member"),
                User(id=2, username="bank-u2", password_hash="x", role="member"),
            ]
        )
        db.commit()

    current = {"user": SimpleNamespace(id=1, role="member", username="bank-u1")}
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


def _payload(**overrides):
    base = {
        "question": "现场设计一个可幂等重放的面试题入库脚本，说明去重键和并发保护方案。",
        "title": "可幂等重放的入库脚本",
        "type": "场景",
        "difficulty": "高级",
        "referenceAnswer": "用题干归一化哈希做唯一键，数据库唯一约束兜底并发插入，冲突时返回已有题号。",
        "answerOutline": ["题干归一化", "唯一约束", "冲突回读"],
        "assess": ["去重键设计", "并发一致性"],
        "followUps": ["如果题干被改写了一个标点怎么办？"],
        "tags": ["幂等"],
        "why": "考察写入链路的一致性意识。",
        "company": "深圳某 AI 团队",
        "role": "AI Agent FDE",
        "planTitle": "FDE 模拟面试计划",
        "sourceJobId": "job-123",
    }
    base.update(overrides)
    return base


def test_add_question_and_merge_into_library(bank_env):
    client = bank_env.client
    base_total = interview_library.question_count()

    resp = client.post("/api/interview/questions", json=_payload())
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["created"] is True
    item = data["item"]
    qid = item["id"]
    assert qid.startswith("NEW-")
    assert item["source"] == "AI生成"
    assert item["group"] == "custom" and item["groupLabel"] == "新题收藏"
    assert item["track"] == "general"
    assert item["type"] == "scenario" and item["difficulty"] == "高级"
    assert item["answer"].startswith("用题干归一化哈希")
    assert item["rubric"] == ["去重键设计", "并发一致性"]
    assert item["followUps"] == ["如果题干被改写了一个标点怎么办？"]
    assert "深圳某 AI 团队" in item["tags"] and "AI Agent FDE" in item["tags"]
    assert item["contextNote"] == "考察写入链路的一致性意识。"
    assert item["zone"] == "new"

    # 同一题干换空白/换行再次加入：幂等返回已有题号
    again = client.post(
        "/api/interview/questions",
        json=_payload(question="  现场设计一个可幂等重放的面试题入库脚本，说明去重键和并发保护方案。  "),
    )
    assert again.status_code == 200
    assert again.json()["created"] is False
    assert again.json()["item"]["id"] == qid

    # 列表第一页第一道就是新题，且总数为静态题库 + 1
    page = client.get("/api/interview/questions", params={"limit": 5}).json()
    assert page["total"] == base_total + 1
    assert page["items"][0]["id"] == qid
    assert page["items"][0]["source"] == "AI生成"

    # 分组/source 过滤可选到新题
    filtered = client.get(
        "/api/interview/questions",
        params={"group": "custom", "source": "AI生成", "limit": 20},
    ).json()
    assert filtered["total"] == 1 and filtered["items"][0]["id"] == qid

    # 元信息合并计数与分组
    meta = client.get("/api/interview/library").json()
    assert meta["count"] == base_total + 1
    assert meta["groupCounts"]["custom"] == 1
    assert meta["groups"]["custom"] == "新题收藏"
    assert meta["sourceCounts"]["AI生成"] == 1

    # 详情与搜索都能命中新题
    detail = client.get(f"/api/interview/questions/{qid}")
    assert detail.status_code == 200
    assert detail.json()["question"] == _payload()["question"]
    searched = client.get("/api/interview/search", params={"q": "面试题入库脚本", "limit": 10}).json()
    assert any(row["id"] == qid for row in searched["questions"])

    # 用户 2 看不到用户 1 的新题；同题可以独立收入自己的题库
    bank_env.current["user"] = SimpleNamespace(id=2, role="member", username="bank-u2")
    other_page = client.get("/api/interview/questions", params={"limit": 5}).json()
    assert other_page["total"] == base_total
    assert all(row["id"] != qid for row in other_page["items"])
    assert client.get(f"/api/interview/questions/{qid}").status_code == 404
    other_add = client.post("/api/interview/questions", json=_payload())
    assert other_add.status_code == 200
    assert other_add.json()["created"] is True
    assert other_add.json()["item"]["id"] != qid


def test_add_question_validation_and_track_inference(bank_env):
    client = bank_env.client
    missing_answer = client.post("/api/interview/questions", json=_payload(referenceAnswer="", answerOutline=[]))
    assert missing_answer.status_code == 400

    too_short = client.post("/api/interview/questions", json=_payload(question="短"))
    assert too_short.status_code == 422

    code_resp = client.post(
        "/api/interview/questions",
        json=_payload(question="手写一个带过期时间的 LRU 缓存。", type="手写题", difficulty="压轴"),
    )
    assert code_resp.status_code == 200
    code_item = code_resp.json()["item"]
    assert code_item["track"] == "handwrite"
    assert code_item["type"] == "handwrite"
    assert code_item["difficulty"] == "压轴"