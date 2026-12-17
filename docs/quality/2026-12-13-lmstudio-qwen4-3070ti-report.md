# P2 × LM Studio Qwen4 本地运行报告

> 状态：历史参考（2026-12-13 实测时点）

日期：2026-12-13
硬件：i7-14700K（20 核 / 28 线程）/ RTX 3070 Ti 8GB / 48GB DDR4
系统：Windows + Docker Desktop（10GB / 20 vCPU）
模型：LM Studio `qwen4-35b-a3b-gsq-rco` + `text-embedding-bge-m3@q8_0`

## 结论

**能跑通，但当前 48GB 内存是最大的瓶颈，6 层 GPU offload 只能算“能跑”，不算“跑得顺”。**

- P2 Media 与 Lite 都已切到 LM Studio `http://127.0.0.1:1234/v1`，`local_only` 生效。
- 聊天主模型：`qwen4-35b-a3b-gsq-rco`，IQ3_XXS，38.20GB，16,128 上下文，Parallel 4，GPU Offload 6。
- 向量模型：`text-embedding-bge-m3@q8_0`，634.55MB，1024 维，已加载。
- 最终资源：GPU 已用 4,470 MiB / 空闲 3,548 MiB；系统可用内存约 **0.9GB**，llama-server 工作集约 19GB，Docker 的 vmmemWSL 约 9.66GB。
- 结论：**适合离线演示/断网兜底，不建议长时间作为主链路**；要稳，优先把 Docker 降到 8GB、Parallel 降到 1，或换更小量化。

## 运行配置

| 项 | 当前值 |
|---|---|
| LM Studio API | `http://127.0.0.1:1234/v1` |
| 容器内 API | `http://host.docker.internal:1234/v1` |
| 聊天模型 | `qwen4-35b-a3b-gsq-rco` |
| 量化 / 体积 | IQ3_XXS / 38.20GB（实际分片 14.47GB + 20.27GB + 0.84GB mmproj） |
| 上下文 | 16,128 / slot |
| Parallel | 4 |
| GPU Offload | 6 层 |
| 向量模型 | `text-embedding-bge-m3@q8_0`，1024 维 |
| P2 上下文上限 | `LLM_CONTEXT_TOKEN_LIMIT=16000`（已透传进容器） |
| P2 策略 | `local_only`，外部 LLM `disabled` |
| P2 Media | `http://127.0.0.1:12302`，API `12402` |
| P2 Lite | `http://127.0.0.1:12315`，API `12715` |

## 资源状态

| 指标 | 数值 |
|---|---:|
| GPU 总显存 | 8,192 MiB |
| GPU 已用 | 4,470 MiB |
| GPU 空闲 | 3,548 MiB |
| 系统内存总量 | 47.7GB |
| 可用内存（测试结束） | 约 0.9GB |
| llama-server 工作集 | 18.97GB |
| vmmemWSL | 9.66GB |

> 38.2GB 模型 + 10GB Docker + Windows/常用软件，在 48GB 上几乎没有余量。模型文件是 mmap 的，工作集不等于 38GB，但系统会不断回收页缓存；一旦开始换页，生成速度会从 7–8 tok/s 掉到 1–2 tok/s。

## 常见功能实测

| 场景 | 结果 | 耗时 | 说明 |
|---|---|---:|---|
| P2 简单对话（关闭思考后） | 200 | 2.3s | 返回“可用” |
| P2 SSE 解释 SSE | 200 | 10.5s | 无工具调用，带视频引用 |
| P2 页面题解 B-1-1 | 200 | 71.9s | 回答完整，篇幅长 |
| P2 RAG：DeepSeek MLA | 200 | 90.0s | 回答正确，`references=0` |
| P2 视频推荐 Docker | 200 | 69.4s | 片名正确，`references=0` |
| P2 Lite 简单对话 | 200 | 2.5s | 返回“可用” |
| 向量接口直连 | 200 | — | `bge-m3` 返回 1024 维 |
| `/api/assistant/llm-health` | 200 | — | `local_only`，本地模型已配置 |
| 定向后端测试 | 19 passed | 9.9s | memory / video refs / llm cache |

### 关键性能数字

