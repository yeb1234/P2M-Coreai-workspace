# P2 · 安全现状与加固计划

> 状态：现行（计划稿，2026-12-13 复核；未执行部分不代表已加固）
>
> 模式：`interview`（只读）。本文只登记现状与计划，**不代表已完成加固**。

## 1. 已有：应用层软沙箱

软沙箱是策略约束，不是强隔离边界。P2 现有四类约束：

| 约束 | 实现 | 证据 |
|---|---|---|
| 工具白名单 + 意图分包 | 意图选能力包，只暴露该包工具；18 个 ToolSpec 统一注册 | `agents/skills.py:39`、`agents/tool_registry.py:46` |
| 参数与预算 | 每轮总调用上限、单工具上限、写操作上限 1、结果截断 | `agents/tool_runtime.py:61-108,340` |
| 超时 / 重试 / 熔断 | 线程 future 超时；只对可重试错误重试；连续失败开熔断 | `runtime.py:228,264,280` |
| 高风险写人工确认 | LangGraph `interrupt` + 一次性写许可（10 分钟过期） | `agents/chat_agent.py:404`、`agents/write_guard.py:31` |

另有：递归上限 12（`chat_agent.py:730`）、MCP 工具按 profile 过滤（`mcp/registry.py:379`）、Transcribe 控制面独立令牌（`routers/ops.py:52`）。

**边界说明**：这些都在应用进程内。模型若被诱导，仍可调用白名单内的只读工具；软沙箱不防进程逃逸、不防资源耗尽。

## 2. 认证、授权与越权

- 认证：pbkdf2_sha256（可迭代升级，`auth.py:47,92`）→ JWT → httpOnly Cookie（`auth.py:191`）。
- 授权：`get_current_user` / `require_admin`（`auth.py:214,249`）；资产库、Ops、工具指标等管理接口要求 admin。
- 越权防护：对象读取按 `user_id` / `scope` 过滤。笔记是最典型的一处：私有笔记只有属主可读（`routers/notes.py:65`），下载路径由服务端按 `note_id + user_id` 重算，不信任库里的路径字段（`notes.py:277`）。
- **没有 RLS、没有 tenant_id**：P2 是单租户多用户；隔离完全靠应用层。不能把 P1 的 PostgreSQL RLS 说成 P2 的能力。
- **缺 API 级越权测试**：现在只有 service 级单测，没有用两个账号打端点验证 403/404。

## 3. 注入面

| 类型 | 现状 | 缺口 |
|---|---|---|
| 直接提示注入 | 系统提示与用户消息分角色；工具参数走 schema；写操作需人工确认 | 没有对抗样本集与回归 |
| 间接注入（RAG） | 检索片段作为资料拼接，未提升为指令；回答要求引用片段 | 没有“文档里埋指令”的测试样本 |
| 记忆注入 | 长期记忆写入有来源与用户归属；读出时只作背景资料 | 没有记忆投毒的写入闸门策略 |
| 工具描述注入（MCP） | MCP 工具描述来自本地注册表，不拉远端 | 没有对第三方 MCP server 的隔离方案 |

## 4. 敏感信息与日志

- 日志：JSON 结构化 + `redact()` 脱敏（`core/observability.py:85`），按大小轮转；stdout 与文件双写。
- 审计：`agent_runs` 存输入/输出/工具步骤/tokens；`agent_actions` 存写入与撤回。
- Trace：Langfuse 的 `mask` 会盖掉密码/token/JWT/`sk-`，但 `LANGFUSE_CAPTURE_CONTENT=true` 时 input/output 仍可能含笔记正文；对外部署应设 false 或按字段脱敏。
- 风险：`agent_runs.input_text/output_text` 是原文，含用户笔记内容；目前只有 admin 可查，但没有字段级脱敏与保留期策略。
- 截图与 Demo：演示库使用预置样例账号 `demo / P2Demo2026`，不接真实数据。

## 5. 多用户防串（现状）

- 数据库：所有业务表带 `user_id`；查询在路由层拼 `user_id` 条件。**没有**数据库层强制。
- Redis：键统一 `p2:` 前缀（`services/redis_keys.py`），但缓存与限流键不是按用户全隔离；队列是全局的，任务里带 `user_id`。
- 结论：能防常规越权，防不住“某处漏写 user_id 条件”。这是单租户设计的代价。

## 6. 硬沙箱计划（未实施）

按优先级：

1. **容器化执行**（若要跑模型生成的代码）：非 root、只读根文件系统、`no-new-privileges`、最小 capabilities、seccomp、临时工作目录、独立网络策略。
2. **资源限制**：cgroup 限制 CPU / 内存 / PIDs / 磁盘 / 执行时长；队列限制总并发，避免单任务拖垮宿主机。
3. **更强隔离评估**：不可信多租户场景评估 gVisor `runsc`；再强评估 Kata / Firecracker，并核算运维成本。
4. **工具链扫描**：Semgrep（代码规则）、Gitleaks（密钥）、Trivy（依赖/镜像）、OWASP ZAP（动态）、Playwright（越权界面流）。当前都未接入。

验收标准（计划）：跨租户/跨用户用例必须失败、注入样本必须被拒、PII 样本不得出现在日志与 trace、资源超限必须被 cgroup 杀掉而不是拖慢整机。

## 7. 下一步（按收益排序）

1. 补 API 级越权测试：两账号、私有笔记/会话/动作，断言 403/404。
2. 给 `agent_runs` 加保留期与字段级脱敏；提供按用户删除入口。
3. 建 20 条注入样本（直接 / RAG 埋指令 / 记忆投毒），进回归集。
4. 评估把 HITL checkpoint 换持久化存储（Postgres saver），消除重启兜底的复杂度。
5. 硬沙箱只在“要执行模型生成代码”时启动，不为当前只读工具链过度设计。
