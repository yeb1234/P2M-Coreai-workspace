# 2026-12-17 文档同步记录（模型快捷选型、退避策略与检索限流）

> 状态：现行（2026-12-17；晚间追加 7800XT 全量实测与 `local_first` 参数记录，见第 6 节）。对应工程提交 `e344afb`（聊天/面试出题快捷模型选型与外部模型预设）、`aa59ca7`（SiliconFlow embedding/rerank 共享限流退避与用量估算），以及本轮纯文档同步。

## 做了什么

1. **新增模型退避策略总章**：`docs/2026-12-17-model-backoff-strategy.md`
   - 当前模型通道（本地 Strata `qwen4-35b-a3b-compact` / 外部端砚 `deepseek-v4.1-flash-1017` / embedding `BAAI/bge-m3` 1024 维 / reranker `BAAI/bge-reranker-v2-m3`，预留 Qwen3 8B 组合）。
   - LLM 九类错误分类、`ProviderThrottle`、`call_with_retry` 指数退避 / 429 `Retry-After` / 总预算 / 共享冷却两层上限（30s 计算 vs 10s 冷却）。
   - 跨通道 `fallback_order` 与快捷选型显式单通道规则；各业务调用矩阵（聊天、面试计划/JD、模拟面试评估、笔记、模型探活、队列 job 重试）。
   - Embedding / rerank RPM+TPM 滑动窗口、429/5xx 重试、±20% jitter、4xx fail-fast、降级出口与每日用量估算。
   - 配置落点、日志字段、已知边界与后续优化。
2. **根与后端门面**：`README.md`、`README_EN.md`、`backend/README.md` 同步模型快捷选型、模型退避 / 检索限流摘要、最新数据量（2026-12-17：videos 14,369 / content_chunks 98,473 / subtitle_segments 5,664,806）、服务 76 / 测试 35 文件；修正 `backend/README.md` 面试任务 timeout 为 `20*60`。
3. **调优与运行记录**：
   - `docs/config-tuning-playbook.md`：新增 2.4「模型退避与上游限流预算」、第十一条硬经验；
   - `docs/PERFORMANCE.md`：新增 2026-12-17 检索限流退避与 embedding 锁粒度优化；
   - `CHANGELOG.md`：新增 2026-12-17 快捷选型 / 检索稳定性 / 文档条目；
   - `docs/BUGFIXES.md`：新增 12-17 embedding/rerank 429 与批量锁阻塞 P2 修复项；
   - `docs/logging.md`：新增第八节模型退避与限流日志字段；
   - `docs/2026-12-16-siliconflow-rate-limit.md`：新增第 6 节与 LLM 退避策略对照表；
   - `docs/2026-12-16-cache-version-logging.md`：模型路由指纹补 `llmProvider / llmModel` 覆盖。
4. **历史快照加后续变化注记**：
   - `docs/2026-12-13-dual-llm-runtime.md` 第十二节：快捷选型、生产库实测值、检索不再降级；
   - `docs/2026-12-16-local-llm-presets-report.md` 第 10 节：检索模型、快捷选型、退避、测试口径；
   - `docs/2026-12-16-interview-plan-ai.md` 第二十节：显式单通道、重试预算、缓存指纹与检索环境影响；
   - `docs/2026-12-16-ai-interview-platform-architecture.md`：文头、失败模式表与 ADR-006 对齐 P2 退避策略。
5. **解释材料**：
   - `docs/interview/01-project-evidence.md` 第 6 节（12-17 增补）；`02-project-walkthrough.md` 检索 3.4/3.5、4.3、6.1-6.5 与取舍；`03-interview-script.md` 开场数字、检索、第 3 题、边界、速记；`04-test-and-evaluation.md` 第 8.4 节；`docs/interview/index.html` 顶部加 12-17 更新提示（正文保留 12-13 冻结快照，避免大面积改内嵌截图页）。
   - `docs/testing-workflow.md` 与 `docs/README.md` 同步索引、状态日期、测试盘点（后端 35 文件）。

## 口径依据

- 代码：`backend/app/services/llm.py`、`chat_agent.py`、`interview_plan.py`、`interview_ai.py`、`note_ai.py`、`routers/assistant.py`、`upstream_rate_limit.py`、`embeddings.py`、`rerank_client.py`、`interview_generation_cache.py`。
- 生产库 2026-12-17 早间实测（隐藏密钥）：`local_timeout_s=600`、`local_max_attempts=2`、`external_timeout_s=120`、`external_max_attempts=3`、退避 `1.0→8.0s`、`llm_usage_policy=local_only`、外部模型 `deepseek-v4.1-flash-1017`、本地 `qwen4-35b-a3b-compact`（晚间策略已切 `local_first`，见第 6 节）。
- 数据量：`videos=14369`、`content_chunks=98473`、`subtitle_segments=5664806`；`content_chunks` 缺向量 0；总字符 55,733,853，平均约 566 字/块。
- 测试：2026-12-17 `backend/tests/test_upstream_rate_limit.py` 14 例通过；模型选型定向验证后端 49 passed / 前端 22 passed（前序记录）；最近全量基线为 2026-12-16 v7.6.1 后端 191 passed / 2 skipped、前端 61 文件 / 463 用例；本轮未重跑全量。

## 未改 / 已知边界

- `docs/interview/demo-prep*.html` 与 `docs/demo/*` 产品演示页保留原冻结内容，未逐条改历史数字；面试引用以 `docs/interview/01–04` 新版增补与 `docs/2026-12-17-model-backoff-strategy.md` 为准。
- 历史验收报告（12-13 / 12-16）正文保留原叙述，只在文头与末尾加「后续变化」注记，不改写历史结果。
- `note_ai.extract_note_actions` 未走统一 `call_with_retry`；LLM 指数退避无 jitter；`ProviderThrottle` 共享冷却单次 10s 与 429 计算上限 30s 仍是两层独立参数；这些均在新总章第 8 节如实列出。

## 6. 晚间追加（2026-12-17）

- 新增 [2026-12-17-local-llm-full-test-7800xt.md](2026-12-17-local-llm-full-test-7800xt.md)：记录 v7.6.1 / `bab276a`、RX 7800 XT 驱动与本地/外部模型实测、全量测试（后端 228 passed / 2 skipped、前端 61 文件 / 469 用例）、真实双向兜底验证、已保存 `local_first` 参数与参数版本 `7800XT本地优先外部兜底-2026-12-17-v7.6.1`（id `aec4a760`）。
- 同步更新 `docs/README.md`、`docs/2026-17-model-backoff-strategy.md`、`backend/README.md`、`docs/config-tuning-playbook.md`、`docs/testing-workflow.md`、`docs/2026-12-13-dual-llm-runtime.md`、`docs/2026-12-16-local-llm-presets-report.md`、`docs/interview/01–04` 与 `docs/interview/index.html` 的当前策略和测试基线。