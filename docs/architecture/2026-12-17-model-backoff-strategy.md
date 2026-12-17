# P2 模型退避策略（LLM 通道 + Embedding / Reranker 上游限流）

> 状态：现行专项说明（最后校对 2026-12-17）。2026-12-17 晚生产库策略已从 `local_only` 切为 `local_first`（本地优先、外部兜底），全量测试与兜底实测见 [2026-12-17-local-llm-full-test-7800xt.md](../quality/2026-12-17-local-llm-full-test-7800xt.md)。
> 本文只讲“模型调用失败、变慢、被上游限流时，P2 怎么等、怎么重试、怎么降级”。所有参数取自当前代码默认值与生产库 `assistant_runtime_settings`（2026-12-17 实测），上游限流口径与官方来源另见 [2026-12-16-siliconflow-rate-limit.md](2026-12-16-siliconflow-rate-limit.md)。

## 1. 当前模型通道一览

| 角色 | 通道 | 默认模型 | 地址 | 失败时最终退路 |
| --- | --- | --- | --- | --- |
| 本地 LLM | `local` | `qwen4-35b-a3b-gsq-rco-q3_k_xxs`（本机 Strata，2026-12-17 压测通过） | `http://host.docker.internal:47832/v1` | 按策略切外部通道，或直接报错 |
| 外部 LLM | `external` | `deepseek-v4.1-flash-1017`（端砚） | `https://discovery-api.intern-ai.org.cn/v1` | 按策略切本地通道，或直接报错 |
| Embedding | 外部免费模型 | `BAAI/bge-m3`（1024 维） | SiliconFlow API | 抛 `EmbeddingError`，检索降级为纯词法 |
| Reranker | 外部免费模型 | `BAAI/bge-reranker-v2-m3` | SiliconFlow API | 返回 `None`，检索回退 LLM listwise |

> 预留的 `Qwen3-Embedding-8B` / `Qwen3-Reranker-8B` 没有开启；Embedding 换 8B 需要同步 4096 维与全量重灌，当前模型目录不因手改环境变量自动迁移。

两个 LLM 通道不是“主备热切”那么简单，中间还有四层保护：**错误分类 → 单通道节流/退避 → 单通道跨模型兜底 → 跨通道策略降级**。Embedding / Reranker 是另一条独立链路，用**客户端 RPM/TPM 滑动窗口 + 429 退避 + 共享冷却 + 业务级降级**。

```mermaid
flowchart LR
  A[业务调用] --> B{LLM 还是 检索增强}
  B -->|LLM| C[错误分类 llm.py]
  C --> D[ProviderThrottle 节流/共享冷却]
  D --> E[call_with_retry 指数退避/预算]
  E --> F[同通道换模型兜底]
  F --> G{策略允许跨通道?}
  G -->|auto| H[fallback_order 切另一通道]
  G -->|显式 local/external| I[严格单通道，失败即返回]
  B -->|Embedding/Rerank| J[SlidingWindowLimiter RPM+TPM]
  J --> K[429/5xx 退避 + Retry-After]
  K --> L[EmbeddingError / None]
  L --> M[纯词法检索 / LLM listwise]
```

## 2. LLM 错误分类：先分清能不能重试

实现位于 `backend/app/services/llm.py`。SDK 内层统一 `ChatOpenAI(max_retries=0)`，**关闭 LangChain 自带重试**，避免内外两层重试叠加放大。

`classify_llm_error()` 把异常归为九类，判断顺序上**文案/配额错误优先于状态码**（例如 OpenAI 兼容接口的 `insufficient_quota` 可能伴随 429，但它是余额问题，不能当限流重试）：

| 分类 | 典型触发 | 是否重试 | 说明 |
| --- | --- | --- | --- |
| `network` | 连接失败、超时、DNS/代理异常 | 是 | 只影响本次调用，不写共享冷却 |
| `rate_limit` | 429、`rate limit`、上游限流文案 | 是 | 指数退避，遵守 `Retry-After`，写共享冷却 |
| `upstream` | 500/502/503/504 等 | 是 | 指数退避，写共享冷却 |
| `auth` | 401/403、key 无效 | 否 | 快速失败 |
| `not_found` | 404、模型名不存在 | 否 | 快速失败 |
| `quota` | 余额不足、`insufficient_quota` | 否 | 即使状态码是 429 也不重试 |
| `bad_response` | 返回结构异常、空响应 | 否 | 交给上层处理 |
| `config` | base_url / 模型配置缺失 | 否 | 快速失败 |
| `unknown` | 未归类 | 否 | 保守不重试 |

可重试集合固定为 `RETRYABLE_KINDS = {network, rate_limit, upstream}`。

