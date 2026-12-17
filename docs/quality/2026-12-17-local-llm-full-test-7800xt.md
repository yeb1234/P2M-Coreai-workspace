# P2 本地 LLM 全量测试与互相兜底参数记录（RX 7800 XT，2026-12-17）

> 状态：现行实测记录。测试时点：2026-12-17 02:00–02:10（Asia/Shanghai）。
> 后续变更（2026-12-17 14:52）：本机 Strata 当前加载模型为 `qwen4-35b-a3b-gsq-rco-q3_k_xxs`，生产库与 `.env` 的 `local_model` 已同步，详见 [2026-12-17-strata-llm-stress-test.md](2026-12-17-strata-llm-stress-test.md)。

## 1. 版本与运行环境

| 项 | 值 |
| -- | -- |
| 产品版本 | **v7.6.1**（`frontend/package.json`、`/health` 返回 `version=7.6.1`） |
| Git 基线 | `bab276a`（docs: 同步模型退避策略与快捷选型文档） |
| 主站地址 | 前端 `http://127.0.0.1:12302`，后端 `http://127.0.0.1:12402` |
| 容器镜像 | `p2-siteyeb-backend:3.0`、`p2-siteyeb-frontend:3.0`（compose 容器运行中，backend healthy） |
| 显卡 | **AMD Radeon RX 7800 XT**，驱动 `32.0.32029.2010`（WMI `AdapterRAM` 为 32 位字段，仅作设备识别，不代表 16GB 显存口径） |
| 本地 LLM | Strata `http://127.0.0.1:47832/v1`（容器内 `http://host.docker.internal:47832/v1`），模型 `qwen4-35b-a3b-compact` |
| 外部 LLM | 端砚 `https://discovery-api.intern-ai.org.cn/v1`，默认模型 `deepseek-v4.1-flash-1017` |
| Embedding | SiliconFlow `BAAI/bge-m3`，1024 维；RPM `300` / TPM `150000` / 超时 `120s` / 最多 `5` 次 / 退避 `1→30s` |
| Reranker | SiliconFlow `BAAI/bge-reranker-v2-m3`；RPM `300` / TPM `100000` / 超时 `12s` / 最多 `4` 次 / 退避 `1→20s` |
| 测试隔离环境 | 测试库 `p2learning_test`（PostgreSQL `127.0.0.1:12502`）+ Redis DB 1（`127.0.0.1:12602/1`） |

> 本轮未重建镜像、未改代码；只跑了测试、真实模型探活、兜底验证，并保存运行时参数与参数版本。

## 2. 全量测试结果

| 层 | 命令 / 方式 | 结果 |
| -- | -- | -- |
| 后端全量 pytest | 宿主 venv `python -m pytest tests -q`，环境指向测试库 / Redis DB1 / 本地 Qwen4 / `LLM_USAGE_POLICY=local_first` | **228 passed，2 skipped**，19.72s（35 个测试文件；仅 1 条 anyio 弃用告警） |
| 前端全量 Vitest | `npm run test` | **61 个测试文件 / 469 个用例全部通过**，29.61s |
| 前端构建 | `npm run build`（`tsc -b && vite build`） | 通过，1.93s |
| 后端健康接口 | `GET http://127.0.0.1:12402/health` | `status=ok`、`version=7.6.1`、PostgreSQL 17.12 / pgvector 0.8.7、无长事务与阻塞查询 |

口径说明：

- 后端全量套件中大部分业务单测会 monkeypatch 上游 LLM；它们验证的是本地优先配置下的业务逻辑、缓存、队列、检索与路由行为，不等于 228 个用例都真实请求了模型。
- 真实模型与检索链路由下面的独立探活与兜底验证覆盖。
- 此前 2026-12-16 的基线是后端 191 passed / 2 skipped、前端 61 文件 / 463 用例；本轮新增到后端 228 / 前端 469 是当前仓库测试数变化，不是放宽了断言。

## 3. 真实模型与检索探活

| 探针 | 结果 |
| -- | -- |
| 本地 Qwen4 短问答 | HTTP 200，0.50s；返回“在线”；`completion_tokens=2` |
| 外部 DeepSeek V4.1 Flash 短问答 | HTTP 200，0.33s；返回“在线”；`completion_tokens=2` |
| 本地 Qwen4 中等生成（5 条 FastAPI 优化建议） | HTTP 200，2.55s；142 tokens；约 **55.7 tok/s** |
| 外部 DeepSeek V4.1 Flash 同级生成 | HTTP 200，0.58s；100 tokens；约 **171.9 tok/s** |
| Embedding | 2 条文本，1024 维，0.28s |
| Reranker | 3 条文档，0.17s，返回分数与下标 |
| 混合检索 `hybrid_search("FastAPI 接口性能优化", top_k=5)` | 5 条命中，`degraded=[]`，`rerank_mode=cross_encoder`，总耗时 0.95s；`embed_ms=190.3`、`vector_ms=327.5`、`rerank_ms=396.7` |

本地 7800 XT 的吞吐比旧 3070 Ti 阶段明显更稳；短问答与中等生成均未触发超时。外部 V4.1 Flash 吞吐更快，但费用敏感场景仍以本地为主、外部只做兜底。

