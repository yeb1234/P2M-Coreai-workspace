# P2 双 LLM 网络切换与兜底验收报告

> 状态：部分现行（最后校对 2026-12-17；第十二节为最新补充）

日期：2026-12-13

分支：`feat/p2-dual-llm-runtime`

范围：P2 Media（主站）+ P2 Lite

状态：部分现行（第一至九节为 2026-12-13 验收留档；2026-12-16 起本地超时与面试长任务已变化，见第十节与第十一节；2026-12-17 模型快捷选型、默认外部模型与退避策略见第十二节）

> 后续变化提示：第 2 节「本地 180s / 面试评估 45s」与第 7.2 节「本地重任务不可用」是 12-13 的当时事实。12-16 测试阶段已把本地超时下限提到 300s、默认 `local_timeout_s` 调到 600s，并给面试计划 900s / 预算 930s + 独立后台队列；最新参数以 `docs/guides/config-tuning-playbook.md` 和 `docs/interview/2026-12-16-interview-plan-ai.md` 第十、十一节为准。

## 1. 这轮做了什么

P2 现在同时保存两条 OpenAI 兼容通道，设置页可手动切换，运行时按策略自动兜底：

| 通道 | 地址 | 模型 | Key 状态 |
| -- | -- | -- | -- |
| 本地 | `http://host.docker.internal:47832/v1` | `qwen4-35b-a3b-compact` | 已配置（Strata；不校验 Key） |
| 外部 | `https://discovery-api.intern-ai.org.cn/v1` | `deepseek-v4.1-flash-1017` | 已配置（67 字符，页面掩码显示） |

Strata 的端口要分清：桌面壳在 `47831`，只监听 `127.0.0.1`，容器从
`host.docker.internal` 过来会被拒（HTTP 403）；真正对外提供 `/v1` 的推理引擎在
`47832`。设置页本地卡片点「自动探测」会扫一遍常见端口，把能用的地址和已加载模型
直接填好，不必记这两个端口。

两条通道各自保存：

- 超时时间
- 最大尝试次数
- 首次退避 / 退避上限
- 是否关闭思考链（no reasoning）
- 系统提示追加
- 报错追加提示
- 降级提示（支持 `{from}` / `{to}` 占位符）

四种运行模式：

1. 先本地，失败后外部（`local_first`）
2. 先外部，失败后本地（`external_first`）
3. 只用本地（`local_only`）
4. 只用外部（`external_only`）

主站当前默认：**`external_first`**。外部正常时走 DeepSeek；外部不可达/限流耗尽重试后切本地 Qwen4。断网演示可在设置页切 `local_only`。

Lite 当前仍默认 `local_only`，但 `.env` 已写入同一外部地址、Key、模型；设置页可切到外部或双向兜底。

## 2. 当前实际生效参数

主站数据库 `p2learning.app_settings.assistant_runtime_settings`：

| 参数 | 本地 | 外部 |
| -- | -- | -- |
| 超时 | 180s | 120s |
| 最大尝试 | 2 次 | 3 次 |
| 退避 | 1.0s → 8.0s | 1.0s → 8.0s |
| no reasoning | 开启 | 开启 |
| 配置完整 | 是 | 是 |

补充：面试评估这类长结构化输出不走本地 180s。代码里本地单次压到 **45s、1 次尝试**，失败后按策略切外部；`local_only` 下 45s 内返回可读 502，不再把页面挂 5–6 分钟。

> 后续变化（2026-12-16）：测试阶段本地调用增加了 300s 下限，设置默认 `local_timeout_s` 改为 600s（生产库已写 600）；`build_chat_model` 对本地通道取 `max(显式值, local_timeout_s, 300)`，上述 45s 已不再生效。面试计划另有 900s 显式超时与后台队列，详见第十一节。

## 3. 常用功能实测矩阵

同一套测试请求，分别在 `external_only` 和 `local_only` 下跑。时间是 HTTP 端到端（包含通道重试/429 等待）。