## 3. LLM 节流与重试：单通道内部怎么等

### 3.1 ProviderThrottle：先挡住并发，再挡冷却

`ProviderThrottle` 按 `provider` 维护：

| 通道 | 最小请求间隔 | 并发 | 共享冷却 |
| --- | --- | --- | --- |
| `external` | `0.3s` | 并发去重 | 有 |
| `local` | 无固定间隔 | `serialize=True`，串行排队 | 有 |

- `slot()` 先按最小间隔与共享冷却等待，再发请求；本地 35B 串行避免把显卡打爆。
- 任意调用遇到 429/5xx 会 `block_for(delay)`，**同一 provider 的后续调用一起等**，不是只有失败的那条线程在等。
- 注意两层数字不要混淆：`block_for()` 内部 `_max_sleep_s = 10.0`，共享冷却**单次最多写 10 秒**；而模型层算出的 429 退避上限是另一个常量（30 秒，见下）。对外表述时写清“计算值封顶 30s，写入共享冷却单次封顶 10s”。

### 3.2 call_with_retry：指数退避 + 429 特判 + 总预算

- 默认尝试次数：本地 `local_max_attempts=2`、外部 `external_max_attempts=3`（尝试次数包含第一次，不是“额外重试 N 次”）。
- 普通可重试错误：指数退避 `min(base_delay * 2^attempt, max_delay)`，默认 `base=1.0s`、`max=8.0s`；**无随机抖动**。
- 429 特判：`delay = min(max(5.0, retry_after 或 0, 指数退避值), 30.0)`，再写入 provider 共享冷却。
  - 支持 `Retry-After` 响应头（秒数或 HTTP date）；
  - 支持报错文案里的 `try again in Ns`；
  - 429 / upstream 走共享冷却，network 类只本次 `time.sleep`。
- 总预算 `budget_s`：每次重试前检查剩余时间，超预算立刻返回最后一次错误，不把请求无限拖长。
- 事件日志/结构化日志记录 `llm_provider / llm_model / llm_attempt / llm_ms / llm_ok / llm_error_kind / llm_retry / llm_delay_s`，排查时能区分“第一次就失败”还是“重试后仍失败”。

### 3.3 同通道换模型兜底

在进入跨通道降级前，同一个 provider 如果配置了备选模型列表，会按顺序换模型再试；这解决“模型名下线/单模型上游故障”而不是“通道整体不可用”。当前主站默认未配置多模型兜底列表，预留能力不改默认路径。

### 3.4 跨通道策略：严格单通道 vs auto

`fallback_order(policy)` 决定能否跨通道：

| 策略 | 顺序 | 适用 |
| --- | --- | --- |
| `local_only` | `[local]` | 断网演示 / 全量测试（12-16 版本 `df6b8b05` 仍保留） |
| `external_only` | `[external]` | 只走外部，避免本地抢占 |
| `local_first` | `[local, external]` | **当前生产库值（2026-12-17 晚设定）**：本地失败后再用外部，外部调用按量计费 |
| `external_first` | `[external, local]` | 质量/速度优先；外部限流/断网时落本地（本轮已验证反向兜底） |

- 设置页里选 `auto` 时按系统策略走 `fallback_order`；**快捷选型里显式点“本地 LLM”或“外部 LLM”时严格单通道，不跨通道切换**，避免用户以为在调本地却偷偷计费外部。
- 跨通道降级会返回 `CallMeta`：`provider / degraded / degraded_from / attempts / elapsed_ms / last_error / errors / degraded_notice`，前端据此展示“已切换到 xx 通道”提示。
- SSE 流式对话一旦已经向前端输出 token，**不重放整轮**；失败按流式错误结束，避免用户看到重复回答。

## 4. 各业务调用路径的退避矩阵

| 业务 | 入口文件 | 尝试次数 | 超时/预算 | 兜底策略 | 备注 |
| --- | --- | --- | --- | --- | --- |
| 聊天 Agent | `services/chat_agent.py` | 按通道设置（本地 2 / 外部 3） | 按通道设置（本地 600s / 外部 120s） | `call_with_fallback` 按 `fallback_order` | 显式快捷选型严格单通道 |
| 面试计划生成 | `services/interview_plan.py` | 本地 `1`（不重试）；外部按设置（3） | 本地单次 900s / 总预算 930s；JD 600s / 630s | 按 `fallback_order` | 队列 `interview_plan_jobs` 另有最多 2 次 job 级重试，每次重新入队 |
| 模拟面试评估 | `services/interview_ai.py` | 本地 `1`；外部按设置 | 本地预算 330s | 按 `fallback_order` | 本地 35B 单次评估慢，重试只会更慢 |
| 笔记总结/润色 | `services/note_ai.py` | 按通道设置 | 按通道设置 | 按 `fallback_order` | 走统一 `call_with_retry` |
| 笔记动作抽取 | `services/note_ai.py` | 直接 `_invoke_once` 跨 provider | 按通道超时 | 跨 provider 一次尝试 | 如实记录：该支路未走 `call_with_retry` |
| 模型目录查询 | `routers/assistant.py` | 2 | 总预算 25s | 不降级 | 失败即返回列表错误 |
| 答案探活 | `routers/assistant.py` | 2 | 总预算 300s | 不降级 | 设置页“测试连接” |
| 面试计划队列 | `services/interview_plan_jobs.py` | 最多 2 次 job 尝试 | 单 job 20 分钟 | 重试重新入队，独立扣/退额度 | 模型层重试耗尽后才会落到 job 重试 |

