"""DeepSeek 上下文缓存用量的解析测试。

不同 LangChain/OpenAI 兼容层会把 `prompt_cache_hit_tokens` 放在不同位置；
这里锁住解析优先级，避免埋点把命中 token 记成 0，或者重复累加。
"""

from langchain_core.messages import AIMessage

from app.agents.chat_agent import (
    _cache_hit_rate,
    _cache_usage_of,
    _with_turn_time,
    build_system_prompt,
    AgentContext,
)


def test_prompt_keeps_stable_tool_contract_before_volatile_context(monkeypatch):
    """system 不装分钟级时间；页面上下文之前必须是工具契约。"""
    import app.agents.chat_agent as chat
    import app.services.memory as memory

    class _DummySession:
        def close(self):
            return None

    monkeypatch.setattr(chat, "SessionLocal", lambda: _DummySession())
    monkeypatch.setattr(chat, "get_profile_data", lambda *args, **kwargs: {})
    monkeypatch.setattr(chat, "profile_summary_text", lambda *args, **kwargs: "画像")
    monkeypatch.setattr(chat, "memory_text", lambda *args, **kwargs: "")
    monkeypatch.setattr(chat, "active_path_text", lambda *args, **kwargs: "")
    monkeypatch.setattr(memory, "read_user_settings", lambda *args, **kwargs: ({}, {}))

    ctx = AgentContext(
        session_id="cache-prefix-test",
        user_id=1,
        page_context="当前在面试题库页面",
        intent=chat._QUESTION_ANSWER_INTENT,
    )
    prompt = build_system_prompt(ctx)

    assert prompt.index("## 个人动作工具") < prompt.index("## 当前页面上下文")
    assert prompt.index("本轮意图：问题解答") < prompt.index("## 当前页面上下文")
    # 当前时间若在 system 里，每分钟都会改写前缀并打掉后面的历史。
    assert "## 当前时间" not in prompt

    turn = _with_turn_time("这题怎么答？")
    assert turn.index("## 当前时间") < turn.index("## 用户问题")
    assert turn.endswith("这题怎么答？")


def _message(
    *,
    input_tokens: int = 0,
    response_metadata: dict | None = None,
    input_token_details: dict | None = None,
) -> AIMessage:
    usage = {
        "input_tokens": input_tokens,
        "output_tokens": 10,
        "total_tokens": input_tokens + 10,
    }
    if input_token_details is not None:
        usage["input_token_details"] = input_token_details
    return AIMessage(
        content="ok",
        usage_metadata=usage,
        response_metadata=response_metadata or {},
    )


def test_reads_deepseek_native_hit_and_miss_fields():
    message = _message(
        input_tokens=1000,
        response_metadata={
            "token_usage": {
                "prompt_cache_hit_tokens": 800,
                "prompt_cache_miss_tokens": 200,
            }
        },
    )

    assert _cache_usage_of([message]) == (800, 200)


def test_reads_prompt_tokens_details_cached_tokens_as_hit():
    message = _message(
        input_tokens=1000,
        response_metadata={
            "token_usage": {
                "prompt_tokens_details": {"cached_tokens": 300},
            }
        },
    )

    assert _cache_usage_of([message]) == (300, 700)


def test_reads_langchain_input_token_details_cache_read():
    message = _message(
        input_tokens=1000,
        input_token_details={"cache_read": 400},
    )

    assert _cache_usage_of([message]) == (400, 600)


def test_without_cache_metadata_counts_all_input_as_miss():
    message = _message(input_tokens=1000)

    assert _cache_usage_of([message]) == (0, 1000)


def test_sums_multiple_model_calls_without_double_counting():
    first = _message(
        input_tokens=1000,
        response_metadata={
            "token_usage": {
                "prompt_cache_hit_tokens": 600,
                "prompt_cache_miss_tokens": 400,
            }
        },
    )
    second = _message(
        input_tokens=500,
        input_token_details={"cache_read": 200},
    )

    assert _cache_usage_of([first, second]) == (800, 700)


def test_hit_rate_handles_zero_input():
    assert _cache_hit_rate(0, 0) == 0.0
    assert _cache_hit_rate(800, 200) == 0.8