| 功能 | 外部 DeepSeek | 本地 Qwen4 | 结论 |
| -- | -- | -- | -- |
| 主站简单对话 | 200，0.7–12.4s（正常 0.7–1.4s，429 时 12s+） | 200，2.53s | 都可用；外部正常时更快 |
| 主站面试题讲解 | 200，1.43s | 200，40.37s | 外部明显快，本地可用但慢 |
| 笔记 AI 总结 | 200，1.04s（无 429）；20.98s（连续 429 后第 3 次成功） | 200，12.96s | 外部正常时约 1s；429 会拖到 20s |
| 面试答案评估 | 200，13.8–19.9s，score=62 | **45.12s 超时，502** | 外部可用；本地不可用于该功能 |
| 混合检索 | 200，0.77–1.63s，3 条 | 200，0.55s，3 条 | 本地快，但本地策略跳过外部 rerank，排序质量弱 |
| Lite 简单对话 | 200，0.61s | 200，0.78s | 都可用 |

外部面试评估在 429 后第 3 次成功，落库 `provider=external`、`latency_ms=13773`、`score=62`；外部网关的限流是当前最大的延迟波动源。

外部正常调用时 token 记录（聊天）：

- 简单对话：约 2.6k input tokens，0 cache hit
- 带页面上下文：约 0.7k miss + 1.7k hit
- SSE 简单对话：约 3.9k input tokens

本轮外部调用控制在个位数请求、总输入约 2 万 token 量级，没有跑长文/批量生成。

## 4. 兜底实测（真实外部 Key 已配置）

用坏地址模拟通道故障，验证双向切换和前端提示：

| 场景 | 结果 |
| -- | -- |
| `external_first` + 外部坏地址，同步 | 200，16.5s，本地回答“兜底可用。” |
| `external_first` + 外部坏地址，SSE | 200，16.455s，`provider=local`、`degraded_from=external` |
| `local_first` + 本地坏地址，SSE | 200，1.068s，`provider=external`、`degraded_from=local` |

SSE `done` 事件实际返回：

```json
{
  "provider": "local",
  "degraded_from": "external",
  "degraded_notice": "已切换到本地 Qwen4 通道，回答速度会受本机资源影响。"
}
```

反向：

```json
{
  "provider": "external",
  "degraded_from": "local",
  "degraded_notice": "已切换到外部 DeepSeek 通道，将按网络与额度情况计费。"
}
```

两条自定义提示都能从设置页分别改，前端聊天面板会显示“主通道失败，由备用模型生成”+ 对应通道提示。

## 5. 这轮修掉的问题

1. **SDK 内层重试和业务重试叠加**

   `ChatOpenAI` 原来自己按 `max_retries` 重试，`call_with_retry` 外层又重试，设置页写 2 次实际可能打 4–9 次。面试评估曾因此从 75s 拖到 300s+。现在 SDK `max_retries=0`，只由业务层统一重试，设置页的次数和日志里的 `llm_attempt` 对得上。

2. **本地重任务没有上限**

   面试评估本地单次 45s、1 次尝试；`local_only` 45s 返回 502，`local_first` 45s 后切外部。修复前实测 302s/384s 才返回 502。

3. **检索重复命中**

   `dedupe_overlapping()` 增加 `segment_id` 与正文指纹去重；同一段被两个索引 ID 命中时不再返回两条一模一样的结果。

4. **外部报错提示仍写死旧模型名**

   主库 `external_error_hint` 已改为“请确认外部通道地址、API Key、余额和模型名是否正确。”，不再提示 `deepseek-flash`。

## 6. 自动化与部署验证

| 项目 | 结果 |
| -- | -- |
| 后端 pytest | **134 passed，1 deselected**，11.76s |
| 前端 Vitest | **55 文件 / 428 用例通过**，26.83s |
| 真实后端 E2E 烟测 | **1 passed（4.8s）** |
| 后端 `py_compile` | 通过 |
| 主站 `/health` | 200 |
| Lite `/health` | 200 |
| 主站后端镜像 | `p2-siteyeb-backend:3.0` 重建并启动 |
| 主站前端镜像 | `p2-siteyeb-frontend:3.0`（本轮未改前端） |
| Lite 后端镜像 | `p2-siteyeb-lite-backend:7.2` 重建并启动 |