## 4. 互相兜底验证（真实本地 + 真实外部）

在 backend 容器内调用 `call_with_fallback`，把首选通道模拟成 `requests.ConnectionError`，另一通道执行真实 `build_chat_model(...).invoke(...)`；`retries_per_provider=1`，不等待长退避。

| 策略 | 用例 | 结果 |
| -- | -- | -- |
| `local_first` | 本地正常 | `provider=local`，`degraded=false`，`attempts=1`，314–441ms，返回“本地” |
| `local_first` | 本地故障 → 外部兜底 | `provider=external`，`degraded=true`，`degraded_from=local`，`attempts=2`，346–386ms，返回“外部”，`CallMeta.note()` 生成外部降级提示 |
| `external_first` | 外部正常 | `provider=external`，`degraded=false`，`attempts=1`，216ms，返回“外部” |
| `external_first` | 外部故障 → 本地兜底 | `provider=local`，`degraded=true`，`degraded_from=external`，`attempts=2`，205ms，返回“本地”，`CallMeta.note()` 生成本地降级提示 |

结论：两条通道的真实网络调用都可用，**local→external 与 external→local 两个方向的跨通道兜底均能返回结果并带降级元数据**。注意：设置页/快捷按钮里显式选“本地 LLM”或“外部 LLM”仍严格单通道，不跨通道；只有 `auto` 按 `llm_usage_policy` 走兜底。

## 5. 本轮保存的具体参数

写入口：生产库 `app_settings.assistant_runtime_settings`（并同步 `transcription_settings.llm_usage_policy`、`.env` 默认 `LLM_USAGE_POLICY=local_first`）。

| 参数 | 保存值 | 说明 |
| -- | -- | -- |
| `llm_usage_policy` | **`local_first`** | 本地 Qwen4 优先；本地失败后自动切外部 DeepSeek V4.1 Flash |
| `local_base_url` / `local_model` | `http://host.docker.internal:47832/v1` / `qwen4-35b-a3b-compact` | 与 7800XT 本机 Strata 一致 |
| `local_timeout_s` | `600` | 保留长输出余量；代码还有 `LOCAL_TEST_TIMEOUT_FLOOR_S=300` 下限，面试计划 900s / JD 600s 的显式超时优先 |
| `local_max_attempts` | `2` | 本地重试预算，429/5xx/网络异常才重试 |
| `local_retry_base_delay_s` / `local_retry_max_delay_s` | `1.0` / `8.0` | 指数退避；429 仍按 `max(5s, Retry-After, 指数)` 封顶 30s 并共享冷却 |
| `local_no_reasoning` | `true` | 本地 Qwen4 关闭思考链，避免吃光 `max_tokens` |
| `external_base_url` / `external_model` | `https://discovery-api.intern-ai.org.cn/v1` / `deepseek-v4.1-flash-1017` | 与现状一致，未改外部地址与密钥 |
| `external_timeout_s` | `120` | 外部单次超时 |
| `external_max_attempts` | `3` | 外部重试最多 3 次（含首次） |
| `external_retry_base_delay_s` / `external_retry_max_delay_s` | `1.0` / `8.0` | 与本地分开配置 |
| `external_no_reasoning` | `true` | DeepSeek V4.1 Flash 关闭思考链 |
| 本地/外部降级提示文案 | 保留原有自定义文案 | 本地通道：已切换到本地 Qwen4；外部通道：已切换到外部 DeepSeek，将按网络与额度计费 |

已保存参数版本（`app_settings.assistant_runtime_presets`，scope=`all`）：

- 名称：`7800XT本地优先外部兜底-2026-12-17-v7.6.1`
- id：`aec4a760`
- 备注：`RX 7800 XT 32.0.32029.2010；local_first 双向兜底；本地 Qwen4 56 tok/s，外部 V4.1 Flash 172 tok/s；SiliconFlow bge-m3/bge-reranker-v2-m3`
- 版本不包含 API Key；原有版本「本地 Strata 全量测试」(`df6b8b05`，`local_only`) 仍保留，可随时切回断网演示模式。

## 6. 选型建议与边界

1. **默认 `local_first`**：本机 7800 XT 已满足日常问答与检索，优先本地省外部费用；本地服务停掉、超时或上游报错时自动降级到外部 DeepSeek V4.1 Flash，并返回 `degraded_from=local` 提示。
2. **需要质量/速度优先时改 `external_first`**：两条通道参数独立，不用改本地配置即可切换；本轮已验证 external→local 也能真实兜底。
3. **检索侧不降级**：Embedding 与 rerank 均走 SiliconFlow 免费模型，实测 `cross_encoder` 生效；若 SiliconFlow 429/5xx，客户端按共享 RPM/TPM 窗口与退避重试，耗尽后分别降级为纯词法检索 / LLM listwise。
4. **不要混淆显式选型**：聊天/面试快捷选“本地”或“外部”是单通道；只有 `auto` 才使用本记录的 `local_first` 兜底。
5. 本轮只改了运行配置与文档，没有改业务代码；如后续要做“本地模型长任务并发压测”，应另起专项，不在全量单测里假称覆盖。