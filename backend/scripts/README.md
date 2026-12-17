# backend/scripts

> 状态：现行（最后校对 2026-12-17）

后端运维、数据回填与验收脚本目录。脚本默认从 `backend/` 目录或容器内工作目录执行，依赖 `backend/.venv311` 或运行镜像；一次性执行前先确认目标库（生产库 / 隔离测试库）与幂等性。

## 数据回填与构建

| 脚本 | 用途 |
|---|---|
| `backfill_chunk_embeddings.py` | 为缺失向量的 `content_chunks` 回填 embedding |
| `backfill_subtitle_metadata.py` | 回填字幕元数据 |
| `build_content_chunks.py` | 重建视频语义块 |
| `build_demo_library.py` / `seed_demo_watch.py` | Demo 视频库与观看记录种子 |
| `dedupe_videos.py` | 重复视频清理 |
| `enqueue_missing_summaries.py` | 为缺总结视频补入队 |
| `generate_sprites_batch.py` | 批量生成雪碧图 |
| `generate_full_banks.py` / `import_full_banks.py` | 四类完整版学习题库生成与导入（93 / 80 / 86 / 36，共 295 题，含同步生成 `bankCounts.ts`） |
| `maintenance.py` | 维护性任务入口 |
| `migrate_sqlite_to_pg.py` | 旧 SQLite 数据迁移到 PostgreSQL |
| `pack_media_subset.py` | 打包演示媒体子集 |
| `summarize_demo_batch.py` / `transcribe_demo_batch.py` | Demo 批量总结/转写 |
| `vector_runner.py` | 向量化执行入口 |

## 验收与诊断

| 脚本 | 用途 |
|---|---|
| `verify_fixes.py` | 回归「修之前错、修之后对」的本机 API 校验 |
| `test_multi_user.py` | 多用户隔离手动脚本（默认打 `http://localhost`） |
| `eval_tool_routing.py` | 工具路由评估 |
| `verify_langfuse_trace.py` | Langfuse 追踪写入验证 |
| `run_unit_tests.py` | 兜底跑无 fixture 的 unittest 用例（**不是**全量 pytest 替代） |
| `mcp_stdio.py` | MCP stdio 传输入口 |

正式测试入口、隔离测试库与运行说明见 [docs/guides/testing-workflow.md](../../docs/guides/testing-workflow.md)。