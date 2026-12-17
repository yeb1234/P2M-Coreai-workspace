# Strata 本地 LLM 压力测试与验收记录（RX 7800 XT，2026-12-17）

> 状态：现行实测记录。测试时间：2026-12-17 14:42–14:52（Asia/Shanghai）。产品版本 `7.7.3`。结论：**模型本身压测通过（10/10 场景）**；但发现并修复了一个会让本地通道静默退外部的配置问题（模型名不一致）。

## 1. 测试环境与对象

| 项 | 值 |
| --- | --- |
| 机器 / 显卡 | TOWER-14700K / AMD Radeon RX 7800 XT，驱动 `32.0.32029.2010` |
| 本地推理 | Strata `http://127.0.0.1:47832/v1`（容器内 `http://host.docker.internal:47832/v1`），进程 `strata` PID 44744 |
| 实际加载模型 | `qwen4-35b-a3b-gsq-rco-q3_k_xxs`，`/v1/models` 状态 `loaded`，`context_length=131072` |
| 推理参数 | `chat_template_kwargs.enable_thinking=false` + `reasoning_effort="none"`，与原应用一致 |
| 应用退避参数 | `local_first`、`local_timeout_s=600`、`local_max_attempts=2`、退避 `1.0→8.0s`（生产库当前值，未改） |
| 压测脚本 | `ops/scripts/strata_llm_stress.py`（标准库，10 个场景，可复跑） |
| 原始结果 | `.tmp/strata_llm_stress_20261217-144240.json`（首轮 9/10）、`.tmp/strata_llm_stress_20261217-144918.json`（复测 10/10） |

## 2. 首要发现：生产库模型名与 Strata 实际加载名不一致（已修复）

- 压测前生产库 `assistant_runtime_settings.local_model` 仍是旧名 `qwen4-35b-a3b-compact`，`.env` 的 `OPENAI_MODEL` 也是旧名。
- Strata 当前只加载 `qwen4-35b-a3b-gsq-rco-q3_k_xxs`。直接用后端应用代码调用本地通道返回：
  `404 model_not_found: The model "qwen4-35b-a3b-compact" is not loaded; currently serving "qwen4-35b-a3b-gsq-rco-q3_k_xxs"`。
- 该错误被分类为 `not_found`（不重试）。在 `local_first` 下会立刻切到外部 DeepSeek，用户看到“能用”，但实际每次聊天/出题都在计费走外部；显式选“本地 LLM”则会直接报错。
- **已做的配置修复**：
  - 通过 `save_assistant_runtime_settings` 把生产库 `local_model` 改为 `qwen4-35b-a3b-gsq-rco-q3_k_xxs`，其余参数（`local_first` / 600s / 2 次 / 退避）保持不变；
  - `.env` 的 `OPENAI_MODEL` 同步改为 `qwen4-35b-a3b-gsq-rco-q3_k_xxs`；
  - 新增参数预设 `Strata压测通过-7800XT-2026-12-17-v7.7.3`（id `b63ffbd6`，scope=`local`），不覆盖旧预设；
  - 旧预设 `aec4a760` / `df6b8b05` 仍留作历史回退，但它们记录的 `qwen4-35b-a3b-compact` 只有在 Strata 改回加载同名模型时才能用。

## 3. 压测场景与结果（复测 10/10 通过）

| # | 场景 | 结果 | 关键数据 |
| --- | --- | --- | --- |
| 1 | 短问答（关闭思考链） | PASS | `0.501s`，返回“在线”，`completion_tokens=2`，`reasoning_tokens=0` |
| 2 | 流式输出 | PASS | `TTFT 0.461s`，总 `1.757s`，105 个内容块，`108` tokens，解码约 `83.3 tok/s` |
| 3 | 招聘信息 JSON 抽取 | PASS | `2.036s`，`77` tokens；字段齐全，技能抽出 7 项，合法 JSON |
| 4 | 面试题批量生成（10 题 JSON） | PASS | `17.284s`，`1370` tokens，约 `79.3 tok/s`；`finish_reason=stop`，10 题字段完整，严格 JSON 合法 |
| 5 | 长上下文 needle（约 29.6k prompt tokens） | PASS | 冷启动（首轮）`16.68s` / `29580` prompt tokens；命中缓存后 `1.519s`（`cached_tokens=29575`）；头/中/尾三个编号全部准确找回 |
| 6 | 长输出持续生成 | PASS | 生成 `1200` tokens 用 `14.385s`，约 `83.4 tok/s`，`2254` 字；`finish_reason=length` 是触达 `max_tokens=1200` 上限，非异常 |
| 7 | 多轮对话记忆 | PASS | `0.437s`；正确回忆交付城市“深圳”与上线日期“2027-01-15” |
| 8 | 连续串行 soak（8 轮混合任务） | PASS | `8/8` 成功，总 `17.847s`，平均 `2.231s`，P95 `3.633s`，平均约 `58.8 tok/s` |
| 9 | 3 路并发请求 | PASS | `3/3` HTTP 200，无 5xx；墙钟 `7.099s`，单请求 `3.054 / 7.093 / 4.886s`（服务端按队列串行化，后到者等待） |
| 10 | 并发后恢复探活 | PASS | `0.267s`，返回“恢复”；压测前后 `/v1/models` 均为 `loaded` |

