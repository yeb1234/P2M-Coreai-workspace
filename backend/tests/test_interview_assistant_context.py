"""面试 Agent 助手的屏幕上下文与知识库接入回归测试。

覆盖：
- 面试页上的口语追问（如「第二题咋回事」）即使意图识别为空/chat，也强制走面试教练；
- 页面上下文里的生成计划清单不被 2200 字旧上限截断；
- 项目状态知识库工具、题库详情的项目真实状态注入；
- 个人面试档案检索工具按当前登录用户严格隔离。
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.agents.chat_agent as chat
import app.agents.tools as tools
from app.database import Base
from app.models import InterviewArchive, User
from app.services.interview_library import get_question
from app.services.interview_projects import project_profile_count


def test_interview_page_forces_coach_intent_and_keeps_full_plan_context(monkeypatch):
    class _DummySession:
        def close(self):
            return None

    monkeypatch.setattr(chat, "SessionLocal", lambda: _DummySession())
    monkeypatch.setattr(chat, "get_profile_data", lambda *args, **kwargs: {})
    monkeypatch.setattr(chat, "profile_summary_text", lambda *args, **kwargs: "画像")
    monkeypatch.setattr(chat, "memory_text", lambda *args, **kwargs: "")
    monkeypatch.setattr(chat, "active_path_text", lambda *args, **kwargs: "")
    import app.services.memory as memory

    monkeypatch.setattr(memory, "read_user_settings", lambda *args, **kwargs: ({}, {}))

    page_context = (
        "当前页面：面试题库\n"
        "当前标签：AI 面试计划\n"
        "[当前生成计划题目清单（页面正在显示）]\n"
        "第1题｜项目追问｜高级｜约6分钟\n"
        "题干：P12 的 S1–S8 闸门怎么实现？\n"
        "第2题｜项目追问｜高级｜约5分钟\n"
        "题干：P12 多 Agent 交叉评审为什么不做单 Agent 自审？\n"
        + "补充说明：" + ("证" * 3000) + "\n末尾标记"
    )
    ctx = chat.AgentContext(
        session_id="interview-plan-context-test",
        user_id=1,
        page_context=page_context,
        intent="chat",
    )

    assert chat._effective_intent(ctx) == "interview-question"
    prompt = chat.build_system_prompt(ctx)
    assert "当前生成计划题目清单" in prompt
    assert "第2题｜项目追问" in prompt
    assert "末尾标记" in prompt  # 超过旧 2200 字上限的生成计划内容仍然保留
    assert "不要反问是哪道题" in prompt
    assert "get_project_status" in prompt
    assert "search_my_interview_archives" in prompt

    # 明确要求保存笔记时，不能被面试页兜底抢走
    note_ctx = chat.AgentContext(
        session_id="note-test",
        user_id=1,
        page_context="当前页面：面试题库",
        intent="note-save",
    )
    assert chat._effective_intent(note_ctx) == "note-save"

    # 显式联网搜索不能被面试页兜底吞掉，提示词要明确要求先调用 web_search
    web_ctx = chat.AgentContext(
        session_id="web-search-test",
        user_id=1,
        page_context="当前页面：面试题库",
        intent="web-search",
    )
    assert chat._effective_intent(web_ctx) == "web-search"
    web_prompt = chat.build_system_prompt(web_ctx)
    assert "本轮意图：联网搜索" in web_prompt
    assert "必须先调用 web_search" in web_prompt
    assert "不可信外部" in web_prompt


def test_project_status_knowledge_and_question_detail_have_real_project_state():
    assert project_profile_count() >= 23
    text = tools.get_project_status.invoke({"project_id": "P12"})
    assert "P12" in text
    assert "当前状态与真实证据" in text
    assert "不能吹的边界" in text

    matched = tools.get_project_status.invoke({"query": "多 Agent 交叉"})
    assert "P12" in matched

    question = get_question("X-PROJ-05")
    assert question is not None
    detail = tools.get_interview_question.invoke({"question_id": "X-PROJ-05", "include_answer": False})
    assert "我的项目真实状态" in detail
    assert "不能吹的边界" in detail


def test_personal_interview_archive_tool_is_user_isolated(monkeypatch):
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
                User(id=1, username="ctx-u1", password_hash="x", role="member"),
                User(id=2, username="ctx-u2", password_hash="x", role="member"),
            ]
        )
        db.add_all(
            [
                InterviewArchive(
                    id="own-bank",
                    user_id=1,
                    kind="bank",
                    title="我的 P12 题库",
                    company="测试公司",
                    role="AI Agent 开发",
                    summary="2 道题",
                    content={
                        "plan": {
                            "title": "我的 P12 题库",
                            "questions": [
                                {
                                    "order": 1,
                                    "typeLabel": "项目追问",
                                    "difficulty": "高级",
                                    "minutes": 5,
                                    "question": "P12 多 Agent 交叉评审是怎么落地的？",
                                    "why": "确认真实设计",
                                    "assess": ["职责隔离"],
                                    "referenceAnswer": "评审 Agent 交叉检查证据。",
                                },
                                {
                                    "order": 2,
                                    "typeLabel": "常规题",
                                    "difficulty": "中级",
                                    "minutes": 4,
                                    "question": "Redis 分布式锁怎么续期？",
                                    "referenceAnswer": "看门狗定时续租。",
                                },
                            ],
                        }
                    },
                    content_hash="h-own",
                ),
                InterviewArchive(
                    id="other-bank",
                    user_id=2,
                    kind="bank",
                    title="别人的题库",
                    summary="1 道题",
                    content={
                        "plan": {
                            "title": "别人的题库",
                            "questions": [
                                {
                                    "order": 1,
                                    "question": "多 Agent 隔离怎么测？",
                                    "referenceAnswer": "不是当前用户的数据。",
                                }
                            ],
                        }
                    },
                    content_hash="h-other",
                ),
            ]
        )
        db.commit()

    monkeypatch.setattr(tools, "SessionLocal", Session)
    try:
        tools.set_tool_user(None)
        anonymous = tools.search_my_interview_archives.invoke({"query": "多 Agent"})
        assert "需要登录" in anonymous

        tools.set_tool_user(1)
        own = tools.search_my_interview_archives.invoke({"query": "多 Agent"})
        assert "我的 P12 题库" in own
        assert "别人的题库" not in own
        detail = tools.search_my_interview_archives.invoke({"archive_id": "own-bank", "query": "第二题"})
        assert "第2题" in detail
        assert "Redis 分布式锁" in detail

        cross = tools.search_my_interview_archives.invoke({"archive_id": "other-bank"})
        assert "没有找到" in cross or "不属于当前登录用户" in cross
    finally:
        tools.set_tool_user(None)