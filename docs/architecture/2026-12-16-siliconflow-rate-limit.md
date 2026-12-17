# 硅基流动向量 / 重排限流与退避配置

> 状态：现行（最后校对 2026-12-17）。本文聚焦硅基流动 embedding / rerank 的上游限流口径与客户端实现；LLM 双通道退避、跨通道降级以及两条链路的整体关系见 [2026-12-17-model-backoff-strategy.md](2026-12-17-model-backoff-strategy.md)。

## 1. 官方限流口径

硅基流动（SiliconFlow）的 OpenAI 兼容平台按 **RPM / RPH / RPD / TPM / TPD / IPM / IPD** 七类指标限流，并且已经启用**动态限流**：平台会按模型实时负载调整阈值，因此实际可用的额度可能低于公开表里的下限。

当前（2026-12）官方文档给出的相关指标：

| 模型类型 | RPM（请求/分钟） | TPM（token/分钟） | 说明 |
|---|---|---|---|
| Embedding（向量） | 2000 – 10000 | 500,000 – 10,000,000 | `BAAI/bge-m3` 属于这一类 |
| Reranker（重排序） | 2000 | 500,000 | `BAAI/bge-reranker-v2-m3` 属于这一类 |
| Chat（参考） | 1000 – 10000 | 50,000 – 5,000,000 | 不用于本限流器 |

超限时返回 **HTTP 429**，正文示例：

```text
Request was rejected due to rate limiting. If you want more, please contact contact@siliconflow.cn
```

实际响应可能还会带 `RPM/TPM/RPD/TPD` 等具体指标说明；如果返回了 `Retry-After`，应优先遵守。

官方对 429 / 503 / 504 的建议：
- 429：指数退避（Exponential Backoff）逐步拉长间隔，推荐加 jitter；客户端主动控频、错峰调用、必要时 fallback；不要无脑狂刷。
- 503 / 504：属于临时故障，可延迟后**选择性重试**；400 / 401 / 403 等参数、权限错误不应重试。
- 长输出场景可考虑流式；本项目的 embedding / rerank 都是短请求，不走流式。

参考来源：

- 官方限流与升级说明：<https://docs.siliconflow.cn/docs/userguide/faqs/rate-limit-and-upgradation>
- 中文限流文档：<https://docs.siliconflow.com/cn/userguide/rate-limits/rate-limit-and-upgradation>
- 英文限流文档：<https://docs.siliconflow.com/en/userguide/rate-limits/rate-limit-and-upgradation>
- 官方博客（RPM/TPM/429）：<https://www.siliconflow.com/zh/blog/siliconflow-api-rate-limits-rpm-tpm-429>
- OpenAI SDK 兼容性检查：<https://www.siliconflow.com/blog/openai-sdk-siliconflow-compatibility-checks>
- 文档全文索引：<https://docs.siliconflow.com/llms-full.txt>

## 2. 本项目的保守配置

为应对动态限流，本项目不按公开上限吃满，而是只取公开下限的约 15%–30%，并全部允许用环境变量覆盖：

| 变量 | 默认值 | 相对公开下限 | 作用 |
|---|---:|---:|---|
| `EMBEDDING_RPM` | 300 | 15%（2000） | embedding 每分钟请求数上限 |
| `EMBEDDING_TPM` | 150000 | 30%（500000） | embedding 每分钟 token 上限 |
| `EMBEDDING_MAX_RETRIES` | 5 | — | 单批总尝试次数（含首次） |
| `EMBEDDING_RETRY_BASE_S` | 1.0 | — | 指数退避起始秒数 |
| `EMBEDDING_RETRY_MAX_S` | 30.0 | — | 单次退避上限秒数 |
| `RERANK_RPM` | 300 | 15%（2000） | reranker 每分钟请求数上限 |
| `RERANK_TPM` | 100000 | 20%（500000） | reranker 每分钟 token 上限 |
| `RERANK_TIMEOUT_S` | 12 | — | reranker HTTP 超时秒数 |
| `RERANK_MAX_RETRIES` | 4 | — | 单次检索重排的总尝试次数（含首次） |
| `RERANK_RETRY_BASE_S` | 1.0 | — | 指数退避起始秒数 |
| `RERANK_RETRY_MAX_S` | 20.0 | — | 单次退避上限秒数 |