唯一被排除的后端测试仍是 `tests/test_lite_profile.py::test_lite_health_uses_lite_boundary`：测试环境连 `127.0.0.1:5432` 无监听会挂住，不是代码失败；容器内两套 `/health` 都正常。

## 7. 不好用的地方 / 风险

### 7.1 外部网关 429 很密

- 连续请求会返回 `429 Channel rate limit reached for model`；
- 正常暖机请求 0.7–1.4s，但 429 后要等 5s/10s 退避，端到端会变成 12–21s；
- 混合检索的外部 rerank 也会被 429 打回 RRF，表现为 `rerank_used=true`、`rerank_mode=llm_fallback`，但结果没有 `rerank_score`；
- 这不是模型慢，是网关限流。日常建议把外部 `max_attempts` 保持 3，`retry_base_delay_s` 可调到 5s，减少无效猛撞。

### 7.2 本地 Qwen4 只适合轻量功能

- 简单对话 2.5s、Lite 0.8s、笔记总结 13s 可用；
- 面试题讲解 40s，能出结果但体验差；
- 面试答案评估 45s 超时，**本地不可用**；
- 本地策略下混合检索会跳过外部 rerank（代码故意如此，避免本地优先时白等外部超时），排序质量明显弱于外部正常 rerank；
- 结论：本地只做断网兜底和轻量问答；重任务用外部，或接受 `local_first` 的 45s 额外等待。

### 7.3 其他

- Lite 尚未用外部通道做默认策略，需要手动切；Lite 的 `assistant_runtime_settings` 行仍未落库，首次保存面板后才会写入自定义提示。
- `rerank_used` 目前是“请求了 rerank 且产生了 rerank_ms”，本地策略跳过时仍可能显示 true；这是展示语义问题，不影响返回结果。
- 前端普通 `docker compose build frontend` 可能复用旧层；本轮未改前端，后续改面板仍需 `--no-cache`。
- 后台 OTel 仍在尝试访问宿主 `1275` 端口并打网络不可达日志，制造日志噪音，不影响对话。
- 外部 Key 只写入 `.env` 和数据库；`.env` 已被 `.gitignore` 忽略，不能提交。

## 8. 怎么切换

1. 打开主站 `http://127.0.0.1:12302` 或 Lite `http://127.0.0.1:12315`；
2. 设置 → 灵境小助手；
3. 在“运行模式 / 兜底方案”选择四种模式之一；
4. 需要微调时展开对应通道的“高级运行参数”，改超时、尝试次数、退避、no reasoning、提示追加；
5. 点“保存小助手设置”，看“当前实际生效”是否同步变化；
6. 用“连接测试”分别测本地 / 外部通道。

## 9. 分支与合并

- 功能分支：`feat/p2-dual-llm-runtime`，提交 `cba5959`
- 已用 fast-forward 合并到 `main`；合并后补了报告状态提交（本文件）
- 双 LLM 相关 17 个文件已提交；工作区仍有切分支前就存在的其它未提交变更，没有混进这次提交
- 未推送远端；需要时再 `git push origin main`

## 10. 运行参数版本（2026-12-16 追加）

本地模型换成 Strata 之后，改本地地址/模型时很容易把外部通道一起覆盖。这轮补了「参数版本」：

- 存储：`app_settings.assistant_runtime_presets`，JSON 列表，最多 20 版；
- 服务：`backend/app/services/assistant_presets.py`，按 `scope` 截取字段：
  - `local`：`local_*` + `llm_usage_policy`
  - `external`：`external_*` + `llm_usage_policy`
  - `all`：两条通道 + `llm_usage_policy`
- **API Key 永远不进版本**；应用版本时也不会写密钥，库里原有密钥保持不变；
- 应用版本只合并该版本记录的字段，另一条通道原样保留；
- 设置页 → 灵境小助手 → 「参数版本」：填名字、选通道、存为版本；列表里可应用/删除。

接口：

| 方法 | 路径 | 作用 |
| -- | -- | -- |
| GET | `/api/admin/assistant-settings/presets` | 版本列表（不含密钥） |
| POST | `/api/admin/assistant-settings/presets` | 把当前已保存参数存成一版 |
| POST | `/api/admin/assistant-settings/presets/{id}/apply` | 应用某一版 |
| DELETE | `/api/admin/assistant-settings/presets/{id}` | 删除某一版 |

