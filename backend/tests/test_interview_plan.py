"""模拟面试计划生成：纯函数单测（不联网、不调 LLM）。"""

from __future__ import annotations

import json
from types import SimpleNamespace

from app.services import interview_plan as plan
from app.services import web_search_mcp as web


def test_estimate_question_count_follows_duration_and_style():
    assert plan.estimate_question_count(60, ["scenario", "project", "advanced"]) == 9
    assert plan.estimate_question_count(60, ["basic"]) == 15
    assert plan.estimate_question_count(60, ["handwrite"]) == 6
    assert plan.estimate_question_count(30, ["handwrite"]) == 3
    assert plan.estimate_question_count(90, ["scenario"]) == 13
    # 空风格回落默认，不报错
    assert plan.estimate_question_count(60, []) == 9


def test_normalize_styles_keeps_known_keys_and_falls_back():
    assert plan.normalize_styles(["scenario", "unknown", "project"]) == ["scenario", "project"]
    assert plan.normalize_styles([]) == plan.DEFAULT_STYLES


def test_parse_json_object_handles_fence_and_surrounding_text():
    payload = plan.parse_json_object("```json\n{\"ok\": true}\n```")
    assert payload == {"ok": True}
    wrapped = plan.parse_json_object("这是结果：\n{\"jd\": \"abc\"}\n结束")
    assert wrapped["jd"] == "abc"


def test_normalize_plan_is_defensive_and_keeps_question_count():
    raw = {
        "title": "Agent 面试计划",
        "questions": [
            {
                "question": "讲讲你 P2 项目里的 MCP 工具治理",
                "type": "项目追问",
                "difficulty": "偏难",
                "minutes": "7",
                "why": "简历里写了 MCP",
                "assess": "工具白名单；权限；审计",
                "followUps": ["如果工具描述被篡改怎么办？"],
                "referenceAnswer": "先按租户注册工具白名单，调用前做 scope 校验；执行后记录审计日志，失败时结构化回灌让模型补槽位。",
                "answerOutline": ["注册表", "超时", "审计"],
            },
            {
                "question": "设计一个 RAG 权限过滤方案",
                "type": "system",
                "difficulty": "基础",
                "assess": ["检索前置过滤", "权限变更同步"],
            },
            {"question": "这道应该被截断", "type": "concept"},
        ],
        "timeline": [
            {"phase": "开场", "minutes": 5, "goal": "破冰", "questionCount": 0},
            {"phase": "核心追问", "minutes": 40, "goal": "项目与场景", "questionCount": 2},
        ],
        "competencyWeights": [
            {"name": "工程能力", "weight": 2, "reason": "核心"},
            {"name": "表达", "weight": 1, "reason": "沟通"},
        ],
        "resumeRisks": "项目指标不够量化\n缺少并发压测数据",
        "closingQuestions": ["团队技术栈是什么？"],
    }
    web_result = {
        "ok": True,
        "provider": "阿里云百炼 WebSearch MCP",
        "queries": ["q1"],
        "sources": [
            {
                "title": "Agent JD",
                "url": "https://example.com/job",
                "hostname": "example.com",
                "snippet": "岗位职责",
            },
            {"title": "bad", "url": "javascript:alert(1)"},
        ],
    }
    normalized = plan.normalize_plan(
        raw,
        company="示例公司",
        role="AI Agent 开发工程师",
        salary="10-20K",
        duration_minutes=45,
        styles=["scenario", "handwrite"],
        target_question_count=2,
        web_result=web_result,
    )
    assert len(normalized["questions"]) == 2
    first = normalized["questions"][0]
    assert first["type"] == "project" and first["typeLabel"] == "项目追问"
    assert first["difficulty"] == "高级"
    assert first["minutes"] == 7
    assert first["assess"] == ["工具白名单", "权限", "审计"]
    assert "scope 校验" in first["referenceAnswer"]
    assert normalized["questions"][1]["referenceAnswer"] == ""
    assert normalized["questions"][1]["difficulty"] == "基础"
    # 权重归一化为 100
    assert sum(item["weight"] for item in normalized["competencyWeights"]) == 100
    # 时间线补齐到用户选择的 45 分钟
    assert sum(item["minutes"] for item in normalized["timeline"]) == 45
    assert normalized["resumeRisks"] == ["项目指标不够量化", "缺少并发压测数据"]
    assert normalized["webSearch"]["used"] is True
    assert normalized["webSearch"]["sourceCount"] == 1
    assert normalized["sources"][0]["url"] == "https://example.com/job"
    assert "计划" in normalized["title"] or normalized["title"] == "Agent 面试计划"


