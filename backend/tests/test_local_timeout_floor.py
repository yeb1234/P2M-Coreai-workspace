"""测试阶段本地模型超时下限回归。

业务层很多地方写死了 45s / 90s / 230s 的本地超时；测试阶段这些超时不能
比全局下限还短，否则 120 分钟面试计划这类长输出会被提前掐断。
"""

from __future__ import annotations

from app.services import llm


def _local_config(timeout_s: int) -> llm.LLMConfig:
    return llm.LLMConfig(
        provider="local",
        model="qwen4-35b-a3b-compact",
        base_url="http://127.0.0.1:47832/v1",
        api_key="local-key",
        temperature=0.1,
        timeout_s=timeout_s,
        thinking=False,
    )


def test_local_short_explicit_timeout_is_lifted_to_runtime_timeout(monkeypatch):
    monkeypatch.setattr(llm, "resolve_config", lambda *a, **k: _local_config(600))
    model = llm.build_chat_model("local", timeout_s=45, max_tokens=1800)
    assert model.request_timeout == 600
    assert model.max_tokens == 1800


def test_local_larger_explicit_timeout_is_kept(monkeypatch):
    monkeypatch.setattr(llm, "resolve_config", lambda *a, **k: _local_config(600))
    model = llm.build_chat_model("local", timeout_s=900)
    assert model.request_timeout == 900


def test_local_timeout_never_below_test_floor(monkeypatch):
    monkeypatch.setattr(llm, "resolve_config", lambda *a, **k: _local_config(60))
    model = llm.build_chat_model("local", timeout_s=45)
    assert model.request_timeout == llm.LOCAL_TEST_TIMEOUT_FLOOR_S


def test_external_timeout_is_not_raised_by_local_floor(monkeypatch):
    cfg = llm.LLMConfig(
        provider="external",
        model="deepseek-v4.1-flash",
        base_url="https://discovery-api.example.org/v1",
        api_key="external-key",
        temperature=0.1,
        timeout_s=120,
        thinking=True,
    )
    monkeypatch.setattr(llm, "resolve_config", lambda *a, **k: cfg)
    model = llm.build_chat_model("external", timeout_s=75)
    assert model.request_timeout == 75