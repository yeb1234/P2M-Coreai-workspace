"""正文《视频标题》反向链接回归。"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import Video
from app.services.video_mentions import (
    normalize_video_title,
    resolve_mentioned_videos,
    score_title_match,
)


def _session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = Session()
    db.add_all(
        [
            Video(
                id=46366,
                title="27：对你的上级，做到4 点职业准则，就一定能成为职场赢家",
                filename="27.mp4",
                filepath="/tmp/27.mp4",
            ),
            Video(
                id=46635,
                title="30：加班，对于菜鸟不是坏事",
                filename="30.mp4",
                filepath="/tmp/30.mp4",
            ),
            Video(
                id=49772,
                title="269：Git工作流_工作方式示例",
                filename="269.mp4",
                filepath="/tmp/269.mp4",
            ),
            Video(
                id=49768,
                title="268：Git工作流_Git Flow是什么",
                filename="268.mp4",
                filepath="/tmp/268.mp4",
            ),
        ]
    )
    db.commit()
    return db


def test_normalized_title_ignores_space_and_punctuation():
    assert normalize_video_title("27：对你的上级，做到4 点职业准则") == "27对你的上级做到4点职业准则"
    assert score_title_match(
        "27：对你的上级，做到4点职业准则",
        "27：对你的上级，做到4 点职业准则，就一定能成为职场赢家",
    ) >= 80


def test_resolve_screenshot_titles_links_abbreviated_title():
    db = _session()
    try:
        answer = (
            "1. 《27：对你的上级，做到4点职业准则》 2:50-8:03\n"
            "2. 《30：加班，对于菜鸟不是坏事》 3:16-8:27\n"
            "3. 《269：Git工作流 工作方式示例》 0:00-1:41"
        )
        links = resolve_mentioned_videos(answer, db)
        assert [(item["text"], item["video_id"]) for item in links] == [
            ("《27：对你的上级，做到4点职业准则》", 46366),
            ("《30：加班，对于菜鸟不是坏事》", 46635),
            ("《269：Git工作流 工作方式示例》", 49772),
        ]
    finally:
        db.close()


def test_resolve_strips_time_inside_bracket_and_keeps_multiple_mentions():
    db = _session()
    try:
        answer = (
            "先看《30：加班，对于菜鸟不是坏事 3:16-8:27》，"
            "再看《27：对你的上级，做到4点职业准则》和《对你的上级，做到4点职业准则》。"
        )
        links = resolve_mentioned_videos(answer, db)
        assert [(item["text"], item["video_id"]) for item in links] == [
            ("《30：加班，对于菜鸟不是坏事 3:16-8:27》", 46635),
            ("《27：对你的上级，做到4点职业准则》", 46366),
            ("《对你的上级，做到4点职业准则》", 46366),
        ]
    finally:
        db.close()


def test_resolve_prefers_trusted_hit_for_ambiguous_short_title():
    db = _session()
    try:
        links = resolve_mentioned_videos(
            "推荐《Git工作流》",
            db,
            trusted_videos=[(49772, "269：Git工作流_工作方式示例")],
        )
        assert links == [{"text": "《Git工作流》", "video_id": 49772}]
    finally:
        db.close()


def test_resolve_skips_unmatched_or_too_short_titles():
    db = _session()
    try:
        assert resolve_mentioned_videos("《完全不存在的课程》和《AI》", db) == []
    finally:
        db.close()


def test_resolve_skips_already_stored_mentions_without_querying_db():
    """历史消息里已经存过链接的《标题》不应再次回表模糊匹配。"""

    class _NoQueryDb:
        def query(self, *args, **kwargs):  # noqa: D401 - 测试桩
            raise AssertionError("已存过的视频提及不应再查数据库")

    answer = (
        "先看《30：加班，对于菜鸟不是坏事 3:16-8:27》，"
        "再看《270：新的课程》。"
    )
    links = resolve_mentioned_videos(
        answer,
        _NoQueryDb(),
        skip_texts={"《30：加班，对于菜鸟不是坏事 3:16-8:27》", "《270：新的课程》"},
    )
    assert links == []