限流器按 `request batch` 的估算 token 记账：中文按 1 字 ≈ 1 token、其余按 4 字符 ≈ 1 token 保守估算（见 `backend/app/services/upstream_rate_limit.py`），只用于控速、不参与计费。`0` 表示关闭对应维度的客户端限速（仅切换到本地无额度限制的模型时才建议这样配）。

## 3. 客户端行为

### 3.1 主动限速

`SlidingWindowLimiter` 用 RPM + TPM 双滑动窗口（60 秒）做进程内共享限速：

- `EmbeddingClient` 每次请求一批最多 `EMBEDDING_BATCH_SIZE=64` 个块，先估算 token 再 `acquire()`；
- `rerank()` 每次检索调用一次，query + 最多 20 个候选（单条截断 1200 字）一起估算 token；
- 同一进程内 backend / worker 的多线程共用同一个限速器（按上游 URL 复用），不会出现“每个线程都以为自己没超”的情况；
- 请求前如果 RPM 或 TPM 窗口满了，会阻塞等待最老的一条记录滑出窗口；单次等待按 1 秒切片循环检查，能被进程退出/取消及时打断。

### 3.2 429 处理

1. 优先解析 `Retry-After` 响应头（支持秒数和 HTTP 日期）；
2. 没有响应头时再看响应体中的 `retry_after` / `retry_after_ms` / “请等待 N 秒”等提示；
3. 仍然没有就按 `base * 2^attempt` 指数退避并加 ±20% 抖动，封顶 `RETRY_MAX_S`；
4. 同步解析响应体里的限流指标（RPM/TPM/RPD/TPD）写进日志，例如：
   `embedding 被限流 attempt=1/5 reason=TPM retry_after=2.0 wait=2.13s`；
5. 调用 `limiter.penalize(delay)` 设置进程内共享冷却时间，让其他并发线程也一起等待，避免继续撞墙。

### 3.3 错误分类与重试

| 情况 | 处理 |
|---|---|
| 429 限流 | 按上述退避重试，embedding 默认最多 5 次尝试，rerank 4 次；耗尽后 embedding 抛 `EmbeddingError`，rerank 返回 `None` 由调用方回退 LLM 重排 |
| 408 / 409 / 425 / 5xx | 指数退避后重试，同样有次数上限 |
| 网络异常 / 超时 | 重试（embedding 5 次、rerank 4 次） |
| 400 / 401 / 403 / 404 等 | **立即失败，不重试**；embedding 抛错，rerank 返回 `None` |
| embedding 返回维度/数量异常、非 JSON | 立即抛 `EmbeddingError`，不继续浪费额度 |

原来的行为问题已经修掉：
- 以前 `embeddings.py` 遇到 429 直接抛异常、再被外层重试，退避是固定 0.5s/1.0s 且不读 `Retry-After`，4xx 也会盲目重试，而且用了**整批锁**把同进程的实时查询一起堵住。
- 以前 `rerank_client.py` 完全没有重试，一次 429 就直接回退到慢且不稳定的 LLM listwise 重排。
- 现在 embedding 的 Session 锁只保护单次 POST，限速等待和重试等待都在锁外；rerank 也接入了同一个限流/退避工具。

## 4. 每日用量估算

### 4.1 当前库规模（2026-12-16 实测，来自生产库）

| 项 | 值 |
|---|---:|
| `content_chunks` 总数 | 98,473 |
| 缺向量的块 | 0 |
| 总字符数 | 55,733,853 |
| 平均每块字符数 | 约 566 |

### 4.2 一次性/重灌向量成本

- 全量回填约 `98,473 / 64 ≈ 1,539` 个 embedding 请求；
- token 量按中文 1 字 ≈ 1 token 保守估算约 **5,000 万–5,600 万 token**（混合文本实际更低）；
- 按 `EMBEDDING_TPM=150,000` 计算约需 **5.6–6.2 小时**，按公开下限 500k TPM 约 1.7–1.9 小时；
- 只在首次建档、换模型、切大版本重分块时发生，不需要每天跑。

### 4.3 日常在线检索（主要流量）

每次对话/搜索检索的典型消耗：
- embedding：1 次请求，query 约 10–40 token；
- rerank：1 次请求，query + 最多 20 个候选（单条截断 1200 字）。按平均块长 566 字估算约 **9,000–11,000 token/次**，上限约 24,000 token/次。

按不同使用强度估算：

