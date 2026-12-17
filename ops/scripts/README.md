# ops/scripts 脚本目录

> 状态：现行（最后校对 2026-12-17）

`ops/scripts/` 当前有 85 个脚本，历史上按任务追加在同一层。为避免移动文件破坏脚本内的相对路径，本次只做分类登记，不搬文件；新增脚本请归入下列类别并在本表补充。

## 运维与部署

`diagnose.sh`、`logq.sh`、`logq.mjs`、`preflight.sh`、`backup.sh`、`restore.sh`、`full-check.sh`、`start-p2.ps1`、`transcribe-workers.ps1`、`fetch-whisper-model.sh`、`p2_desktop_qwen_handoff.ps1`、`lmstudio_lan_proxy.py`、`strata_llm_stress.py`

## 数据修复、向量与字幕

`auto_embed.py`、`direct_embed.py`、`requeue_bad_subtitles.py`、`subtitle_quality_scan.py`、`vector_version_report.py`、`vector_version_rollback.py`、`eval-retrieval.sh`、`eval-retrieval-v2.sh`、`run_backfill_subtitles.bat`、`run_full_vectorize.bat`、`run_sprite_batch.bat`

## 面试题库构建

`add_extra_questions.py`、`build_interview_books.py`、`build_interview_knowledge.py`、`build_interview_questions.py`、`interview_extension_data.py`、`interview_knowledge_data.py`、`interview_personal_project_data.py`

> 题库构建脚本会生成或覆盖 `frontend/src/data/interview/` 与 `backend/app/data/` 下的 JSON；运行后必须核对两边哈希与题库计数，并跑相关测试。

## UI / 功能快速验收与截图（按需，一次性）

- 助手 / 聊天：`assistant-capabilities-smoke.mjs`、`hitl-chat-smoke.mjs`、`e2e-chat-check.cjs`
- 面试：`interview-*-smoke.mjs`、`interview-boot-debug.mjs`、`interview-boot-observer.mjs`、`personal-project-ui-smoke.mjs`、`mock-interview-summary-*.mjs`
- 笔记 / 书签 / 学习 / 移动端：`notes-*-smoke.mjs`、`bookmarks-*-smoke.mjs`、`learning-path-auto-expand-smoke.mjs`、`mobile-nav-check*.mjs`、`desktop-nav-check.mjs`、`e2e-learning-check.cjs`、`e2e-admin-check.cjs`、`e2e-auth-check.cjs`
- 可访问性 / 主题 / 视觉：`check-*.cjs`、`perf-check.cjs`、`final-check.cjs`、`shot-*.cjs`

这些脚本依赖本机前端依赖、Playwright/Chromium 与已启动服务，输出截图或日志多落在 `.ui-audit/` 等 gitignored 目录；不要把它们当作正式 CI 套件。正式自动化测试入口是 `frontend/src/__tests__`、`frontend/tests/contracts`、`frontend/tests/e2e` 与 `backend/tests`。

## 清理规则

1. 60 天未引用、且不产出数据的一时脚本，可在单独清理提交中移入 `ops/scripts/archive/`。
2. 被文档、compose、package.json 或 CI 引用的脚本移动前必须先全局搜索并同步改路径。
3. 新的运维核心脚本直接放 `ops/scripts/` 并在 [ops/README.md](../README.md) 登记。