压测结束时 Strata 进程：Working Set 约 `8.03GB`、Private 约 `17.3GB`，无崩溃或掉载。

### 3.1 结构化输出稳定性补充样本

首轮 10 题 JSON 生成曾出现一次严格 JSON 不合法（`Expecting ',' delimiter`，字符 1001 附近，属于字符串值内未转义英文双引号；应用层 `parse_json_object` 的宽松解析也救不了这种错误）。随后调整压测脚本按应用真实解析口径判定，并额外重复生成：

- 第 2 次全套压测：10 题 JSON 严格合法；
- 额外 5 次 `temperature=0.3`：5/5 严格合法；
- 额外 6 次生产温度 `temperature=0.4`：6/6 合法（严格与应用宽松解析均通过）。

合计 13 次 10 题生成中 **12 次严格合法、1 次失败（约 7.7% 失败率）**。因此：模型可用，但本地大模型偶发的未转义引号问题不能假设 100% 不出现；保留现有宽松 JSON 解析、提示词“只输出合法 JSON”与 `interview_plan_jobs` 最多 2 次 job 重试是必要兜底。后续可在出题提示词补一条“字符串值内不要使用未转义的英文双引号，引用请用中文引号”，属于提示词微调，不在本次压测改动范围。

## 4. 应用层联调（配置修复后）

在后端容器 `p2-siteyeb-backend-1` 内使用应用真实代码验证：

| 检查 | 结果 |
| --- | --- |
| `llm_health("local")` | `configured=true`、`model=qwen4-35b-a3b-gsq-rco-q3_k_xxs`、`policy=local_first`、`timeout_s=600`、`max_attempts=2`、`thinking=false` |
| `call_with_retry` 本地短问答 | 成功，`0.34s` 返回“在线”，`usage_metadata` 显示 `output_tokens=2`、`reasoning=0` |
| `call_with_fallback("local_first")` | `provider=local`、`degraded=false`、`attempts=1`、`elapsed_ms=109`；故意让外部回调抛错验证**未触发外部调用** |
| `build_chat_model(streaming=True)` 流式 | `TTFT 0.53s`、总 `1.24s`、118 字符，LangChain 流式链路正常 |

## 5. 验收结论与使用建议

**结论：通过，可以按当前配置作为默认本地模型使用。** 依据：10/10 场景通过、连续 8 轮 soak 平均 2.23s、3 路并发无 5xx、29.6k 上下文 needle 全中、输出稳定在 70–85 tok/s（持续长输出约 83 tok/s）、应用层 `local_first` 确认命中本地且未调用外部。

使用边界与注意：

1. 生产库模型名已经是 `qwen4-35b-a3b-gsq-rco-q3_k_xxs`；不要再用旧预设 `aec4a760` / `df6b8b05` 覆盖，除非 Strata 确实加载回 `qwen4-35b-a3b-compact`。
2. 每次 Strata 换加载文件后，先查 `GET /v1/models` 的 `loaded` 名称，再同步设置页/生产库 `local_model`；应用不会把 404 model_not_found 当可重试错误，`local_first` 会直接落外部计费。
3. 长上下文 29.6k tokens 冷启动约 16.7s，可接受；131072 上限本身未做极端边界压测，超大上下文仍要留意内存与延迟。
4. 10 题 JSON 约有 1/13 的严格格式失败样本；依赖应用宽松解析 + 队列重试兜底，若后续要提升稳定性可加提示词约束“JSON 字符串值内禁用英文双引号”。
5. 并发 3 路时 Strata 实际按队列串行处理（墙钟约等于各请求耗时之和），与 P2 本地 `ProviderThrottle(serialize=True)` 的假设一致，不要把本地服务当多并发加速器。