| 场景 | 搜索次数/天 | Embedding 请求/天 | Rerank token/天 | 说明 |
|---|---:|---:|---:|---|
| 个人自用（当前常态） | 50–100 | 50–100 | 约 0.5M–1.1M | 远低于 RPM/TPM 分钟级限额，不会触发限流 |
| 小团队试用（3–5 人） | 300–800 | 300–800 | 约 3M–9M | 按 10k token/次估算；若同时并发多，客户端会主动排队 |
| 高频自动化/批量评估 | 3,000+ | 3,000+ | 30M+ | 建议错峰跑批，并把 `RERANK_TPM` 按账号实际额度调低/调高 |

### 4.4 新视频入库

- 每个新视频约 15–40 个块，按 25 块/视频、566 字/块估算约 14k token/视频；
- 每天新增 10 个视频 ≈ 250 块 ≈ 140k token/天，4 个 embedding 请求/天；
- Rerank 不参与入库，只服务于在线检索。

### 4.5 限额下的吞吐上限

- Embedding：`RPM 300` 限制最多 300 请求/分钟；`TPM 150k` 在上面每批约 18k–25k token 的负载下，约允许 **6–8 批/分钟**（约 384–512 块/分钟），回填与入库会自动排队。
- Rerank：`RPM 300` 很宽松；`TPM 100k` 在约 10k token/次下支持约 **10 次搜索/分钟持续吞吐**（600 次/小时），突发受 RPM/窗口与 429 重试兜底。
- 两者都**不会**在正常个人/小团队使用下撞到公开分钟限额；若平台动态限流下调，429 退避 + 共享冷却会吸收抖动，日志里能看到 reason。

### 4.6 观测

- 429 日志按 `reason=RPM/TPM/RPD/TPD` 输出，可用来判断是哪类额度吃紧；
- `SlidingWindowLimiter.stats()` 提供累计请求数、累计 token、累计等待秒数、被罚次数，便于调试或后续接入监控；
- embedding 耗尽重试抛 `EmbeddingError` 后，`hybrid_search` 会按原有降级路径回退到词法检索；rerank 耗尽后回退 `llm_rerank`（`degraded` 字段会记录）。

## 5. 配置落点

- 默认值：`backend/app/database.py`（`embedding_rpm/tpm/max_retries/retry_base_s/retry_max_s`、`rerank_rpm/tpm/timeout_s/max_retries/retry_base_s/retry_max_s`）；
- 环境变量样例：`.env.example`；本机覆盖：`.env`；
- compose 白名单透传：`infra/docker-compose.yml` 的 backend 与 worker 两处（`interview-worker` 通过 `extends: worker` 继承）；
- 工具模块与客户端：`backend/app/services/upstream_rate_limit.py`、`embeddings.py`、`rerank_client.py`；
- 测试：`backend/tests/test_upstream_rate_limit.py`（14 例，覆盖窗口等待、429 Retry-After、冷却、4xx 不重试、耗尽与网络异常重试）。

## 6. 与整体模型退避策略的关系

本限流器只负责检索链路的 embedding / rerank，不处理聊天、面试出题等 LLM 调用；两层是独立策略：

| 维度 | LLM 通道（`llm.py`） | Embedding / Reranker（`upstream_rate_limit.py`） |
| --- | --- | --- |
| 保护对象 | 本地 Strata Qwen4、外部 DeepSeek API | SiliconFlow `BAAI/bge-m3`、`BAAI/bge-reranker-v2-m3` |
| 限速方式 | 外部 0.3s 最小间隔、本地串行、provider 共享冷却 | 按 URL 复用的 RPM + TPM 60 秒滑动窗口、共享冷却 |
| 429 等待 | `max(5s, Retry-After, 指数退避)` 计算封顶 30s，共享冷却单次封顶 10s | 优先 `Retry-After`，否则指数退避 ±20% jitter（embedding 封顶 30s / rerank 20s） |
| 重试次数 | 按通道设置（本地 2 / 外部 3；面试计划与评估本地 1） | embedding 5 次 / rerank 4 次（均为总尝试次数） |
| 最终降级 | 按 `llm_usage_policy` 跨通道；显式快捷选型严格单通道 | embedding 抛错后检索回退纯词法；rerank 返回 `None` 后回退 LLM listwise |
| 观测重点 | `llm_error_kind / llm_attempt / llm_delay_s / CallMeta.degraded_from` | 429 `reason / retry_after / wait_s`、`SlidingWindowLimiter.stats()`、`degraded` |

完整流程、业务调用矩阵与配置表见 [2026-12-17-model-backoff-strategy.md](2026-12-17-model-backoff-strategy.md)。