本轮保存并应用了「本地 Strata 全量测试」（`local` 范围，`local_only`，`host.docker.internal:47832/v1` + `qwen4-35b-a3b-compact`）。应用前后外部三项完全一致：

```
https://discovery-api.intern-ai.org.cn/v1 | deepseek-v4.1-flash-1017 | timeout 120
```

### 10.1 本地 LLM 下的全量测试

Windows 宿主连不到 compose 里的 Postgres（5432 未映射），在宿主跑测试会在 `backend_health()` 的 DB 探测处挂住。改为在 `p2-siteyeb-backend-1` 里跑：容器内 DB/Redis 网络可达，`OPENAI_BASE_URL` 已是 `host.docker.internal:47832/v1`。

容器没有 pytest，临时把宿主 venv 的 `pytest/_pytest/pluggy/iniconfig/packaging/pygments/py` 打包进 `/tmp/pytestdeps`（`PYTHONPATH` 指向它），跑完即删。

| 项目 | 结果 |
| -- | -- |
| 后端 pytest（容器内，local_only） | **143 passed**，4.32s |
| 前端 Vitest | **56 文件 / 431 用例通过** |
| 前端 `tsc -b && vite build` | 通过 |
| 真实本地对话 | `POST /api/assistant/chat` 200，3.03s，答「在线」 |
| 参数版本 UI 冒烟 | 区块/新建/应用/删除均通过，应用提示「外部通道地址与密钥没有改动」 |

注意：`test_lite_profile.py::test_lite_health_uses_lite_boundary` 在容器内可正常跑过；宿主复现时的挂起来自 DB 不可达，不是代码失败。

## 十一、2026-12-16 追加：本地超时放宽与面试长任务队列化

12-13 以后项目继续前进了两轮，本节只记录与双通道运行参数相关的后续变化：

- **超时放宽（提交 `dda9ec7`）**：`services/llm.py` 增加 `LOCAL_TEST_TIMEOUT_FLOOR_S = 300`；`build_chat_model` 本地通道取 `max(显式超时, local_timeout_s, 300)`；`local_timeout_s` 默认 180 → 600（`schemas.py`、`database.py`、`admin_settings.py`、`AISettingsSection.tsx`），生产库 `assistant_runtime_settings` 已写入 600。结果是当前所有本地 LLM 调用至少等 600s（测试阶段有意为之，生产前应分档收紧）。
- **面试计划 / JD 专属预算**：`services/interview_plan.py` 本地计划单次 900s / 总预算 930s，JD 600s / 630s；`_plan_max_tokens()` 本地按题量算 `max(4600, min(12000, 1800 + 题数×420))`，20 题 = 10200，不再被 3400 截断。
- **队列化（提交 `e5cde73`）**：面试计划 / JD 从同步 200 改为 `POST → 202 + job`，状态存 `interview_plan_jobs` 表（按 `user_id + kind` 隔离，部分唯一索引去重）；独立 `interview-worker` 消费 `p2:queue:interview_plan`，单任务 timeout 25 分钟、最多 2 次尝试、最终失败只退一次 `ai_daily` 配额；前端 2s 轮询并支持刷新恢复 + 标签页持久化。
- **实测**：20 分钟 3 题队列任务 66s 完成；120 分钟（约 20 题）在本地 `qwen4-35b-a3b-compact` 下 **296s 完成 19 题**，刷新页面后自动恢复并最终自动渲染，无 timeout。
- **自动化基线**：后端 **180 passed，2 skipped**；前端 **59 文件 / 451 用例通过**；`npm run build` 通过。
- **文档入口**：详细经历见 `docs/interview/2026-12-16-interview-plan-ai.md` 第十、十一节；参数清单与调优原则见 `docs/guides/config-tuning-playbook.md`；任务机制见 `docs/guides/background-tasks.md`。
- **同日再更新（v7.3.1）**：本地计划超时提升到 1800s / 预算 1830s、JD 1200s / 1230s、队列 timeout 40 分钟；本地通道构造模型显式 `streaming=True` 修复 LangChain `.stream()` 退化回 `invoke()`，新增 `progress_text` 实时进度（迁移 `c3d4e5f6a7b8`）；真实 120 分钟 / 20 题 304.1s 完成，前端基线 60 文件 / 455 用例、后端 184 passed / 2 skipped。详见 `docs/interview/2026-12-16-interview-plan-ai.md` 第十二节。
- **同日再更新（v7.4.0）**：按实测耗时把超时收敛回正常：本地计划单次 900s / 预算 930s、JD 600s / 630s、队列 job timeout 20 分钟（每次重试是新的 RQ job，各自享有 20 分钟）；新增持久化生成日志表 `interview_plan_job_logs`（迁移 `d4e5f6a7b8c9`）与按用户隔离的生成历史/日志/删除接口；前端基线 60 文件 / 457 用例、后端 185 passed / 2 skipped。详见 `docs/interview/2026-12-16-interview-plan-ai.md` 第十三节。
- **同日再更新（v7.5.0）**：新增 `interview_archives`（迁移 `e5f6a7b8c9d0`），JD / 生成题库 / 考生简历三类资料档案独立于任务历史保存并自动/手动归档；前端基线 60 文件 / 458 用例、后端 188 passed / 2 skipped。详见 `docs/interview/2026-12-16-interview-plan-ai.md` 第十四节。

