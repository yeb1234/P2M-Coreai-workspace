"""本地 LLM 地址探测与 403 提示的回归测试。

背景：Strata 这类本地框架会把「桌面壳」和「推理引擎」拆成两个端口。
壳默认只监听 127.0.0.1（容器从 host.docker.internal 过来会 403），
引擎才对外提供 /v1。以前设置页把 403 一律报成「API Key 不正确」，
用户会一直去改 key，实际问题在端口。

这里不依赖真实服务：list_models 被替换成假的，只验证：
1. 候选地址能覆盖到引擎端口，并优先返回容器可用的地址；
2. 本地 403 的文案指向端口，而不是 key。
"""

from __future__ import annotations

import pytest

from app.schemas import AssistantLocalProbeCreate
from app.services.llm import describe_llm_error
from app.services.llm_client import OpenAICompatibleClient


def _forbidden() -> RuntimeError:
    return RuntimeError("OpenAI-compatible models API HTTP 403: Forbidden")


def test_local_403_points_at_loopback_port():
    text = describe_llm_error(
        _forbidden(),
        base_url="http://host.docker.internal:47831/v1",
        model="qwen4-35b-a3b-compact",
        hint="",
    )
    assert "127.0.0.1" in text
    assert "自动探测" in text
    # 不能再说「API Key 不正确」把人带偏
    assert "API Key 不正确" not in text


def test_external_403_keeps_auth_wording():
    text = describe_llm_error(
        _forbidden(),
        base_url="https://api.example.com/v1",
        model="deepseek-v4.1-flash-1017",
        hint="",
    )
    assert "鉴权失败" in text


@pytest.fixture()
def probe(monkeypatch):
    from app.routers import assistant as assistant_router

    def fake_list_models(self):
        if self.base_url.endswith(":47832/v1"):
            return ["qwen4-35b-a3b-compact"]
        raise _forbidden()

    monkeypatch.setattr(OpenAICompatibleClient, "list_models", fake_list_models)
    # 探测只读，不需要数据库里的密钥
    monkeypatch.setattr(assistant_router, "_resolve_api_key", lambda base_url, api_key: "")
    return assistant_router


def test_probe_candidates_cover_engine_port():
    from app.routers.assistant import _probe_candidates

    urls = _probe_candidates("http://127.0.0.1:47831/v1")
    assert "http://host.docker.internal:47832/v1" in urls
    assert "http://host.docker.internal:47831/v1" in urls
    # 同端口不能重复探测
    assert len(urls) == len(set(urls))


def test_probe_prefers_container_reachable_address(probe):
    result = probe.assistant_local_probe(
        AssistantLocalProbeCreate(base_url="http://127.0.0.1:47831/v1"),
        _admin=None,
    )
    assert result.best_base_url == "http://host.docker.internal:47832/v1"
    assert result.best_model == "qwen4-35b-a3b-compact"
    # 失败项也要带上人能看懂的原因
    failures = [item for item in result.items if not item.ok]
    assert failures
    assert any("只监听本机" in item.error for item in failures)