# P2 本地 LLM 全量测试与双通道参数版本报告

> 状态：部分现行（2026-12-16 早间快照；测试数量与本地长任务结论已在当晚更新，见第 9 节；2026-12-17 检索模型、快捷选型与退避策略更新见第 10 节）

日期：2026-12-16

范围：P2 Media（主站）+ P2 Lite

结论：本地 Strata 通道下后端 143 项、前端 431 项测试全部通过；参数版本功能上线，本地版本不会覆盖外部通道，密钥不进版本。**（数字为当天早间快照；当日晚间后端 180 passed / 2 skipped、前端 59 文件 451 用例，面试长任务也已改为可完成的 RQ 后台队列，见第 9 节。）**

## 1. 背景

项目本地推理已从 LM Studio 换成 Strata。Strata 把端口拆成两个：

- `47831`：桌面壳，只监听 `127.0.0.1`，容器访问返回 403；
- `47832`：推理引擎，对外提供 `/v1`，当前只加载 `qwen4-35b-a3b-compact`。

上一轮已把本地地址、模型名和报错文案改对。本轮要解决两件事：

1. 用本地模型把项目全量测试跑一遍；
2. 参数按通道做成可切换的版本，改本地时不影响外部 DeepSeek 配置。

## 2. 测试环境与口径

| 项 | 值 |
| -- | -- |
| 主站 | `http://127.0.0.1:12302`，后端 `12402` |
| Lite | `http://127.0.0.1:12315`，后端 `12715` |
| 本地通道 | `http://host.docker.internal:47832/v1` / `qwen4-35b-a3b-compact` |
| 运行策略 | `local_only`（测试期间不调用外部） |
| 外部通道 | `https://discovery-api.intern-ai.org.cn/v1` / `deepseek-v4.1-flash-1017`（未修改、未调用） |

### 2.1 为什么在容器里跑后端测试

Windows 宿主连不到 compose 里的 Postgres（5432 未映射），在宿主跑 `pytest` 会卡在 `backend_health()` 的数据库探测上，几分钟不返回，看起来像测试挂死。

容器内不存在这个问题：DB、Redis 走 compose 网络，`OPENAI_BASE_URL` 已经是 `host.docker.internal:47832/v1`。因此后端全量测试改为在 `p2-siteyeb-backend-1` 内执行：

- 容器镜像本身不带 pytest；
- 临时把宿主 venv 的 `pytest / _pytest / pluggy / iniconfig / packaging / pygments / py` 打包进 `/tmp/pytestdeps`；
- 用 `PYTHONPATH=/tmp/pytestdeps python -m pytest tests -q` 运行；
- 跑完删除 `/tmp/pytestdeps`，镜像和运行环境不留测试依赖。

## 3. 参数版本设计

### 3.1 要解决的问题

`assistant_runtime_settings` 原本只有一份，本地和外部字段混在同一个 JSON 里。改本地模型时很容易顺手把外部地址、模型或超时一起覆盖，线上外部通道就会不可用。

### 3.2 数据结构

保存在 `app_settings.assistant_runtime_presets`，JSON 列表，单条结构：

```json
{
  "id": "df6b8b05",
  "name": "本地 Strata 全量测试",
  "scope": "local",
  "note": "qwen4-35b-a3b-compact / host.docker.internal:47832",
  "created_at": "2026-12-16T00:48:52",
  "values": { "local_base_url": "...", "local_model": "...", "llm_usage_policy": "local_only" }
}
```

> `values` 仅示意，实际会写入该 scope 的全部非密钥字段。

按 `scope` 截取字段：

| scope | 包含字段 |
| -- | -- |
| `local` | `local_base_url`、`local_model`、本地超时/重试/no reasoning/提示，以及 `llm_usage_policy` |
| `external` | `external_base_url`、`external_model`、外部超时/重试/no reasoning/提示，以及 `llm_usage_policy` |
| `all` | 两条通道 + `llm_usage_policy` |

约束：

- **API Key 永远不进版本**，应用版本也不会写密钥；
- 应用时只合并该版本记录的字段，另一条通道原样保留；
- 最多 20 版，同名拒绝，避免列表变成垃圾场。

### 3.3 接口

| 方法 | 路径 | 作用 |
| -- | -- | -- |
| GET | `/api/admin/assistant-settings/presets` | 版本列表（不含密钥） |
| POST | `/api/admin/assistant-settings/presets` | 把当前已保存参数存成一版 |
| POST | `/api/admin/assistant-settings/presets/{id}/apply` | 应用某一版 |
| DELETE | `/api/admin/assistant-settings/presets/{id}` | 删除某一版 |

