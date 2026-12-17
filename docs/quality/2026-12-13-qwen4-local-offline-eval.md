# P2 × Strata 本地 Qwen4 离线评估

> 状态：部分现行（2026-12-13 评估记录）

> 2026-12-13 后续：已切到 LM Studio `1234`，最新硬件与功能实测见
> [2026-12-13-lmstudio-qwen4-3070ti-report.md](2026-12-13-lmstudio-qwen4-3070ti-report.md)。
> 本文保留为 Strata `47832` 阶段记录。

日期：2026-12-13
环境：Windows / Docker Desktop 10GB / RTX 3070 Ti 8GB / Strata Desktop v0.2.30（engine 0.1.79）
模型：`qwen4-35b-a3b-compact`，OpenAI 兼容 API `http://127.0.0.1:47832/v1`
项目：`C:\SiteYeb`（P2 Media + P2 Lite）

## 结论

**能跑通，但只适合作为断网兜底/离线演示，不建议作为 P2 的默认生产链路。**

- P2 Media 与 Lite 都已切到本机 Strata；外部 LLM 指向不可达地址，`llm_usage_policy=local_only`。
- 单轮简单回答约 14 秒；带页面上下文的题解约 67 秒；RAG 问题约 59 秒；SSE 首字到完成约 19 秒。
- 16K 上下文在当前显存下可稳定完成上述测试；32K 会在请求中把引擎压崩。
- 本地断网后 embedding 不可用，RAG 自动降级为纯词法检索，引用数为 0；视频推荐能说出片名，但结构化引用卡片为 0。
- 工具路由本身没有“坏”：前端会带 `intent`，概念题走 `question-answer` 时不调工具；裸调 API 不传 `intent` 时会落到默认工具集，出现“解释 SSE 却先搜视频”的现象。

## 运行时配置

| 项 | 值 |
|---|---|
| Strata API | `http://127.0.0.1:47832/v1` |
| 容器内地址 | `http://host.docker.internal:47832/v1` |
| 模型 | `qwen4-35b-a3b-compact` |
| 上下文 | 16384（配置文件写入；UI 无 16K 选项） |
| 最大输出 | 16376 |
| Docker/WSL | `memory=10GB`、`processors=20`、`swap=8GB` |
| 外部 LLM | `http://127.0.0.1:9`、`disabled`、空 key |
| Embedding | `http://127.0.0.1:9`（故意不可达，触发词法降级） |
| P2 Media | `http://127.0.0.1:12302`，API `12402` |
| P2 Lite | `http://127.0.0.1:12315`，API `12715` |

> 用户给的局域网地址 `http://192.168.3.247:47832/v1` 在宿主机上可直接访问；P2 容器访问该地址会超时，因此容器内统一使用 `host.docker.internal:47832`。

## 实测结果

| 场景 | 结果 | 耗时 | 说明 |
|---|---|---:|---|
| P2 `/api/assistant/chat` 简单回答“可用” | 200 | 14.4s | 内容正确 |
| P2 `question-answer` 意图：解释 SSE | 200 | 14.2s | 无工具调用，内容正确 |
| P2 SSE `question-answer`：解释 SSE | 200 | 19.4s | `steps=[]`，无工具调用，内容正确 |
| P2 页面上下文：B-1-1 题解 | 200 | 67s | 回答正确，篇幅较长 |
| P2 视频推荐：Docker 入门 | 200 | 28.3s | 推荐《127：Docker的核心概念》，`references=0` |
| P2 RAG：DeepSeek MLA | 200 | 59.3s | 回答正确，`references=0`，日志确认走纯词法 |
| P2 待办列表 | 200 | 18.1s | 模型说明没有读取 Todo 的工具；当前确实只有 `create_todo` |
| P2 Lite 简单回答“可用” | 200 | 8.9s | 内容正确 |
| `/api/assistant/llm-health` | 200 | — | `policy=local_only`，本地模型已配置，外部 `disabled` |

### 关键日志

- 3–5K token 的 prompt 读取约 12–19 秒（约 200–245 tok/s）。
- decode 约 8–16 tok/s；长回答的耗时主要来自输出 token 数。
- 16K 时 GPU 多次只剩 0–600MB 空闲；日志提示 `VRAM free ... LOW`，但本轮未再崩溃。
- RAG 请求日志出现：
  - `embedding 第 1/2 次失败 ... 127.0.0.1:9`
  - `语义检索不可用，降级为纯词法`
