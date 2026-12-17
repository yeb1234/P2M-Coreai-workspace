# 参与开发与交付

> 状态：现行（最后校对 2026-12-17）

这份约定服务于当前的单仓库 monorepo：`frontend/`、`backend/`、`configs/`、`infra/`、`ops/`、`docs/`。改代码前先读 [docs/README.md](docs/README.md) 与 [docs/architecture/project-structure.md](docs/architecture/project-structure.md)。

## 开发前

1. 从 `main` 创建短分支，只改当前任务需要的文件。
2. 看 `git status`：工作区可能有其他并行任务（例如 `frontend/src/interview-lite/`、桌面发布包或未提交文档），不要顺手提交或覆盖。
3. 涉及模型、检索、队列、迁移时，先读对应现行文档：
   - 模型退避：[docs/architecture/2026-12-17-model-backoff-strategy.md](docs/architecture/2026-12-17-model-backoff-strategy.md)
   - 队列与后台任务：[docs/guides/background-tasks.md](docs/guides/background-tasks.md)
   - 数据库迁移：[docs/guides/migrations.md](docs/guides/migrations.md)
   - 配置调优：[docs/guides/config-tuning-playbook.md](docs/guides/config-tuning-playbook.md)

## 编码约定

- 注释、日志说明与面向用户的文案使用中文；代码标识符用英文。
- 后端业务逻辑放 `backend/app/services/`，路由只做鉴权/校验/编排；模型调用统一走既有 LLM 退避与预算层，不新增直连 SDK 的旁路。
- 前端页面组件按业务域放在 `src/components/<domain>/`；服务端请求走 `src/lib/*Api.ts`，大页面按需 `React.lazy` 拆包。
- 新增表或列必须同步 Alembic revision 与 `database.ensure_runtime_schema()` 幂等兜底，并更新迁移文档。
- 不把运行数据、日志、临时截图、本地 `.env`、密钥、构建产物提交到 git。

## 测试与验证

| 改动 | 最低验证 |
|---|---|
| 前端页面/组件 | `cd frontend && npx vitest run`（或对应测试）+ `npm run build` |
| 后端路由/服务 | `cd backend && .\.venv311\Scripts\python.exe -m pytest tests\<相关>.py -q`；涉及版本改动加 `test_interview_generation_cache.py` |
| 配置/迁移/队列 | 对应定向测试 + 文档同步；不要用 `run_unit_tests.py` 冒充全量 pytest |
| 仅文档/目录整理 | 本地 Markdown 链接校验；不改运行代码时可不重建镜像，但需在提交说明写明 |

全量后端套件包含实时模型探活/外部依赖用例，耗时且可能受本机模型开关影响；跑不完时在文档中如实标注「定向通过、全量未完成」，不要写全量通过。真实测试环境见 [docs/guides/testing-workflow.md](docs/guides/testing-workflow.md)。

## 版本、提交与发布

1. 产品版本只改 `frontend/package.json` 的 `version`，同步 `backend/app/core/versions.py` 的 `FALLBACK_APP_VERSION`，更新 `CHANGELOG.md` 与 [docs/guides/versioning.md](docs/guides/versioning.md)。
2. 功能/修复完成并验证后，用清晰的提交信息提交；只 stage 本次任务文件，避免把并行工作区改动混入。
3. 发布步骤：前端 `npm run build`；后端 `docker compose --env-file .env -f infra/docker-compose.yml build backend`；重启 `backend / worker / interview-worker`；核对 `/health` 版本、前端标题版本与探针。
4. 发布/回滚细节见 [docs/operations/deploy.md](docs/operations/deploy.md)，容器结构见 [docs/operations/docker.md](docs/operations/docker.md)。
5. 涉及用户可见行为或架构决策时，在对应 `docs/` 分目录补文档并在 [docs/README.md](docs/README.md) 登记，不要新开根目录散文件。

## 安全与许可

- 密钥、token、真实账号密码不入库；提交前用 `git status` 与 `git diff` 自查。规范见 [SECURITY.md](SECURITY.md)。
- 项目采用 MIT 许可，见 [LICENSE](LICENSE)。