- 关闭思考前：简单对话 12.2s，SSE 24.4s。
- 关闭思考后：简单对话 2.3s，SSE 10.5s。
- LM Studio 日志：prompt 约 214–225 tok/s；eval 约 7.8 tok/s；个别长任务在显存/内存压力下降到 1.5–4.2 tok/s。
- 页面题解、RAG、视频推荐慢在**输出长**：7–8 tok/s 下，500–800 token 的回答要 60–100 秒。

## GPU Offload 6 的判断

**能跑，但偏低。**

- 日志显示模型至少到 `blk.40`，按 41 个 block 估算，6 层约 **15%** 在 GPU，85% 在 CPU。
- 6 层时 GPU 已用约 4.5GB；向量模型也占了一部分。剩下 3.5GB 看似还能加，但 Windows 桌面、浏览器、KV cache 都会抢。
- 如果保持 `Parallel 4`，不建议直接拉到 10 层以上；先把 Parallel 降到 1–2，释放每个 slot 的 KV，再试 8–10 层。
- 6 层适合“先稳定跑起来”；要更顺，优先降 Parallel / 降 Docker 内存 / 换更小量化，而不是盲目拉满 GPU Offload。

## 已做的项目修正

1. **关闭 Qwen4 思考链**：LM Studio 不认 `chat_template_kwargs`，实测认 `reasoning_effort=none`。已加入本地 Qwen4 分支，简单对话从 12.2s 降到 2.3s。
2. **上下文上限对齐**：compose 之前没透传 `LLM_CONTEXT_TOKEN_LIMIT`，容器一直用 32000；已补成 16000，和 LM Studio 的 16K 对齐。
3. **本地模式记忆提取**：`memory_extract` 原来固定走 external，`local_only` 下必失败；已改为本地优先。
4. **本地模式重排**：`_llm_rerank` 原来固定走 external，`local_only` 下白等 8 秒超时；已改为直接保留 RRF 顺序。
5. **向量模型**：P2 的 `EMBEDDING_MODEL` 已是 `text-embedding-bge-m3@q8_0`，embedding base 已切到 1234；直连返回 1024 维。

## 仍需注意

- **内存余量只有约 0.9GB**：这是当前最危险的一项。建议先把 Docker 从 10GB 降到 8GB，给 Windows 留 2GB；如果还紧张，把 LM Studio 的 Parallel 从 4 降到 1。
- **RAG 的 `references=0`**：P2 的 `references` 字段只承载视频卡片，不承载知识库文章引用；RAG 回答本身正确，不能只用这个字段判断检索失败。
- **视频卡片为 0**：回答能说出正确片名，但纯词法/阈值过滤后没有卡片；这是引用展示链路的问题，不是模型不会推荐。
- **页面题解 72 秒、RAG 90 秒**：主要成本是长输出，不是首 token；演示时尽量把回答限制在“先给骨架”，不要一次生成完整长文。
- **严格离线还差 telemetry**：Langfuse/OTel 仍在尝试向 `host.docker.internal:1275` 发 trace 并失败；要彻底离线需关闭 telemetry。

## 建议配置

| 目标 | 建议 |
|---|---|
| 先稳定演示 | Docker 8GB；Parallel 1；GPU Offload 6；上下文 16K |
| 想更快 | Docker 8GB；Parallel 1；GPU Offload 8–10（逐级试，观察 GPU 余量） |
| 想跑长文/多轮 | 换更小量化或更小模型；48GB 内存下 38.2GB 模型没有余量 |
| 想保留向量 | 保留 bge-m3@q8_0；它是 1024 维，和 P2 现有向量表兼容 |

## 复现

```powershell
# P2 Media
docker compose --env-file .env -f infra/docker-compose.yml up -d backend worker

# P2 Lite
docker compose -f infra/docker-compose.lite.yml --env-file infra/lite/.env up -d backend

# 健康
curl http://127.0.0.1:12402/health
curl http://127.0.0.1:12715/health
```

关键文件：

- `C:\SiteYeb\.env`
- `C:\SiteYeb\infra\lite\.env`
- `C:\SiteYeb\infra\docker-compose.yml`
- `C:\SiteYeb\backend\app\services\llm.py`
- `C:\SiteYeb\backend\app\services\memory_extract.py`
- `C:\SiteYeb\backend\app\services\hybrid_search.py`
