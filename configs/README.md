# Configs（纳管配置资产）

> 状态：现行（最后校对 2026-12-17）

`configs/manifest.yaml` 列出 7 个进入「设置 → 配置资产」版本库的文本资产。它们支持提交、分支、标签、diff、合并、回滚、发布与审计；版本库只保存非密钥配置，**API Key、数据库密码、Base URL、JWT 密钥一律留在 `.env` 与运行时设置**。

| 文件 | 类别 | 管什么 |
|---|---|---|
| `prompts/runtime_prompts.py` | prompt | 后端运行时提示词 |
| `prompts/clientPrompts.ts` | prompt | 前端意图路由与模板提示词 |
| `retrieval.yaml` | retrieval | 三路召回权重、RRF、候选/重排数量、分数门槛 |
| `vector.yaml` | vector | embedding 模型/维度/批量、分块与 HNSW 参数 |
| `llm.yaml` | llm | 通道顺序、超时、重试与本地/外部并发预算（非密钥部分） |
| `database.yaml` | database | 连接池、超时、迁移基线展示字段 |
| `governance.yaml` | governance | 工具白名单/预算、写动作上限、审计开关 |

注意：

- `configs/` 是**可版本化默认值与可调参数**的事实源；密钥与部署差异仍由 `.env` 注入，运行时动态设置可能覆盖默认值（见 `docs/guides/config-tuning-playbook.md`）。
- 修改 `configs/` 下的文件后在管理端发布或重启对应缓存；`retrieval.yaml` 发布后会自动失效检索配置缓存。
- 资产清单由 `manifest.yaml` 驱动；不在清单里的文件不会出现在配置资产页。