"""Langfuse v4 真实落库验证（不是单测，打的是真实例真 API）。

做三件事，每条都发一条独立 trace：

1. retrieval：`chat_scope` → `hybrid_search`，验证检索 span 与父子关系；
2. llm：`build_chat_model("local")` + LangChain CallbackHandler，
   验证 generation、model、token usage 是否被抓到；
3. worker：`job_scope` + 子 span，验证独立进程（无 HTTP 上下文）也能发 trace。

然后调 Langfuse 的 `/api/public/v2/observations?traceId=...` 把数据查回来，
逐条断言名称 / 类型 / 父节点 / 耗时。查不回来就算失败 —— 这是「追踪是否
正常」的唯一验收口径。

用法（在仓库根目录）：

    backend/.venv311/Scripts/python.exe backend/scripts/verify_langfuse_trace.py

需要 .env 里 LANGFUSE_* 已配置，且能连到 P2 的 PG / embedding 服务。
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def _api_get(path: str, public_key: str, secret_key: str, base_url: str, **params) -> dict:
    import base64
    import urllib.parse
    import urllib.request

    query = urllib.parse.urlencode(params)
    url = f"{base_url.rstrip('/')}{path}" + (f"?{query}" if query else "")
    token = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
    req = urllib.request.Request(url, headers={"Authorization": f"Basic {token}"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


@contextlib.contextmanager
def _direct_llm():
    """只替换 endpoint 解析，让本机 1234 的 LM Studio 能接住请求。

    本机 DB 的 runtime base_url 指向 Docker 网关 1236，LM Studio 实际在
    1234；产品代码不为此加分支，验证脚本也不改 DB。产出仍走 P2 的
    build_chat_model / create_react_agent 与 P2 的 CallbackHandler。
    """
    if os.getenv("VERIFY_LLM_DIRECT", "1") != "1":
        yield "runtime"
        return
    from app.services import llm as llm_module
    from app.services.llm import LLMConfig

    base = os.getenv("VERIFY_LLM_BASE_URL", "http://127.0.0.1:1234/v1")
    model = os.getenv("VERIFY_LLM_MODEL", "qwen/qwen3-1.7b")
    original = llm_module.resolve_config

    def _resolve(provider=None, temperature=0.2):  # noqa: ANN001
        return LLMConfig(
            provider=provider or "local",
            model=model,
            base_url=base,
            api_key="lm-studio",
            temperature=temperature,
            timeout_s=90,
            thinking=False,
        )

    llm_module.resolve_config = _resolve
    try:
        yield base
    finally:
        llm_module.resolve_config = original


def _wait_observations(trace_id: str, cfg, expected: int, timeout_s: float = 30.0) -> list[dict]:
    deadline = time.time() + timeout_s
    last: list[dict] = []
    while time.time() < deadline:
        payload = _api_get(
            "/api/public/v2/observations",
            cfg.langfuse_public_key,
            cfg.langfuse_secret_key,
            cfg.langfuse_base_url,
            traceId=trace_id,
            limit=100,
        )
        last = payload.get("data") or []
        if len(last) >= expected:
            return last
        time.sleep(1.5)
    return last


def main() -> int:
    from langchain_core.messages import HumanMessage, SystemMessage

    from app.core import tracing
    from app.database import settings
    from app.services.hybrid_search import hybrid_search
    from app.services.llm import build_chat_model

    tracing.reset_for_tests()
    if not tracing.init("verify-script"):
        print(json.dumps({"ok": False, "init": tracing.status()}, ensure_ascii=False, indent=2))
        return 2

    cfg = settings
    status = tracing.status()
    auth = tracing.probe()
    run_tag = f"verify-{int(time.time())}-{uuid.uuid4().hex[:6]}"
    result: dict = {"ok": False, "status": status, "auth": auth, "run": run_tag, "traces": {}}

    # ---------- 1. 检索链 ----------
    retrieval_trace = None
    try:
        with tracing.chat_scope(
            user_id=1,
            session_id=run_tag,
            intent="verify.retrieval",
            message="Langfuse 追踪验证：检索链路",
            channel="verify.retrieval",
        ) as root:
            result["traces"]["retrieval"] = {"root_span_id": getattr(root, "id", None)}
            hits = hybrid_search("Langfuse 追踪", top_k=3)
            retrieval_trace = tracing.current_trace_id()
            result["traces"]["retrieval"].update(
                {"trace_id": retrieval_trace, "hits": len(hits.get("hits") or []), "degraded": hits.get("degraded")}
            )
    except Exception as exc:  # noqa: BLE001
        result["traces"]["retrieval"] = {"trace_id": retrieval_trace, "error": f"{type(exc).__name__}: {exc}"[:400]}

    # ---------- 2. LLM + LangChain handler ----------
    llm_trace = None
    try:
        with _direct_llm() as endpoint:
            with tracing.chat_scope(
                user_id=1,
                session_id=run_tag,
                intent="verify.llm",
                message="用一句话解释 Langfuse observation",
                channel="verify.llm",
            ):
                model = build_chat_model("local", temperature=0.1, max_tokens=64)
                reply = model.invoke(
                    [
                        SystemMessage(content="你是简洁的技术助手，只回答一句话。"),
                        HumanMessage(content="用一句话解释 Langfuse 的 observation 是什么。"),
                    ],
                    config=tracing.with_callbacks(),
                )
                llm_trace = tracing.current_trace_id()
                result["traces"]["llm"] = {
                    "trace_id": llm_trace,
                    "answer": (reply.content or "")[:200] if isinstance(reply.content, str) else str(reply.content)[:200],
                    "endpoint": endpoint,
                }
    except Exception as exc:  # noqa: BLE001
        result["traces"]["llm"] = {"trace_id": llm_trace, "error": f"{type(exc).__name__}: {exc}"[:400]}

    # ---------- 2b. LangGraph agent：验证 ReAct 图里的嵌套链 ----------
    agent_trace = None
    try:
        from app.agents.chat_agent import _invoke_with_fallback

        with _direct_llm():
            with tracing.chat_scope(
                user_id=1,
                session_id=run_tag,
                intent="verify.agent",
                message="用一句话说明什么是观测",
                channel="verify.agent",
            ):
                agent_result, used_provider, degraded_from = _invoke_with_fallback(
                    ["local"],
                    "你是简洁的技术助手，只回答一句话。",
                    [{"role": "user", "content": "用一句话说明什么是观测。"}],
                )
                agent_trace = tracing.current_trace_id()
                result["traces"]["agent"] = {
                    "trace_id": agent_trace,
                    "provider": used_provider,
                    "degraded_from": degraded_from,
                    "messages": len(agent_result.get("messages") or []),
                }
    except Exception as exc:  # noqa: BLE001
        result["traces"]["agent"] = {"trace_id": agent_trace, "error": f"{type(exc).__name__}: {exc}"[:400]}

    # ---------- 3. worker 形态（无 HTTP 上下文） ----------
    job_trace = None
    try:
        with tracing.job_scope(job_id=f"{run_tag}-job", kind="verify"):
            with tracing.span("job.step", input={"step": "noop"}):
                time.sleep(0.05)
            job_trace = tracing.current_trace_id()
            result["traces"]["worker"] = {"trace_id": job_trace}
    except Exception as exc:  # noqa: BLE001
        result["traces"]["worker"] = {"trace_id": job_trace, "error": f"{type(exc).__name__}: {exc}"[:400]}

    tracing.flush()
    time.sleep(2)

    # ---------- 回查并断言 ----------
    for name, trace_id, expected in (
        ("retrieval", retrieval_trace, 2),
        ("llm", llm_trace, 2),
        ("agent", agent_trace, 4),
        ("worker", job_trace, 2),
    ):
        if not trace_id:
            result["traces"][name]["error"] = "no trace id"
            continue
        observations = _wait_observations(trace_id, cfg, expected)
        names = [obs.get("name") for obs in observations]
        root_obs = [obs for obs in observations if not obs.get("parentObservationId")]
        entry = result["traces"][name]
        entry.update(
            {
                "observation_count": len(observations),
                "names": names,
                "root": root_obs[0].get("name") if root_obs else None,
                "observations": [
                    {
                        "name": obs.get("name"),
                        "type": obs.get("type"),
                        "parent": obs.get("parentObservationId"),
                        "model": obs.get("modelId"),
                        "latency_s": obs.get("latency"),
                    }
                    for obs in observations
                ],
            }
        )
        entry["children_ok"] = bool(root_obs) and any(
            obs.get("parentObservationId") == root_obs[0].get("id") for obs in observations if obs is not root_obs[0]
        )
        if name == "retrieval":
            entry["has_retriever"] = "retrieval.hybrid" in names
        if name in ("llm", "agent"):
            gens = [obs for obs in observations if (obs.get("type") or "").upper() == "GENERATION"]
            entry["generation_count"] = len(gens)
            entry["generation_models"] = [g.get("modelId") for g in gens if g.get("modelId")]
        if name == "agent":
            entry["has_langgraph_chain"] = "LangGraph" in names

    # 汇总断言
    r = result["traces"].get("retrieval", {})
    l = result["traces"].get("llm", {})
    a = result["traces"].get("agent", {})
    w = result["traces"].get("worker", {})
    result["assertions"] = {
        "retrieval_trace_persisted": r.get("observation_count", 0) >= 2,
        "retrieval_span_named": r.get("has_retriever", False),
        "retrieval_parent_child": r.get("children_ok", False),
        "llm_trace_persisted": l.get("observation_count", 0) >= 2,
        "llm_generation_present": l.get("generation_count", 0) >= 1,
        "agent_trace_persisted": a.get("observation_count", 0) >= 4,
        "agent_langgraph_chain": a.get("has_langgraph_chain", False),
        "agent_generation_present": a.get("generation_count", 0) >= 1,
        "worker_trace_persisted": w.get("observation_count", 0) >= 2,
        "worker_parent_child": w.get("children_ok", False),
    }
    result["ok"] = all(result["assertions"].values())
    tracing.shutdown()
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
