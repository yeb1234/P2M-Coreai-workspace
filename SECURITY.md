# 安全策略

> 状态：现行（最后校对 2026-12-17）

P2 当前定位为个人、家庭和小团队在可信局域网/自有云主机上使用的内部工作台，不是默认安全的公网 SaaS。安全边界、已知缺口和加固路线见 [docs/operations/security-audit.md](docs/operations/security-audit.md) 与 [docs/interview/05-hardening-plan.md](docs/interview/05-hardening-plan.md)。

## 报告敏感问题

- 不要在公开 Issue 或提交记录里贴真实密钥、token、Cookie、数据库连接串、公网 IP 账号口令。
- 通过 GitHub 仓库的私密渠道（Security Advisory / 直接联系仓库维护者）报告漏洞，并附复现步骤、影响范围与最小复现请求。
- 发现密钥已泄露时先吊销/轮换对应密钥，再排查日志与历史提交；不要只从当前文件删除。

## 密钥与配置边界

| 项目 | 规则 |
|---|---|
| `.env` | 永远 gitignored；仓库只提交 `.env.example` 与 `infra/*/.env.example` |
| API Key / JWT / 数据库密码 | 只从环境变量或运行时设置读取，不进 `configs/`、文档、题目 JSON、测试夹具 |
| 生产部署 | 必须改强 `JWT_SECRET`（≥32 字符）；公网入口关闭注册（`ALLOW_REGISTRATION=false`）、开启 HTTPS 与 `COOKIE_SECURE=true` |
| 管理端 | `/api/admin`、`/api/ops` 依赖管理员/ops token；不要把 ops 端口直接暴露公网 |
| 日志与事件 | 统一事件日志与 trace 做脱敏截断；排查时用 `ops/scripts/logq.sh`，不要把完整日志外发 |
| 本地模型/外部模型 | 本地模型仅局域网/回环可达；外部模型 key 只存本地设置或 `.env` |

## 部署前安全清单

1. 复制 `.env.example` 为 `.env`，替换所有默认密码和密钥，确认 `.env` 未进入 `git status`。
2. 核对 `CORS_ORIGINS` 只包含实际域名；不要使用 `*`。
3. 按 [docs/operations/deploy.md](docs/operations/deploy.md) 做探针、备份与回滚检查；按需启用 HTTPS 覆盖层。
4. 若开放公网，按 `docs/operations/security-audit.md` 复核限流、Cookie、CSRF、SSRF 与上传大小限制。
5. 升级依赖前先跑 `frontend` 测试与 `backend` 定向测试，并记录在 `CHANGELOG.md` 或 `docs/quality/BUGFIXES.md`。