def test_normalize_plan_empty_questions_raises():
    try:
        plan.normalize_plan(
            {"questions": []},
            company="",
            role="Agent",
            salary="",
            duration_minutes=60,
            styles=[],
            target_question_count=5,
            web_result={"ok": False, "sources": []},
        )
        assert False, "应当抛 InterviewPlanError"
    except plan.InterviewPlanError:
        pass


def test_web_search_parse_payload_filters_bad_and_dedupes():
    text = json.dumps(
        {
            "pages": [
                {"title": "A", "url": "https://example.com/a", "hostname": "example.com", "snippet": "a\nb"},
                {"title": "B", "url": "javascript:alert(1)", "snippet": "x"},
                {"title": "A2", "url": "https://example.com/a", "snippet": "dup"},
                {"title": "", "url": "https://example.com/c", "snippet": "c"},
            ]
        }
    )
    rows = web.parse_search_payload(text, limit=5)
    assert [row["title"] for row in rows] == ["A", "example.com"]
    assert rows[0]["snippet"] == "a b"


def test_personal_bank_references_follow_styles_and_respect_handwrite_gate():
    jd = "AI Agent 开发工程师，Python FastAPI RAG LangGraph MCP PostgreSQL Redis Docker，场景设计与项目深挖"
    resume = "P2 FastAPI PostgreSQL Redis MCP LangGraph；P4 MCP 工具注册与订单 DAG；P10 MCP 11 个工具"
    refs = plan.select_plan_bank_references(
        jd=jd,
        resume=resume,
        role="AI Agent 开发工程师",
        styles=["scenario", "project", "advanced"],
        limit=6,
    )
    assert 1 <= len(refs) <= 6
    assert all(ref["track"] != "handwrite" for ref in refs)
    assert all(ref["id"] and ref["title"] and ref["question"] for ref in refs)
    # 传入手写风格时，候选池允许出现手撕题，但依然受 limit 控制
    refs_with_code = plan.select_plan_bank_references(
        jd=jd,
        resume=resume,
        role="AI Agent 开发工程师",
        styles=["handwrite"],
        limit=6,
    )
    assert 1 <= len(refs_with_code) <= 6


def test_normalize_plan_validates_bank_question_ids_and_exposes_references():
    bank_refs = [
        {
            "id": "P2-01",
            "title": "P2 MCP 工具治理",
            "question": "P2 里 MCP 工具怎么做权限治理？",
            "track": "project",
            "trackLabel": "我的项目追问",
            "type": "project",
            "typeLabel": "项目深挖",
            "difficulty": "高级",
            "projectId": "P2",
            "tags": ["MCP"],
            "answerExcerpt": "白名单、权限、审计",
            "rubric": ["权限边界"],
        }
    ]
    raw = {
        "questions": [
            {"question": "第一题", "bankQuestionId": "P2-01"},
            {"question": "第二题", "bankQuestionId": "FAKE-99"},
        ]
    }
    normalized = plan.normalize_plan(
        raw,
        company="",
        role="Agent",
        salary="",
        duration_minutes=60,
        styles=["project"],
        target_question_count=2,
        web_result={"ok": False, "sources": []},
        bank_refs=bank_refs,
    )
    assert normalized["questions"][0]["bankQuestionId"] == "P2-01"
    assert normalized["questions"][1]["bankQuestionId"] == ""
    assert normalized["bankCitedCount"] == 1
    assert normalized["bankTotal"] == 1
    assert normalized["bankReferences"][0]["id"] == "P2-01"
    # 答案摘要不应进入前端计划结果
    assert "answerExcerpt" not in normalized["bankReferences"][0]


def test_compact_plan_prompt_trims_local_context_and_output():
    jd = "岗位职责与任职要求。" * 400
    resume = "项目经历与技能栈。" * 400
    sources = [{"title": f"来源{i}", "url": f"https://example.com/{i}", "snippet": "摘要" * 80} for i in range(4)]
    refs = [
        {
            "id": f"P2-{i}",
            "title": "MCP 工具治理",
            "question": "题干" * 120,
            "trackLabel": "我的项目追问",
            "typeLabel": "项目深挖",
            "tags": ["MCP", "权限", "审计"],
            "answerExcerpt": "答案" * 120,
        }
        for i in range(4)
    ]
    compact = plan._plan_prompt(
        company="示例公司",
        role="AI Agent 开发工程师",
        salary="10-20K",
        jd=jd,
        resume=resume,
        duration_minutes=60,
        target_question_count=9,
        styles=["scenario", "project"],
        sources_block=web.format_sources_block(sources, max_chars=900),
        bank_refs=refs,
        compact=True,
    )
    full = plan._plan_prompt(
        company="示例公司",
        role="AI Agent 开发工程师",
        salary="10-20K",
        jd=jd,
        resume=resume,
        duration_minutes=60,
        target_question_count=9,
        styles=["scenario", "project"],
        sources_block=web.format_sources_block(sources),
        bank_refs=refs,
        compact=False,
    )
    assert "紧凑输出要求" in compact
    assert "禁止出现 handwrite" in compact
    assert "referenceAnswer 80–140 字" in compact
    assert len(compact) < len(full) * 0.75
    assert compact.count("题干") >= 1 and "答案摘要：" not in compact


