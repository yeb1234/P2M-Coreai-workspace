"""Langfuse tracing 的降级与脱敏单测。

真实落库验证不在这里（要连实例和 LLM），见
`backend/scripts/verify_langfuse_trace.py`。这里只保证两件事：
没配置时绝不外发、绝不抛错；配置了也绝不把密钥/正文原样送出去。

用 `unittest.mock.patch` 而不是 pytest fixture：仓库的
`scripts/run_unit_tests.py` 不依赖 pytest。
"""

from unittest.mock import patch

from app.core import tracing
from app.database import settings


def _reset():
    tracing.reset_for_tests()


def test_disabled_tracing_is_noop():
    _reset()
    with patch.object(settings, "langfuse_enabled", False):
        assert tracing.init("test") is False
        assert tracing.enabled() is False
        assert tracing.status()["reason"] == "disabled"

        with tracing.span("noop.span", input={"query": "x"}) as span:
            assert isinstance(span, tracing._NullSpan)
            span.update(output={"ok": True})

        config = {"recursion_limit": 12}
        assert tracing.with_callbacks(config) == {"recursion_limit": 12}
        assert tracing.current_trace_id() is None
        # 关闭时这些调用不能抛
        tracing.score_current("quality", 1)
        tracing.flush()
        tracing.shutdown()


def test_missing_keys_stays_off():
    _reset()
    with (
        patch.object(settings, "langfuse_enabled", True),
        patch.object(settings, "langfuse_public_key", ""),
        patch.object(settings, "langfuse_secret_key", ""),
    ):
        assert tracing.init("test") is False
        assert tracing.status()["reason"] == "missing_keys"
    _reset()


def test_trim_redacts_secrets():
    payload = {
        "password": "p@ssw0rd-should-not-leak",
        "authorization": "Bearer abcdefghijklmnop",
        "note": "普通笔记内容保留",
    }
    masked = tracing._trim(payload)
    assert masked["password"] != "p@ssw0rd-should-not-leak"
    assert masked["authorization"] != "Bearer abcdefghijklmnop"
    assert masked["note"] == "普通笔记内容保留"


def test_capture_content_false_hides_prompt():
    with patch.object(settings, "langfuse_capture_content", False):
        masked = tracing._mask(
            {
                "input": [{"role": "user", "content": "私人笔记全文"}],
                "output": "模型回答全文",
                "metadata": {"intent": "note.summary"},
                "model": "qwen3",
            }
        )
    assert masked["input"] == "[hidden]"
    assert masked["output"] == "[hidden]"
    assert masked["metadata"] == {"intent": "note.summary"}
    assert masked["model"] == "qwen3"


def test_handler_is_merged_into_langchain_config():
    _reset()
    sentinel = object()
    with (
        patch.object(tracing, "enabled", lambda: True),
        patch.object(tracing, "langchain_handler", lambda: sentinel),
    ):
        cfg = tracing.with_callbacks({"recursion_limit": 12})
        assert cfg["recursion_limit"] == 12
        assert cfg["callbacks"] == [sentinel]

        # 已有 callback 不能被覆盖
        cfg2 = tracing.with_callbacks({"callbacks": ["existing"]})
        assert cfg2["callbacks"] == ["existing", sentinel]
    _reset()