关键设计取舍：**本地 LLM 重试次数少、超时长，外部 LLM 重试次数多、超时短**。本地大模型一次生成可能要几分钟，失败重试容易把队列占满；外部 API 常见瞬时 429/5xx，短退避重试收益更高。

## 5. Embedding / Reranker 上游限流退避

这一层与 LLM 完全独立，实现在 `services/upstream_rate_limit.py`、`embeddings.py`、`rerank_client.py`，提交 `aa59ca7`。

### 5.1 共享限流器

- `SlidingWindowLimiter` 按 URL 复用进程内共享实例，**同进程所有 Embedding 请求共享 RPM/TPM 双 60 秒滑动窗口**，防止多路检索叠加把免费额度打穿。
- Token 估算规则：中文 1 字 ≈ 1 token，其余 4 字符 ≈ 1 token，另加 2；估算偏保守。
- 429 解析 `Retry-After` header（秒/HTTP date）与响应体里的 `retry_after` / `retry_after_ms` / 中文提示；`classify_rate_limit_reason` 区分 RPM/RPH/RPD/TPM/TPD/IPM/IPD，便于看日志知道踩了哪条线。
- 退避：优先服从 `Retry-After`；没有时指数退避 ±20% 随机抖动（LLM 那层无抖动），并调用 `penalize(delay)` 写共享冷却。

### 5.2 默认参数

| 项 | Embedding | Reranker |
| --- | --- | --- |
| 客户端 RPM 上限 | `EMBEDDING_RPM=300` | `RERANK_RPM=300` |
| 客户端 TPM 上限 | `EMBEDDING_TPM=150000` | `RERANK_TPM=100000` |
| 最大尝试次数 | `EMBEDDING_MAX_RETRIES=5`（总尝试，含首次） | `RERANK_MAX_RETRIES=4`（总尝试，含首次） |
| 退避基数 / 上限 | `1.0s / 30.0s` | `1.0s / 20.0s` |
| 超时 | `EMBEDDING_TIMEOUT_S=120` | `RERANK_TIMEOUT_S=12` |

客户端上限刻意低于硅基流动个人免费档常见官方口径（embedding 2000 RPM / 500k TPM、rerank 2000 RPM / 500k TPM），给同账号其他调用留余量，也避免吃 429。

### 5.3 重试与降级

- **Embedding**：
  - 429 解析原因与 `Retry-After`，写共享冷却，下次 `acquire()` 先等；
  - 5xx / 408 / 409 / 425 / 网络异常重试；
  - 其余 4xx 不重试，直接抛 `EmbeddingError`（快速暴露 key/参数错误）；
  - Session 锁只保护单次 POST，不锁整批，避免大批量回填阻塞实时查询；
  - 重试耗尽抛 `EmbeddingError`，检索链路降级为纯词法召回，不拖死整个搜索请求。
- **Reranker**：
  - 同样接共享限流与 429/`Retry-After`、5xx/网络重试；
  - 配置错误或重试耗尽返回 `None`，调用方回退到 LLM listwise 重排（`degraded` 会记录），不会因为重排失败直接让搜索 500。

### 5.4 每日用量估算（官方限流口径见另文）

- 当前库 `content_chunks` 98,473 条，平均约 566 字/块，总字符 55,733,853：
  - 全量重灌约 50M–56M token，按 150k TPM 约 **5.6–6.2 小时**。
  - 新视频 10 个/天约 14 万 token/天。
  - 日常 50–100 次搜索/天约 0.5M–1.1M rerank token/天。
- 按上述客户端 RPM/TPM，日常 embedding 持续吞吐约 6–8 批/分钟（384–512 块/分钟），rerank 约 10 次搜索/分钟持续吞吐，离 300 RPM 的保护线很远；保护线主要是防异常批量任务或上游计费口径突然收紧。