def test_web_search_tool_is_registered_in_mcp_by_default():
    # 全量 profile 下 MCP 应暴露联网搜索工具，证明「准备好的联网搜索 MCP」接进了注册表
    from app.mcp.registry import MCP_TOOLS

    names = {tool.name for tool in MCP_TOOLS}
    assert "web_search" in names


def test_jd_prompt_uses_user_salary_and_does_not_hardcode_example_band():
    prompt = plan._jd_prompt(
        company="某 AI 应用公司（深圳）",
        role="AI Agent 开发工程师",
        salary="20-30K",
        extra="",
        sources_block="（无）",
    )
    assert "20-30K" in prompt
    assert "10–20K" not in prompt
    assert "10-20K" not in prompt
    assert "中高级" in prompt


def test_jd_prompt_empty_salary_uses_generic_guidance():
    prompt = plan._jd_prompt("某公司", "Agent 开发", "", "", "（无）")
    assert "面议" in prompt
    assert "10–20K" not in prompt
    assert "未填写明确薪资" in prompt


def test_local_plan_timeouts_and_tokens_cover_120_minutes():
    # 120 分钟（约 20 题）本地计划的输出预算要明显高于旧的 4600，避免 JSON 被截断
    assert plan._plan_max_tokens("local", 20) >= 9000
    assert plan._plan_max_tokens("local", 9) >= 4600
    assert plan._plan_max_tokens("local", 60) == 12000
    assert plan._plan_max_tokens("external", 20) == 6400
    # 测试阶段本地等待被大幅放宽（旧值 230s / 90s）
    assert plan.LOCAL_PLAN_TIMEOUT_S >= 900
    assert plan.LOCAL_PLAN_BUDGET_S > plan.LOCAL_PLAN_TIMEOUT_S
    assert plan.LOCAL_JD_TIMEOUT_S >= 600
    assert plan.LOCAL_JD_BUDGET_S > plan.LOCAL_JD_TIMEOUT_S


def test_generate_plan_reports_progress_stages_for_background_job(monkeypatch):
    # 后台任务靠 progress 回调把阶段写进 interview_plan_jobs.stage，前端轮询显示步骤
    stages: list[str] = []
    deltas: list[str] = []
    build_kwargs: dict = {}
    monkeypatch.setattr(
        plan,
        "search_for_job",
        lambda *a, **k: {"ok": False, "sources": [], "provider": "", "queries": [], "error": ""},
    )
    monkeypatch.setattr(plan, "select_plan_bank_references", lambda **k: [])
    monkeypatch.setattr(plan, "fallback_order", lambda: ["local"])
    monkeypatch.setattr(plan, "call_with_retry", lambda fn, **k: fn())
    monkeypatch.setattr(
        plan,
        "resolve_config",
        lambda provider, temperature=0: SimpleNamespace(
            base_url="http://127.0.0.1:47832/v1", api_key="local", model="qwen4-test"
        ),
    )
    monkeypatch.setattr(plan, "provider_prompt_suffix", lambda provider: "")

    def fake_stream(prompt):
        # 本地通道必须走 stream（首 token 建连），不能再退回 invoke 长时间干等
        yield SimpleNamespace(content='{"title":')
        yield SimpleNamespace(content=' "后台任务测试计划", "questions": [{"question": "第一题"}]}')

    def fake_build(*a, **k):
        build_kwargs.update(k)
        return SimpleNamespace(stream=fake_stream)

    monkeypatch.setattr(plan, "build_chat_model", fake_build)

    result = plan.generate_plan(
        company="示例公司",
        role="AI Agent 开发工程师",
        salary="20-30K",
        jd="负责企业级 AI Agent 落地，要求熟悉 Python、FastAPI、RAG 与任务队列。",
        resume="5 年海外项目经验，做过 FastAPI + Redis 后台任务队列和本地 LLM 推理链路。",
        duration_minutes=60,
        styles=["project"],
        progress=stages.append,
        on_delta=deltas.append,
    )

    assert stages == ["web_search", "bank", "generating"]
    assert build_kwargs.get("streaming") is True
    assert "".join(deltas) == '{"title": "后台任务测试计划", "questions": [{"question": "第一题"}]}'
    assert result["questions"][0]["question"] == "第一题"
    assert result["provider"] == "local"