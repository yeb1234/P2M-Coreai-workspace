from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agents import chat_agent
from app.agents.write_guard import (
    clear_write_grants,
    consume_write_grant,
    grant_write,
)


def test_write_grant_is_one_shot_and_bound_to_run():
    clear_write_grants()
    grant_write("create_todo", "run-a")

    assert consume_write_grant("create_todo", "run-a") is True
    assert consume_write_grant("create_todo", "run-a") is False
    assert consume_write_grant("create_todo", "run-b") is False


def test_write_grant_requires_run_id():
    clear_write_grants()
    grant_write("create_todo", None)
    assert consume_write_grant("create_todo", None) is False


def test_create_todo_refuses_confirm_flag_without_runtime_grant():
    from app.agents.tools import create_todo, set_tool_user

    clear_write_grants()
    set_tool_user(1)
    try:
        result = create_todo.invoke(
            {
                "title": "未确认测试",
                "content": "",
                "due_date": "2026-11-21",
                "priority": "medium",
                "pomodoro_rounds": 2,
                "confirm": True,
            }
        )
    finally:
        set_tool_user(None)

    assert "确认" in result
    assert "已创建" not in result


def test_sync_toolset_excludes_write_tools():
    from app.agents.tool_runtime import build_governed_toolset

    toolset = build_governed_toolset("task-planning", user_id=1, allow_writes=False)
    assert "create_todo" not in toolset.tool_names
    assert "save_note" not in toolset.tool_names
    assert "create_calendar_event" not in toolset.tool_names


def test_write_confirmation_approval_rejects_negated_custom_text():
    assert chat_agent._is_write_approved("A", "确认执行", "") is True
    assert chat_agent._is_write_approved("", "", "确认执行") is True
    assert chat_agent._is_write_approved("", "", "好的，保存吧") is True
    assert chat_agent._is_write_approved("", "", "可以") is True
    assert chat_agent._is_write_approved("B", "取消，不写入", "") is False
    assert chat_agent._is_write_approved("", "", "不确认") is False
    assert chat_agent._is_write_approved("", "", "取消确认，先别写") is False
    # 带补充/调整要求的「确认」不是对当前草稿的批准
    assert chat_agent._is_write_approved("", "", "确认，但标题改一下") is False
    assert chat_agent._is_write_approved("", "", "确认，先把答案点评完再写") is False
    assert chat_agent._is_write_approved("custom", "", "你先生成答案然后一起写进去") is False


def _write_call_state(human: str, *, name: str = "save_note", call_id: str = "call-w1", extra=None):
    ai = AIMessage(
        content="",
        tool_calls=[
            {
                "name": name,
                "args": {"title": "面试题库练习笔记", "content": "初稿"},
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )
    messages = list(extra or []) + [HumanMessage(content=f"## 用户问题\n{human}"), ai]
    return {"messages": messages}, ai


def test_write_hook_custom_feedback_continues_agent_loop(monkeypatch):
    state, _ = _write_call_state("把今天的内容记录到我的笔记里")
    monkeypatch.setattr(
        chat_agent,
        "interrupt",
        lambda payload: {"selected": "custom", "text": "你先生成答案然后一起写进去"},
    )
    result = chat_agent._write_confirmation_hook(state)
    assert list(result) == ["messages"]
    msg = result["messages"][0]
    assert isinstance(msg, ToolMessage)
    assert msg.tool_call_id == "call-w1"
    assert "你先生成答案然后一起写进去" in msg.content
    assert "没有执行" in msg.content and "没有保存" in msg.content


def test_write_hook_explicit_cancel_ends_with_cancel_message(monkeypatch):
    state, _ = _write_call_state("把这段记录到笔记里")
    monkeypatch.setattr(chat_agent, "interrupt", lambda payload: {"selected": "B"})
    result = chat_agent._write_confirmation_hook(state)
    msg = result["messages"][0]
    assert isinstance(msg, AIMessage)
    assert "已取消写入" in msg.content


def test_write_hook_defers_premature_write_on_compound_request(monkeypatch):
    human = (
        "Q1. 我有额外理解，早期模型会不会好好输出json格式\n"
        "Q2. 这些答案再加一个\n"
        "Q3. 第三题不错哎，把今天这些都记录到我的笔记里"
    )
    state, _ = _write_call_state(human)

    def _no_interrupt(_payload):
        raise AssertionError("复合请求未完成正文任务前不应该弹确认卡")

    monkeypatch.setattr(chat_agent, "interrupt", _no_interrupt)
    result = chat_agent._write_confirmation_hook(state)
    msg = result["messages"][0]
    assert isinstance(msg, ToolMessage)
    assert chat_agent._WRITE_DEFER_MARKER in msg.content
    assert "没有执行" in msg.content


def test_write_hook_defers_only_once_then_confirms(monkeypatch):
    human = "你先点评我的答案，然后再继续写入"
    first_state, _ = _write_call_state(human)
    first = chat_agent._write_confirmation_hook(first_state)
    defer_msg = first["messages"][0]
    assert isinstance(defer_msg, ToolMessage)

    second_state, _ = _write_call_state(human, extra=[defer_msg])
    monkeypatch.setattr(chat_agent, "interrupt", lambda payload: {"selected": "A"})
    clear_write_grants()
    assert chat_agent._write_confirmation_hook(second_state) == {}
