# Infra（容器编排与边缘配置）

> 状态：现行（最后校对 2026-12-17）

本目录是部署拓扑的唯一来源；应用镜像构建只读取仓库根 `Dockerfile` 与 `backend/` / `frontend/dist`，不包含本地 `.env`、数据卷和模型。

## 主链路

| 文件 | 用途 |
|---|---|
| `docker-compose.yml` | 七服务主栈：`postgres`、`redis`、`backend`、`audio-prep`、`frontend`、`worker`、`interview-worker`；后端镜像 `p2-siteyeb-backend:3.0` |
| `nginx.conf`、`nginx-security-headers.conf` | P2 Media 前端静态托管与 `/api` 反代、安全响应头 |
| `Caddyfile` | 可选 HTTPS 反向代理入口 |

## 覆盖层

| 文件 | 用途 |
|---|---|
| `docker-compose.gpu.yml` | GPU 转写覆盖层（CUDA/设备映射） |
| `docker-compose.batch.yml` | 批处理 worker 覆盖层（多 worker 转写） |
| `docker-compose.https.yml` | HTTPS/Caddy 覆盖层 |
| `docker-compose.pg.yml` | 独立 PostgreSQL 覆盖层 |
| `docker-compose.shared.yml` | Lite / Demo 共享 2GB PostgreSQL 与 Redis（`shared-postgres` / `shared-redis`） |
| `docker-compose.lite.yml` | P2 Lite 轻量 profile（默认 12305 / 12705） |
| `lite-demo/docker-compose.yml` | P2 Lite Demo 独立演示环境（默认 12306 / 12706，库 `db_p2_demo`） |

## 子目录

- `shared/`：共享 PG/Redis 的 `.env.example`、初始化脚本、`postgresql.2g.conf`。
- `lite/`：Lite 的 `.env.example`、内存检查与冒烟脚本。
- `lite-demo/`：Demo 的 `.env.example`、建库脚本、种子数据脚本与 README。

约定：

- 提交只带 `.env.example`；真实 `.env` 永远 gitignored。默认值与本地端口覆盖规则见 [docs/README.md](../docs/README.md)。
- 端口规则：`123xx` 前端、`124xx` 后端、`125xx` 数据库、`126xx` 缓存/中间件，P2 尾号 `02`。
- 部署与回滚步骤见 [docs/operations/deploy.md](../docs/operations/deploy.md)，容器与卷说明见 [docs/operations/docker.md](../docs/operations/docker.md)。