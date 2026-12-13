"""会话窗口与压缩边界测试。

压缩不会删除原文，只把 `summary_upto_message_id` 之前的消息记进摘要；
读取时必须跳过已摘要消息，否则同一段历史会被重复塞进 prompt，
每轮前缀也会右移，DeepSeek 上下文缓存无法连续命中。
"""

from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import ChatMessage, ChatSession
from app.services.memory import maybe_compress, load_conversation


def _make_db():
    engine = create_engine("sqlite://")
    ChatSession.__table__.create(engine)
    ChatMessage.__table__.create(engine)
    return Session(engine)


def _add_session(db: Session, *, message_count: int, summary_upto: str | None = None):
    base = datetime(2026, 1, 1, 0, 0, 0)
    db.add(
        ChatSession(
            id="cache-window",
            title="缓存窗口测试",
            summary="旧摘要" if summary_upto else None,
            summary_upto_message_id=summary_upto,
            message_count=message_count,
        )
    )
    db.add_all(
        [
            ChatMessage(
                id=f"202601010000000000000{index:02d}",
                session_id="cache-window",
                role="user" if index % 2 else "assistant",
                content=f"消息 {index}",
                created_at=base + timedelta(seconds=index),
            )
            for index in range(1, message_count + 1)
        ]
    )
    db.commit()


def test_load_conversation_skips_summarized_messages():
    db = _make_db()
    try:
        _add_session(db, message_count=5, summary_upto="20260101000000000000002")
        conversation = load_conversation(db, "cache-window", recent_limit=10)

        assert conversation.summary == "旧摘要"
        assert [item["content"] for item in conversation.messages] == [
            "消息 3",
            "消息 4",
            "消息 5",
        ]
        assert conversation.total_messages == 5
    finally:
        db.close()


def test_maybe_compress_does_not_recompress_summarized_history(monkeypatch):
    db = _make_db()
    try:
        # 40 条里前 16 条已进摘要，pending=24，未超过 32 条阈值。
        _add_session(db, message_count=40, summary_upto="20260101000000000000016")

        def _unexpected_call(*args, **kwargs):
            raise AssertionError("pending 未超过阈值时不应再调用摘要模型")

        monkeypatch.setattr("app.services.llm.build_chat_model", _unexpected_call)

        assert maybe_compress(db, "cache-window") is False
    finally:
        db.close()


def test_maybe_compress_only_summarizes_pending_and_advances_pointer(monkeypatch):
    db = _make_db()
    try:
        _add_session(db, message_count=50, summary_upto="20260101000000000000016")

        class _FakeModel:
            def invoke(self, prompt):
                assert "消息 17" in prompt
                assert "消息 16" not in prompt
                return type("_Reply", (), {"content": "新摘要"})()

        monkeypatch.setattr(
            "app.services.llm.build_chat_model",
            lambda *args, **kwargs: _FakeModel(),
        )

        assert maybe_compress(db, "cache-window") is True

        session = db.query(ChatSession).filter(ChatSession.id == "cache-window").one()
        assert session.summary == "新摘要"
        # pending 34 条，保留最后 16 条，指针推进到第 34 条。
        assert session.summary_upto_message_id == "20260101000000000000034"

        conversation = load_conversation(db, "cache-window", recent_limit=32)
        assert len(conversation.messages) == 16
        assert conversation.messages[0]["content"] == "消息 35"
    finally:
        db.close()


def test_first_compression_accepts_null_pointer(monkeypatch):
    db = _make_db()
    try:
        _add_session(db, message_count=40, summary_upto=None)

        class _FakeModel:
            def invoke(self, prompt):
                return type("_Reply", (), {"content": "首次摘要"})()

        monkeypatch.setattr(
            "app.services.llm.build_chat_model",
            lambda *args, **kwargs: _FakeModel(),
        )

        assert maybe_compress(db, "cache-window") is True
        session = db.query(ChatSession).filter(ChatSession.id == "cache-window").one()
        assert session.summary == "首次摘要"
        assert session.summary_upto_message_id == "20260101000000000000024"
    finally:
        db.close()
