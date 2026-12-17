# 助手「先任务、后写入」复合请求链路优化（2026-12-16）

> 状态：现行（最后校对 2026-12-17）

## 背景

用户在一条消息里同时提出「点评/回答/分析多道题」与「把今天的这些记录到我的笔记里」，或在保存确认卡上选择「其它」补充「你先生成答案然后一起写进去」时，旧链路存在三个断点：

1. 前端 `detectIntent` 只要命中保存笔记就整轮判成 `note-save`，面试/知识工具包被换掉，前面的点评任务失去题库、项目状态等工具支持。
2. 模型提前调用 `save_note` 时，确认卡基于未完成正文的草稿弹出，用户看不到点评/答案或确认卡抢占回答。
3. 用户选择「其它」提交补充要求后，`post_model_hook` 把它当成取消，只回一句「已取消写入」，图直接结束，需要用户再发一遍「你先点评我的答案，然后再继续写入」。

## 现在的链路

```text
用户复合消息
  ├─ 前端意图识别：纯保存笔记 → note-save；混合写作 + 点评/回答/多题反馈 → 保留领域意图
  ├─ 系统提示词：明确「先完成非写入任务，再把最终完整内容写进 content 调用一次写工具」
  └─ LangGraph post_model_hook
       1. 复合请求且当前 AIMessage 没正文就调 save_note → 返回 ToolMessage（【写入延后】）退回 agent 节点补正文
       2. 模型输出点评/答案并在正文之后再次调用 save_note → interrupt 弹确认卡
       3. 选 A（确认执行）→ grant_write 一次性放行 → 工具落库
          选 B（取消，不写入）→ 结束并说明未写入
          选「其它」自由补充 → 把补充要求作为被拒的 ToolMessage 喂回 agent：
            先完成补充要求的任务/调整内容，再重新发起写工具确认（同一 run 内继续，不需要用户重发）
```

## 关键实现

- `backend/app/agents/chat_agent.py`
  - `_is_write_approved`：带「先/先别/改/标题/正文/点评/然后」等调整语义的「确认」不再误判为批准。
  - `_should_defer_write` / `_defer_write_tool_message`：识别多题（Q1/Q2/Q3、第1题…）或「先…然后/再写入」等复合请求，首次提前写调用退回模型补正文，只拦截一次防止死循环。
  - `_write_confirmation_hook`：自由补充意见返回 `ToolMessage` 让 LangGraph 回到 `agent` 节点继续生成；显式取消仍以 AIMessage 结束。
  - 流式更新处理 `post_model_hook` 里的 ToolMessage，将未执行写步骤标记 `ok=False`，并发出 `tool_rejected` 事件撤回前端工具计数。
  - `_recover_stale_write`：确认会话过期但用户补充的是调整要求时，不再吞掉，提示重新发送原要求和补充。
  - `build_system_prompt`：个人动作工具契约与 `note-save` 意图分支补充复合请求规则。
- `configs/prompts/clientPrompts.ts`
  - `NOTE_SAVE_RE` 补充「记录到/写到…笔记」。
  - `isMixedWriteRequest` 识别混合写入请求，`detectIntent` 不再让 `note-save` 吞掉面试/技术概念等其它领域意图；面试页新增点评/评分/我的答案等追问信号。
  - 更新两套 `note-save` 提示词模板，说明先完成任务再写入。
- `frontend/src/components/layout/AIChatPanel.tsx`、`frontend/src/lib/videoApi.ts`
  - 新增 `tool_rejected` 事件处理：被延后/退回的写调用不计入「调用了 N 次工具」。

## 验证

- 后端定向回归：`test_write_guard.py`、`test_hitl_recovery.py`、`test_interview_assistant_context.py`、`test_tool_governance.py` 共 36 项通过。
- 前端：`chatIntent.test.ts` 31 项通过，`tsc --noEmit` 通过；前端生产构建通过。
- LangGraph 实际图（脚本化模型 + 真实 `interrupt` 检查点）验证：提前 `save_note` 被延后 → 模型输出点评后中断 → 恢复 `custom` 补充后继续输出并再次中断 → 恢复 `A` 仅执行最终一次写入。
- 已重建并启动 `p2-siteyeb-backend-1`、`worker`、`interview-worker`、`frontend`，`/health` 返回 200。
