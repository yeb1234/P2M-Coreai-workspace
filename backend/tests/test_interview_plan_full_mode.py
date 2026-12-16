"""超全学习版（plan_mode=full）后端测试：提示词、归一化、分段续写与去重。"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.services import interview_plan


def _fake_question(idx: int, stem: str | None = None) -> dict:
    default_stems = {
        1: "RAG 检索链路里召回数量、重排成本和延迟怎么平衡？",
        2: "MCP 工具里写操作如何做权限、二次确认和幂等键设计？",
        3: "FastAPI 流式输出遇到客户端断线后，服务端怎么恢复与记账？",
        4: "异步任务队列里任务重复消费、超时重试和死信怎么处理？",
        5: "离线 Docker Compose 交付包如何校验镜像 digest、配置和回滚脚本？",
    }
    return {
        "question": stem or f"第 {idx} 题：{default_stems.get(idx, '请说明这个场景的边界与失败路径。')}",
        "type": "system",
        "difficulty": "中档",
        "minutes": 6,
        "why": "验证超全版分段生成与覆盖完整性。",
        "bankQuestionId": "",
        "assess": ["机制理解", "边界意识"],
        "followUps": ["如果依赖超时怎么办？", "怎么验证？"],
        "referenceAnswer": "参考回答：先讲结论，再讲机制与失败路径，最后结合项目说明边界。",
        "answerOutline": ["结论", "机制", "边界"],
    }


def test_full_mode_prompt_has_no_fixed_question_count():
    prompt = interview_plan._plan_prompt(
        company="深圳",
        role="AI Agent FDE",
        salary="23-35K",
        jd="负责 Agent 方案设计与现场交付，覆盖需求拆解、Docker 部署、客户培训与采用率跟踪。",
        resume="候选人 10 年经验，做过 P12 企业 Harness、P12M 制造业原型与 P5 文档解析项目。",
        duration_minutes=120,
        target_question_count=0,
        styles=["project", "scenario"],
        sources_block="（无）",
        bank_refs=[],
        plan_mode="full",
        full_category="full-manufacturing-fde",
    )
    assert "超全学习版" in prompt
    assert "题目数量由你决定" in prompt
    assert "必须正好" not in prompt
    assert "coveragePlan" in prompt
    assert "nextTopics" in prompt
    assert "done" in prompt
    assert "60–80" in prompt
    assert "只问一个主问题" in prompt
    assert "多个小问拆成 followUps" in prompt


def test_normalize_plan_full_mode_keeps_all_questions():
    raw = {
        "title": "超全学习版测试",
        "candidateSummary": "候选人画像",
        "jobSummary": "岗位画像",
        "strategy": "完整覆盖",
        "competencyWeights": [{"name": "能力", "weight": 100, "reason": "核心"}],
        "timeline": [
            {"phase": "模块一", "minutes": 100, "goal": "覆盖基础", "questionCount": 12},
            {"phase": "模块二", "minutes": 150, "goal": "覆盖场景", "questionCount": 12},
        ],
        "questions": [_fake_question(i) for i in range(1, 26)],
        "resumeRisks": [],
        "tips": ["建议一"],
        "closingQuestions": ["反问一"],
    }
    plan = interview_plan.normalize_plan(
        raw,
        company="深圳",
        role="AI Agent FDE",
        salary="23-35K",
        duration_minutes=120,
        styles=["project"],
        target_question_count=0,
        web_result={"used": False, "sources": []},
        bank_refs=[],
        plan_mode="full",
        full_category="full-agent-fde",
    )
    assert len(plan["questions"]) == 25
    assert plan["planMode"] == "full"
    assert plan["fullCategory"] == "agent-fde"
    assert plan["fullCategoryLabel"] == "常规 Agent FDE"
    assert plan["targetQuestionCount"] == 25
    # 超全学习版不把学习路径时长强行凑成 120 分钟
    assert sum(row["minutes"] for row in plan["timeline"]) == 250


def test_invoke_full_plan_continues_until_done_and_dedupes(monkeypatch):
    calls: list[str] = []
    responses = [
        {
            "title": "超全版",
            "candidateSummary": "画像",
            "jobSummary": "岗位",
            "strategy": "策略",
            "competencyWeights": [],
            "timeline": [],
            "resumeRisks": [],
            "tips": [],
            "closingQuestions": [],
            "coveragePlan": ["模块一", "模块二"],
            "nextTopics": ["模块二"],
            "done": False,
            "questions": [_fake_question(1), _fake_question(2)],
        },
        {
            "nextTopics": ["模块三"],
            "done": False,
            "questions": [
                _fake_question(3),
                # 和第一批第 1 题高度重复，应该被去重
                _fake_question(2),
                _fake_question(4, "另一道完全不同的题：离线 Docker Compose 交付包如何校验镜像 digest 与回滚？"),
            ],
        },
        {"nextTopics": [], "done": True, "questions": [_fake_question(5)]},
    ]

    def fake_external_invoke_json(model, prompt, label=""):
        calls.append(prompt)
        return responses[len(calls) - 1]

    monkeypatch.setattr(
        interview_plan,
        "resolve_config",
        lambda provider, temperature, model_override=None: SimpleNamespace(
            base_url="http://fake", api_key="fake", model="fake-model"
        ),
    )
    monkeypatch.setattr(interview_plan, "build_chat_model", lambda *args, **kwargs: object())
    monkeypatch.setattr(interview_plan, "_external_invoke_json", fake_external_invoke_json)

    merged, model_name = interview_plan._invoke_full_plan(
        "external",
        "第一批 prompt",
        final_prompt_suffix="",
        model_override="fake-model",
        compact=False,
    )
    assert model_name == "fake-model"
    assert len(calls) == 3
    assert "已生成题目" in calls[1]
    assert "模块二" in calls[1]
    assert merged["fullBatchCount"] == 3
    assert merged["title"] == "超全版"
    assert len(merged["questions"]) == 5  # 6 道里 1 道近似重复被过滤
    stems = [q["question"] for q in merged["questions"]]
    assert len(stems) == len(set(stems))


def test_invoke_full_plan_local_uses_streaming_and_continues(monkeypatch):
    calls: list[str] = []
    payloads = iter(
        [
            json.dumps(
                {
                    "title": "本地超全版",
                    "coveragePlan": ["基础"],
                    "nextTopics": ["进阶"],
                    "done": False,
                    "questions": [_fake_question(1)],
                },
                ensure_ascii=False,
            ),
            json.dumps(
                {
                    "nextTopics": [],
                    "done": True,
                    "questions": [_fake_question(2, "第二道本地续写题：如何保证本地模型长任务不超时？")],
                },
                ensure_ascii=False,
            ),
        ]
    )
    monkeypatch.setattr(
        interview_plan,
        "resolve_config",
        lambda provider, temperature, model_override=None: SimpleNamespace(
            base_url="http://local", api_key="local", model="qwen4-35b-a3b-compact"
        ),
    )
    monkeypatch.setattr(interview_plan, "build_chat_model", lambda *args, **kwargs: kwargs)
    monkeypatch.setattr(
        interview_plan,
        "_local_stream_text",
        lambda model, prompt, on_delta=None: (calls.append(prompt), next(payloads))[1],
    )
    merged, model_name = interview_plan._invoke_full_plan(
        "local",
        "本地第一批 prompt",
        final_prompt_suffix="",
        model_override="qwen4-35b-a3b-compact",
        compact=True,
    )
    assert model_name == "qwen4-35b-a3b-compact"
    assert len(calls) == 2
    assert merged["fullBatchCount"] == 2
    assert len(merged["questions"]) == 2


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("full", "full"),
        ("complete", "full"),
        ("超全", "full"),
        ("standard", "standard"),
        ("", "standard"),
    ],
)
def test_normalize_plan_mode_aliases(raw, expected):
    assert interview_plan.normalize_plan_mode(raw) == expected


def test_normalize_full_category_aliases():
    assert interview_plan.normalize_full_category("full-agent-dev") == "agent-dev"
    assert interview_plan.normalize_full_category("full-agent-fde") == "agent-fde"
    assert interview_plan.normalize_full_category("full-manufacturing-fde") == "manufacturing-fde"
    assert interview_plan.normalize_full_category("unknown") == "custom"


def test_normalize_full_mode_cleans_batch_title_and_keeps_batch_count():
    raw = {
        "title": "制造业 AI Agent FDE 超全学习版面试题库（第 1 批）",
        "questions": [_fake_question(1)],
        "timeline": [{"phase": "模块一", "minutes": 100, "goal": "覆盖基础", "questionCount": 1}],
        "fullBatchCount": 12,
    }
    plan = interview_plan.normalize_plan(
        raw,
        company="深圳",
        role="AI Agent FDE",
        salary="25-35K",
        duration_minutes=60,
        styles=["scenario"],
        target_question_count=0,
        web_result={"used": False, "sources": []},
        bank_refs=[],
        plan_mode="full",
        full_category="custom",
    )
    assert plan["title"] == "制造业 AI Agent FDE 超全学习版面试题库"
    assert plan["fullBatchCount"] == 12
    assert plan["targetQuestionCount"] == 1


def test_full_continuation_prompt_has_overlap_and_question_shape_rules():
    prompt = interview_plan._full_continuation_prompt(
        chunk_index=2,
        prior_questions=["RAG 召回数量怎么平衡延迟？", "任务队列重复消费怎么处理？"],
        coverage_plan=["RAG 检索", "异步任务", "评测体系"],
        next_topics=["评测体系", "私有化部署"],
        batch_size=10,
    )
    assert "主题避重" in prompt
    assert "已覆盖主题只能作为新题的背景约束" in prompt
    assert "60–80" in prompt
    assert "只问一个主问题" in prompt
    assert "多个小问拆到 followUps" in prompt


def test_normalize_plan_splits_long_multi_question_stem_into_main_and_followups():
    long_stem = (
        "在一个高并发制造现场报工系统里，面对网络抖动、设备重复上报和员工重复点击，"
        "你会怎样设计幂等与去重链路？为什么不能只用唯一索引？如果 Redis 不可用又怎么降级？"
    )
    assert len(long_stem) > 80
    raw = {
        "title": "多小问拆测试",
        "questions": [
            {
                "question": long_stem,
                "followUps": ["已有追问：怎么验证去重效果？"],
            }
        ],
        "timeline": [{"phase": "模块一", "minutes": 60, "goal": "测试", "questionCount": 1}],
    }
    plan = interview_plan.normalize_plan(
        raw,
        company="深圳",
        role="AI Agent FDE",
        salary="25-35K",
        duration_minutes=60,
        styles=["scenario"],
        target_question_count=1,
        web_result={"used": False, "sources": []},
        bank_refs=[],
    )
    question = plan["questions"][0]
    assert question["question"].endswith("？")
    assert len(question["question"]) < len(long_stem)
    assert "为什么不能只用唯一索引？" in question["followUps"]
    assert "如果 Redis 不可用又怎么降级？" in question["followUps"]
    assert "已有追问：怎么验证去重效果？" in question["followUps"]
    assert len(question["followUps"]) <= 4