## 6. 配置落点

| 配置 | 位置 | 当前值（2026-12-17） |
| --- | --- | --- |
| 本地/外部 LLM 地址、模型、密钥 | `app_settings.assistant_runtime_settings`（设置页 → 灵境小助手） | 本地 `qwen4-35b-a3b-gsq-rco-q3_k_xxs` @ Strata 47832；外部 `deepseek-v4.1-flash-1017` @ 端砚 |
| LLM 超时 / 尝试次数 / 退避基数与上限 | 同上（`local_*` / `external_*` 字段） | 本地 600s / 2 / 1.0→8.0s；外部 120s / 3 / 1.0→8.0s |
| LLM 跨通道策略 | 同上 `llm_usage_policy` | 生产库实测 `local_first`（12-17 晚；12-16 `local_only` 版本仍保留） |
| LLM 429 退避计算上限 | `llm.py` 常量 `RATE_LIMIT_MAX_WAIT_S` | 30s（写入 provider 共享冷却时再受单次 10s 上限约束） |
| Embedding 限流 | `.env` / compose 环境变量 `EMBEDDING_*` | 300 RPM / 150k TPM / 5 次 / 1→30s / 120s |
| Reranker 限流 | `.env` / compose 环境变量 `RERANK_*` | 300 RPM / 100k TPM / 4 次 / 1→20s / 12s |
| 硅基流动 Embedding 地址 / 模型 / Key | `.env`：`EMBEDDING_BASE_URL`、`EMBEDDING_MODEL`、`EMBEDDING_API_KEY`、`EMBEDDING_DIM=1024` | 当前 `BAAI/bge-m3`；Key 不入库、不写文档 |
| 硅基流动 Reranker 地址 / 模型 / Key | `.env`：`RERANK_API_URL`、`RERANK_MODEL`、`RERANK_API_KEY`、`RERANK_ENABLED` | 当前 `BAAI/bge-reranker-v2-m3`；Key 不入库、不写文档 |

## 7. 怎么观测和排障

- 后端日志里按 `llm_provider`、`llm_error_kind`、`llm_attempt`、`llm_retry`、`llm_delay_s` 过滤，先看是 `rate_limit`、`quota` 还是 `network`，不要一看到 429 就统一当限流。
- Embedding / rerank 429 日志包含 `reason=RPM/TPM/...`、`retry_after`、`wait=Ns`、`attempt=n/max`，可以判断该调低批量大小还是减少并发；共享冷却状态通过 `SlidingWindowLimiter.stats()` 查看。
- 检索结果里 `rerank_degraded` / `cross_encoder` 可确认是否已经回退 LLM listwise；`embedding` 失败会体现在检索降级标记和纯词法结果上。
- 面试计划/聊天界面出现“已切换到外部/本地通道”提示时，看 `CallMeta.degraded_from` 与 `errors` 能回溯是哪次失败触发的；任务日志里能看到 job 级重试次数和最终错误。
- 想复现保护逻辑：`backend/tests/test_upstream_rate_limit.py` 覆盖滑动窗口、429 原因分类、`Retry-After` 解析、退避抖动边界、共享冷却、embedding/rerank 错配重试。

## 8. 已知边界与后续可优化

1. LLM 指数退避无 jitter，多并发同时遇到 5xx 时可能同步重试；目前外部通道有 0.3s 最小间隔且大部分调用来自单用户任务，暂未引入抖动。后续可加 ±20% jitter。
2. LLM 429 计算等待上限 30s，但 `ProviderThrottle.block_for` 单次冷却上限 10s；这是两层独立参数，如果以后希望“严格等满 30s”，需要同步改 `_max_sleep_s` 而不是只看 `call_with_retry`。
3. `note_ai.extract_note_actions` 没有走统一 `call_with_retry`，是无重试的单次跨 provider 尝试；如果后续笔记动作抽取变关键路径，应统一进来。
4. 当前生产策略 `local_first`（2026-12-17 晚设定）：本地模型挂了会自动切外部并带费用提示；如果做断网演示，可在设置页/参数版本切回 `local_only`（版本 `df6b8b05`）。显式快捷选型仍严格单通道，不跨通道。
5. 上游限流参数是客户端软上限，不是硬 SLA；官方文档说明 SiliconFlow 限流可能动态调整，遇到新口径应改 `EMBEDDING_*` / `RERANK_*` 环境变量并回看 [2026-12-16-siliconflow-rate-limit.md](2026-12-16-siliconflow-rate-limit.md)。
6. 切换 `Qwen3-Embedding-8B` 属于向量模型迁移，不能当普通配置热切换；需要重新生成全部 98,473 条 chunk 向量并同步 4096 维 schema。