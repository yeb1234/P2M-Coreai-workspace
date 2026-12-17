# Langfuse v4 追踪接入

> 状态：现行（2026-11-30 实测落库）
>
> 实例：自托管 Langfuse `4.88.0`（`http://127.0.0.1:1275`，P5 那套 `p5-langfuse`）
> 项目：`p2-media`（project id `cmx3bwihj000hpb07kqsedkt3`）
> SDK：`langfuse==4.18.0`（Python，OpenTelemetry 模型）

## 为什么是 v4，而不是「装个 SDK 就完事」

Langfuse Cloud 从 2026-11-16 起只支持 v4；Python SDK v5 又要求自托管服务端
≥ 4.59。本机实例是 4.88，SDK v4 同时兼容 3.63+ 与 v4，所以选 **SDK v4 +
服务端 v4**，换环境时不用跟着升级服务端。

v4 的数据模型和 v3 不一样：

- **observations-first**：`user_id` / `session_id` / `tags` / `metadata` 挂在
  每条 observation 上，用 `propagate_attributes()` 传播；
- 不再默认导出所有 span，只保留显式的 span、LLM、工具与检索；
- 同一实例可以放多个项目，P2 用独立项目 + 项目级 key，和 P1 / P12 的
  做法一致。

## 代码结构

只有一个入口模块：`backend/app/core/tracing.py`。业务代码不直接 import
`langfuse`，只认下面这几个函数：

| 函数 | 用途 |
|---|---|
| `init(service)` | 进程启动时初始化；返回是否真正启用 |
| `enabled()` / `status()` | 是否启用、原因、host、environment、SDK 版本 |
| `chat_scope(...)` | 一轮对话的根 observation + user/session/trace 属性 |
| `job_scope(...)` | worker 任务根 observation（无 HTTP 上下文） |
| `span(name, as_type=...)` | 显式子 span（检索、工具、阶段） |
| `with_callbacks(config)` | 把 LangChain `CallbackHandler` 合并进 LangGraph 的 config |
| `score_current(...)` | 给当前 trace 打分（用户反馈 / 自动评估） |
| `flush()` / `shutdown()` | 刷缓冲区、进程退出 |

注入点：

| 位置 | 行为 |
|---|---|
| `app/main.py` | 模块导入期 `init("backend")`；lifespan 退出 `shutdown()` |
| `app/worker.py` | `main()` 里 `init("worker")`；停止前 `shutdown()` |
| `app/agents/chat_agent.py` | `run_chat` / `stream_chat` 外层 `chat_scope`；`agent.invoke` / `astream` 的 config 合并 handler |
| `app/services/langchain_chat.py` | 旧版 `chat_with_memory` 同样包 `chat_scope` + handler |
| `app/services/hybrid_search.py` | `hybrid_search` 外层 `retrieval.hybrid` retriever span |
| `app/services/ai_job_tasks.py` | `run_ai_job_task` 外层 `job.ai_job` span |

`hybrid_search` 内部三路召回跑在自定义线程池里，**span 只建在调用线程**。
线程池不继承 contextvars，在池内建 span 会断掉父子关系，这一点在实现时
已经避开。

## 配置

`.env`（本地 venv 直跑）：

```ini
LANGFUSE_ENABLED=true
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=http://127.0.0.1:1275
LANGFUSE_ENVIRONMENT=p2-media
LANGFUSE_CAPTURE_CONTENT=true
LANGFUSE_TIMEOUT_S=5
```

容器里 `127.0.0.1` 是容器自己，compose 会覆盖成
`http://host.docker.internal:1275`（`extra_hosts` 已声明 host-gateway）。
Lite 用 `LANGFUSE_ENVIRONMENT=p2-lite`，云上连不回本机就保持
`LANGFUSE_ENABLED=false`。

| 变量 | 默认 | 说明 |
|---|---|---|
| `LANGFUSE_ENABLED` | `false` | 关闭时零网络、零异常 |
| `LANGFUSE_BASE_URL` | `http://127.0.0.1:1275` | 自托管地址 |
| `LANGFUSE_ENVIRONMENT` | 空 → `p2-media` / `p2-lite` | 同一实例里区分部署形态 |
| `LANGFUSE_CAPTURE_CONTENT` | `true` | false 时 input/output/messages 只留 `[hidden]` |
| `LANGFUSE_SAMPLE_RATE` | `1.0` | 高流量时降采样 |
| `LANGFUSE_TIMEOUT_S` | `5` | SDK 请求超时 |