### 3.4 页面

设置 → 灵境小助手 → 参数版本：

- 输入版本名、选择“只存本地通道 / 只存外部通道 / 两条通道都存”，点“存为版本”；
- 列表显示版本名、通道标签、时间、运行模式和模型；
- 每行可直接“应用”或“删除”；
- 应用本地版本后提示“外部通道地址与密钥没有改动”。

![参数版本](../assets/settings-presets.png)

## 4. 参数验证

保存并应用「本地 Strata 全量测试」后，对比外部通道：

| 字段 | 应用前 | 应用后 |
| -- | -- | -- |
| external_base_url | `https://discovery-api.intern-ai.org.cn/v1` | 同左 |
| external_model | `deepseek-v4.1-flash-1017` | 同左 |
| external_timeout_s | 120 | 120 |

接口返回的版本字段只有：

```
local_base_url, local_model, local_timeout_s, local_max_attempts,
local_retry_base_delay_s, local_retry_max_delay_s, local_no_reasoning,
local_prompt_suffix, local_error_hint, local_degraded_notice, llm_usage_policy
```

没有 `external_*`，也没有任何 `*_api_key`。

UI 冒烟结果：

| 检查 | 结果 |
| -- | -- |
| 参数版本区块显示 | 通过 |
| 已有版本「本地 Strata 全量测试」显示 | 通过 |
| 新建「UI 冒烟版本」 | 通过 |
| 应用并出现“外部通道地址与密钥没有改动” | 通过 |
| 删除后列表只剩目标版本 | 通过（接口复核） |

## 5. 全量测试结果

| 项目 | 命令 / 方式 | 结果 |
| -- | -- | -- |
| 后端 pytest | 容器内 `python -m pytest tests -q` | **143 passed**，4.32s |
| 前端 Vitest | `npm run test` | **56 文件 / 431 用例通过**，28.5s |
| 前端构建 | `npm run build` | 通过（tsc + vite） |
| 真实本地对话 | `POST /api/assistant/chat` | 200，3.03s，回答“在线” |
| 主站 `/health` | HTTP | 200 |
| Lite `/health` | HTTP | 200 |
| 参数版本路由（Lite） | `app.routes` | 已注册 |
| 参数版本前端资源（Lite） | 镜像内 grep | `SettingsPage-*.js` 含“参数版本” |

后端用例包含本轮新增的 4 条参数版本语义测试：

1. 本地快照不包含 `external_*` 和密钥；
2. 应用本地版本后，外部地址、模型、密钥保持当前值；
3. 版本值不能覆盖 API Key；
4. 未知 scope 直接拒绝。

`test_lite_profile.py::test_lite_health_uses_lite_boundary` 在容器内正常通过；宿主复现时的挂起来自 DB 不可达，不是代码失败。

## 6. 部署与提交

| 项 | 状态 |
| -- | -- |
| 主站 backend / worker | 重建并启动，healthy |
| Lite backend | 重建并启动，healthy |
| Lite frontend | 重建并启动，healthy |
| 主站前端 | `dist` 重建（容器挂载，立即生效） |
| 提交 | `c998262 feat: 灵境小助手参数版本，按通道隔离且密钥不进版本` |
| 远端 | 已推送 `origin/main` |

## 7. 风险与后续

1. **数据库连接没有超时**：`psycopg` 未设置 `connect_timeout`，DB 不可达时请求会阻塞到系统层超时。容器内正常，但宿主直跑或 DB 故障时会长时间挂住，建议后续给引擎加 3–5s 连接超时。
2. **向量检索仍降级**：Strata 不提供 `/v1/embeddings`，`EMBEDDING_BASE_URL` 还指向未启动的 `127.0.0.1:1234`。本轮未处理，混合检索的向量召回仍是降级状态。
3. **版本没有审计日志**：目前只记录创建时间，谁在什么时候应用了哪一版没有落库；如果后面要多人共用，需要补一条审计。
4. **主站与 Lite 的版本库相互独立**：各自存在自己的数据库里，不共享；同名版本在两边的内容可能不同。
5. **本地模型能力边界没变**：简单对话、Lite 对话可用；面试答案评估这类长结构化输出在本地仍会超时，重任务继续走外部或接受降级。

## 8. 怎么用

1. 打开设置 → 灵境小助手；
2. 先把当前参数调好并点“保存小助手设置”；
3. 在“参数版本”里填名字、选通道，点“存为版本”；
4. 需要切换时点对应版本的“应用”，看“当前实际生效”是否同步；
5. 外部通道要恢复时，应用一个 external 或 all 范围的版本即可，本地地址不会被动。

## 9. 后续变化（2026-12-16 晚）