- 32K 时期日志出现：
  - `the engine stopped unexpectedly (process exited; status unavailable)`
  - `exit code 4294967295`

## 测试套件

| 套件 | 结果 | 备注 |
|---|---|---|
| 前端单测 | 55 文件 / 428 用例通过 | `npm.cmd test -- --run` |
| 后端单测 | 135 passed，1 warning | 同一代码版本；容器重建后未再安装 pytest，改用历史同版本结果 |
| Playwright E2E | 41 passed / 29 failed / 35 skipped | 29 个失败全部是 `toHaveScreenshot` 视觉基线差异；功能断言未失败 |
| 主站健康 | 200 | `/health` |
| Lite 健康 | 200 | 对话接口可用 |

> E2E 第一次跑在 12322，命中了另一个项目的 FORGE MFG 页面，71 failed 属端口误用；改到 12323 后才是 P2 的有效结果。29 个截图失败建议单独更新基线，不要和本地模型接入混在一起判断。

## 主要问题

1. **速度不适合作为默认链路。** 14 秒起步，题解 67 秒；用户会明显感到“卡”。本地模型更适合离线演示、隐私场景和断网兜底。
2. **RAG 在断网后失真。** embedding 被指向不可达地址后，语义检索降级为纯词法，引用为 0。若离线也要 RAG，需要把 embedding 换成本地 `text-embedding-bge-m3`（LM Studio，1024 维）或本地 embedding 服务，并重新验证召回。
3. **视频引用卡片缺失。** 回答能正确说出片名和时长，但 `references=0`；在纯词法下相关度低于 `_MIN_VIDEO_REFERENCE_SCORE=0.2`，卡片被过滤。离线场景需要调整阈值或改用本地向量。
4. **裸 API 的意图缺省不安全。** 不传 `intent` 时默认工具集会让概念题先调 `search_videos`，30 秒且答非所问；前端正常传意图时不会。建议后端对缺省意图做保守处理，或在文档里明确要求传 `intent`。
5. **待办读取是产品缺口，不是模型问题。** 当前工具只有 `create_todo`，没有 `list_todos`；模型回答“没有读取工具”是事实。
6. **严格离线还差一层。** 应用层外部 LLM 已关，但 OpenTelemetry/Langfuse 仍在尝试向 `host.docker.internal:1275` 发 trace 并失败；若要 OS 级全关，需要同时关闭 telemetry 或加网络策略。

## 建议

- **上下文保持 16K。** 8K 对 P2 当前 4–5K prompt 加输出偏紧；32K 在 8GB VRAM 下已验证会崩。不要在 Strata UI 里选 32K，避免覆盖配置文件。
- **默认仍用外部模型。** 本地 Qwen4 作为“断网可用”兜底，并在 UI 上标注本地模式与预计延迟。
- **要离线 RAG，就先补本地 embedding。** 这是当前最值得做的一项；否则 RAG 按钮在离线模式下名不副实。
- **视频引用阈值单独处理。** 离线纯词法时不要把阈值固定为 0.2，可按 provider 或检索模式降级。
- **E2E 截图基线单独更新。** 与本地模型改造分开提交，避免把视觉差异误判成模型回归。

## 复现入口

```powershell
# 主站 / Lite
docker compose --env-file .env -f infra/docker-compose.yml up -d backend worker
docker compose -f infra/docker-compose.lite.yml --env-file infra/lite/.env up -d backend

# 健康与模型
curl http://127.0.0.1:12402/health
curl http://127.0.0.1:47832/v1/models
```

关键文件：

- `C:\SiteYeb\.env`
- `C:\SiteYeb\infra\lite\.env`
- `C:\SiteYeb\backend\app\services\llm.py`
- `C:\Users\yeb12\AppData\Local\Strata\install\strata-qwen4-35b-a3b-compact.json`
- `C:\Users\yeb12\AppData\Local\Strata\launch\qwen4-compact.json`
- `C:\Users\yeb12\AppData\Local\Strata\launch\qwen4-compact.choices.json`