## 十二、2026-12-17 追加：模型快捷选型、当前默认值与退避策略

12-13 报告里的“按策略整轮切本地/外部”已经扩展为“系统策略兜底 + 单次快捷选型”，且外部默认模型与检索模型均有变化：

- **聊天与面试出题快捷选型（`e344afb`）**：聊天助手输入区可直接切本地/外部并选具体模型；AI 面试计划/JD 页新增本地/外部通道与推荐模型 chips；设置页提供外部常用模型快捷 chips。快捷选显式 `local` 或 `external` 时严格单通道，不跨通道切换；只有 `auto` 才按 `llm_usage_policy` 走 `fallback_order`。
- **当前生产库实测（2026-12-17 晚，隐藏密钥）**：`local_base_url=http://host.docker.internal:47832/v1`、`local_model=qwen4-35b-a3b-gsq-rco-q3_k_xxs`、`local_timeout_s=600`、`local_max_attempts=2`；`external_base_url=https://discovery-api.intern-ai.org.cn/v1`、`external_model=deepseek-v4.1-flash-1017`、`external_timeout_s=120`、`external_max_attempts=3`；两通道退避基数 `1.0s`、上限 `8.0s`；`llm_usage_policy=local_first`（本地优先、外部兜底；12-17 早间 `local_only` 已保留为参数版本 `df6b8b05`）。全量测试与双向兜底实测见 `docs/quality/2026-12-17-local-llm-full-test-7800xt.md`；2026-12-17 下午 Strata 实际加载名变更后的 10 场景压力测试见 [2026-12-17-strata-llm-stress-test.md](../quality/2026-12-17-strata-llm-stress-test.md)（旧配置里的 `qwen4-35b-a3b-compact` 会 404 并触发外部兜底，已改为当前加载名）。第一至九节中的旧外部模型名（如 `Sage-S2.1-Flash`）与默认 `external_first` 仅作当时留档，不再代表现行。
- **检索侧不再降级**：embedding 走 SiliconFlow `BAAI/bge-m3`（1024 维），rerank 走 `BAAI/bge-reranker-v2-m3`；新增共享限流与 429/5xx 退避（`aa59ca7`），真实检索已验证返回 `cross_encoder`、无降级。
- **策略细节**：LLM 九类错误分类、`ProviderThrottle`、指数退避 / 429 `Retry-After` / 总预算、各业务尝试矩阵及 embedding/rerank RPM+TPM 限流统一见 [2026-12-17-model-backoff-strategy.md](2026-12-17-model-backoff-strategy.md)；硅基流动口径见 [2026-12-16-siliconflow-rate-limit.md](2026-12-16-siliconflow-rate-limit.md)。