- **测试基线**：后端全量 **180 passed，2 skipped**（隔离测试库 `p2learning_test` + Redis DB 1）；前端 **59 文件 / 451 用例通过**；`npm run build` 通过。
- **参数默认值**：`local_timeout_s` 默认值在该报告之后从 180s 调到 **600s**（`schemas.py` / `database.py` / `admin_settings.py`），参数版本的 local scope 仍只保存 `local_*` 与 `llm_usage_policy`，密钥仍不进版本；生产库已写入 600。
- **本地长任务结论更新**：第 7 节第 5 条「本地模型长结构化输出仍会超时」已被超时放宽 + 队列化覆盖——面试计划本地单次 900s / 预算 930s，`max_tokens` 按题量动态算（20 题 = 10200，上限 12000）；120 分钟计划实测 **296s 完成 19 题**，不再超时。
- **后台队列**：面试计划 / JD 改为 `interview_plan_jobs` 表 + RQ `interview_plan` 队列 + 独立 `interview-worker`，刷新页面可恢复；双通道运行参数本身未受队列改造影响。
- **仍成立的风险**：第 7 节第 1（DB 连接缺超时）、2（Strata 无 `/v1/embeddings`，向量召回降级）、3（版本无审计）、4（主站/Lite 版本库独立）仍成立。
- 详细说明见 `docs/interview/2026-12-16-interview-plan-ai.md` 第十、十一节与 `docs/guides/config-tuning-playbook.md`。

## 10. 后续变化（2026-12-17）

- **检索模型已接上外部免费模型**：第 7 节风险 2“Strata 无 `/v1/embeddings`、向量召回降级”已不再成立；当前 embedding 为 SiliconFlow `BAAI/bge-m3`（1024 维），rerank 为 `BAAI/bge-reranker-v2-m3`，真实检索返回 `cross_encoder`、无降级。限流与退避见 `docs/architecture/2026-12-16-siliconflow-rate-limit.md`。
- **模型快捷选型（`e344afb`）**：聊天助手与 AI 面试计划支持单次选择本地/外部通道及具体模型；设置页增加外部常用模型快捷 chips；显式选型严格单通道，`auto` 才按系统策略兜底。预设参数版本仍按 local / external / all 隔离，密钥不进版本。
- **退避策略（`aa59ca7` + 既有 `llm.py`）**：本地/外部默认超时与尝试次数仍为 600s/2 与 120s/3（生产库实测），新增统一的错误分类、provider 节流、指数退避、429 `Retry-After`、预算与跨通道降级文档；embedding/rerank 增加 RPM+TPM 滑动窗口、429/5xx 重试与共享冷却。完整章节见 `docs/architecture/2026-12-17-model-backoff-strategy.md`。
- **测试口径**：2026-12-17 新增 `backend/tests/test_upstream_rate_limit.py` 14 例通过，后端测试文件数 35；此前 12-16 晚间全量基线 180 passed / 2 skipped（之后 v7.6.1 为 191 passed / 2 skipped）与前端 451 用例均为历史节点，全量未在本轮重跑。

## 11. 2026-12-17 晚间增补（RX 7800 XT 全量实测与互相兜底）

- **硬件与版本**：显卡换为 AMD Radeon RX 7800 XT（驱动 `32.0.32029.2010`），产品版本 `v7.6.1`，Git 基线 `bab276a`。
- **全量测试**：本地 Qwen4 + SiliconFlow（`BAAI/bge-m3` / `BAAI/bge-reranker-v2-m3`）方案下，后端 **228 passed / 2 skipped**（35 文件，19.72s），前端 **61 文件 / 469 用例通过**（29.61s），`npm run build` 通过。
- **真实探活**：本地 Qwen4 中等生成约 55.7 tok/s，外部 DeepSeek V4.1 Flash 同级生成约 171.9 tok/s；真实混合检索返回 `cross_encoder`、`degraded=[]`。
- **策略与参数**：生产库改为 `llm_usage_policy=local_first`（本地优先、外部兜底），本地 600s / 2 次 / 退避 1.0→8.0s；外部 120s / 3 次 / 退避 1.0→8.0s；两通道 `no_reasoning=true`。真实本地/真实外部验证了 `local→external` 与 `external→local` 两个方向均能兜底并返回降级元数据。
- **参数版本**：已新增 `7800XT本地优先外部兜底-2026-12-17-v7.6.1`（id `aec4a760`，scope `all`，不含密钥）；原有「本地 Strata 全量测试」(`df6b8b05`，`local_only`) 保留。
- 详见 `docs/quality/2026-12-17-local-llm-full-test-7800xt.md`。