`LANGFUSE_CAPTURE_CONTENT` 打开时，所有内容先过
`observability.redact()`（密码、Bearer、JWT、`sk-` 等）再按键名兜底
（`password` / `secret` / `api_key` / `authorization` / `cookie` / `jwt`），
最后截断到 8000 字符。P2 有私人笔记，对外部署建议关掉。

## 失败时会发生什么

全部 fail-open：

- 没配 key → `init()` 返回 false，`span()` 返回 `_NullSpan`，业务代码不用写分支；
- Langfuse 连不上 / 5xx → SDK 后台丢弃，不影响请求；
- `CallbackHandler` 导入失败（例如只装了 `langchain-core` 没装 `langchain`）
  → 自动关闭追踪并只告警一次。

代价是：**观测失败不会在业务错误里暴露**。所以需要 `/api/ops/tracing`
（仅 Media 注册 ops 路由）做主动自检；它会真的调一次 `auth_check()`。

## 依赖变化

`backend/requirements.txt` 增加：

```text
langfuse>=4,<5
langchain>=1.0
```

`langchain` 元包不是给业务用的，只因为 `langfuse.langchain.CallbackHandler`
在模块顶层 `import langchain`。P2 原来只有 `langchain-core` /
`langchain-openai` / `langgraph`，直接 import handler 会报
`Please install langchain`。这个坑已在 `tracing.langchain_handler()` 里用
延迟导入 + try/except 兜住。

## 真实验证（不是单测）

脚本：`backend/scripts/verify_langfuse_trace.py`。它发四条真实 trace，再用
`/api/public/v2/observations?traceId=...` 查回来逐条断言：

```powershell
$env:DATABASE_URL='postgresql+psycopg://p2user:...@127.0.0.1:12502/p2learning'
backend/.venv311/Scripts/python.exe backend/scripts/verify_langfuse_trace.py
```

2026-11-30 实测结果（全部 assertion 为 true）：

| 链路 | observations | 关键 observation |
|---|---|---|
| 检索 `hybrid_search` | 2 | `assistant.chat` (AGENT) → `retrieval.hybrid` (RETRIEVER)，4.8s |
| 单次 LLM | 2 | `assistant.chat` → `ChatOpenAI` (GENERATION) |
| LangGraph ReAct | 7 | `assistant.chat` → `LangGraph` (CHAIN) → `agent` / `call_model` / `RunnableSequence` / `Prompt` → `ChatOpenAI` |
| worker | 2 | `job.verify` (SPAN) → `job.step` (SPAN)，无 HTTP 上下文 |

LLM observation 的 `provided_model_name=qwen/qwen3-1.7b`，usage
`input=32 / output=27 / total=59`，input/output 正文可查（ClickHouse
`events_full`）。注意公开 API 的 observations 列表只返回 `modelId`，模型没在
Langfuse 的 model 定价表里注册时该字段为 null；模型名在上报数据里是有的，
UI 的 model 列与 usage 正常。

单测只覆盖降级与脱敏：`backend/tests/test_tracing.py`（5 条，pytest 与
`scripts/run_unit_tests.py` 都能跑）。

## 双 profile 验收

| profile | 启动 | `/health` | `/ready` | 追踪 |
|---|---|---|---|---|
| Media (`APP_PROFILE=full`) | uvicorn 正常 | ok，PG 17.12 / pgvector 0.8.7 | ready，向量覆盖 100% | `enabled=true`，`auth.ok=true` |
| Lite (`APP_PROFILE=lite`) | uvicorn 正常 | ok | ready，`profile=lite`，`vectors=skipped` | `init` 启用（Lite 不注册 `/api/ops`，用状态对象确认） |

Lite 不注册 ops 路由是既有边界，不是本次改坏的；它的追踪状态通过
`tracing.status()` 在进程内确认。

## 运维注意

- **不要为 P2 再起一套 ClickHouse / Langfuse**：本机空闲内存只有约 6.7GB，
  复用 `p5-langfuse`，P2 只占一个 project。
- 容器镜像需要重建才能带上新代码：`tracing.py`、`chat_agent.py`、
  `hybrid_search.py` 等没有热挂载。重建后确认 `/api/ops/tracing` 返回
  `enabled=true`。
- 退出前必须 `flush()/shutdown()`，否则最后一批 observation 会丢在内存里；
  backend 的 lifespan 与 worker 的 `main()` 都已接上。
- 观测数据里不要放 key：`status()` 只返回 host / environment / sdk，
  不返回 public/secret key。
