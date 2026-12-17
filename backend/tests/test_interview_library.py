"""面试题库/知识库只读检索回归测试。"""

from __future__ import annotations

from app.services.interview_library import (
    format_knowledge,
    format_question,
    get_question,
    knowledge_count,
    knowledge_detail,
    library_meta,
    list_knowledge_summaries,
    list_question_summaries,
    question_count,
    question_detail,
    questions,
    random_question,
    search_knowledge,
    search_library,
    search_questions,
)


def test_bank_and_knowledge_are_complete():
    assert question_count() == len(questions())
    assert question_count() >= 428
    assert knowledge_count() == 12


def test_get_question_by_id_and_title():
    by_id = get_question("B-1-1")
    assert by_id is not None
    assert by_id["title"] == "手写 ReAct 循环"
    assert "while" in by_id["answer"]

    by_title = get_question(title="手写 ReAct 循环")
    assert by_title is not None
    assert by_title["id"] == "B-1-1"

    assert get_question("不存在-的-题号") is None


def test_search_rag_permission_question():
    ids = [item["id"] for item in search_questions("RAG 权限", limit=8)]
    assert "X-RAG-ACL-01" in ids


def test_search_questions_filters_group_and_type():
    rows = search_questions("", limit=10, group="agent")
    assert rows
    assert all(item["group"] == "agent" for item in rows)

    debug_rows = search_questions("", limit=10, qtype="debug")
    assert debug_rows
    assert all(item["type"] == "debug" for item in debug_rows)


def test_search_knowledge_deepseek():
    ids = [item["id"] for item in search_knowledge("DeepSeek V4.1", limit=6)]
    assert "kb-deepseek-evolution" in ids


def test_formats_keep_rubric_and_sources():
    question = get_question("B-1-1")
    text = format_question(question, include_answer=False)
    assert "题号：B-1-1" in text
    assert "评分点" in text
    assert "while" in text
    assert "参考答案（题库原文）" not in text

    article = search_knowledge("DeepSeek V4.1", limit=1)[0]
    article_text = format_knowledge(article)
    assert article["title"] in article_text
    assert "来源" in article_text


def test_library_meta_and_paginated_summaries():
    meta = library_meta()
    assert meta["count"] == question_count()
    assert meta["knowledgeCount"] == 12
    assert meta["sourceCounts"]["书B"] > 0
    assert meta["version"]
    assert meta["trackCounts"]["general"] > 0
    assert meta["trackCounts"]["project"] > 0
    assert meta["trackCounts"]["handwrite"] > 0

    page = list_question_summaries(limit=60)
    assert page["total"] == question_count()
    assert len(page["items"]) == 60
    # 列表只带轻字段，答案/评分点不能回到首屏 payload。
    assert "answer" not in page["items"][0]
    assert "rubric" not in page["items"][0]
    assert page["items"][0]["title"]


def test_track_and_project_filters():
    general = list_question_summaries(track="general", limit=400)
    assert general["total"] > 0
    assert all(item["track"] == "general" for item in general["items"])

    project = list_question_summaries(track="project", limit=400)
    assert project["total"] > 20
    assert all(item["track"] == "project" and item["projectId"] for item in project["items"])

    one_project = list_question_summaries(track="project", project="P1", limit=400)
    assert one_project["total"] >= 3
    assert all(item["projectId"] == "P1" for item in one_project["items"])

    handwrite = list_question_summaries(track="handwrite", limit=400)
    assert handwrite["total"] > 0
    assert all(item["type"] in {"code", "handwrite"} for item in handwrite["items"])


def test_random_question_respects_track():
    for _ in range(20):
        question = random_question(track="project", project="P5")
        assert question is not None
        assert question["track"] == "project"
        assert question["projectId"] == "P5"
    assert random_question(track="handwrite")["type"] in {"code", "handwrite"}


def test_question_and_knowledge_detail_are_full():
    question = question_detail("B-1-1")
    assert question is not None
    assert question["title"] == "手写 ReAct 循环"
    assert question["answer"]

    knowledge = knowledge_detail("kb-deepseek-evolution")
    assert knowledge is not None
    assert knowledge["title"].startswith("DeepSeek V3")
    assert knowledge["body"]


def test_library_search_returns_both_groups():
    payload = search_library("RAG 权限", limit=6)
    assert payload["query"]
    assert any(item["id"] == "X-RAG-ACL-01" for item in payload["questions"])
    assert any(item["id"] == "kb-deepseek-evolution" for item in search_library("DeepSeek V4.1", limit=6)["knowledge"])


def test_knowledge_list_is_summaries_only():
    payload = list_knowledge_summaries()
    assert payload["count"] == 12
    assert len(payload["items"]) == 12
    assert "body" not in payload["items"][0]


def test_question_report_accepts_ambiguous_reason():
    """「指代/上下文不清」是提问环境里的常见反馈类型，后端白名单要放行。"""
    from app.routers.interview import _REPORT_REASONS

    assert {"ambiguous", "stem", "answer", "other"} <= _REPORT_REASONS


def test_p12_questions_carry_boundaries_and_dual_answers():
    question = get_question("X-DISK-P12-01")
    assert question is not None
    assert question["track"] == "project"
    assert question["projectId"] == "P12"
    assert "S0" in question["question"] or "S8" in question["question"]
    assert question.get("oralAnswer")
    assert question.get("answer")

    text = format_question(question)
    assert "面试口述版" in text
    assert "学习详解" in text


def test_legacy_project_questions_have_disambiguation_note():
    for qid in ("X-PROJ-05", "X-PROJ-06", "X-PROJ-07"):
        question = get_question(qid)
        assert question is not None
        assert question.get("contextNote")

        summary = next(item for item in list_question_summaries(limit=500)["items"] if item["id"] == qid)
        assert summary["contextNote"]


def test_plan_bank_references_prefer_oral_answer():
    from app.services.interview_library import select_plan_bank_references

    refs = select_plan_bank_references(
        jd="AI Agent 研发中台 门禁 审计",
        resume="P12 Harness 工作流与证据链",
        role="AI Agent 开发",
        styles=["project"],
        limit=12,
    )
    p12 = next((item for item in refs if item["id"] == "X-DISK-P12-01"), None)
    assert p12 is not None
    assert p12["answerExcerpt"]
    assert "simulated" in p12["answerExcerpt"] or "执行器" in p12["answerExcerpt"]


def test_salary_guard_replaces_stale_jd_range():
    from app.services.interview_plan import ensure_requested_salary

    jd = "# AI Agent 工程师（10-20K）\n\n薪资：10-20K。\n"
    result = ensure_requested_salary(jd, "20-30K")
    title_line = result.splitlines()[0]
    assert "20-30K" in title_line
    assert "10-20K" not in title_line

    missing = ensure_requested_salary("# 岗位\n\n职责内容。", "25-35K")
    assert "25-35K" in missing


def test_full_learning_banks_are_varied_and_clean():
    """内置四套完整版学习题库：题量各不相同、按模块递进、追问灵活且不重复。"""
    from collections import Counter

    full = [item for item in questions() if str(item.get("id") or "").startswith("FULL-")]
    counts = Counter(item["resumeGroup"] for item in full)
    assert counts == {
        "full-agent-dev": 93,
        "full-agent-fde": 80,
        "full-manufacturing-fde": 86,
        "full-local-llm": 36,
    }
    assert len(full) == 295
    assert len({item["id"] for item in full}) == len(full)

    by_category: dict[str, set[str]] = {}
    chapters: dict[str, set[str]] = {}
    for item in full:
        group = item["resumeGroup"]
        normalized = " ".join(str(item["question"]).split())
        seen = by_category.setdefault(group, set())
        assert normalized not in seen, f"{group} 存在重复题干：{item['title']}"
        seen.add(normalized)
        chapters.setdefault(group, set()).add(item["chapter"])
        assert 2 <= len(item.get("followUps") or []) <= 6
        assert len(str(item.get("answer") or "")) >= 240
        assert item.get("oralAnswer")
        assert len(item.get("rubric") or []) >= 4
    assert all(len(names) >= 7 for names in chapters.values())

    local = [item for item in full if item["resumeGroup"] == "full-local-llm"]
    assert local[0]["question"].startswith("你接触过哪些常用的开源大模型")
    assert "硬件" in local[0]["question"]
    local_blob = "\n".join(
        " ".join(
            [
                str(item.get("title") or ""),
                str(item.get("question") or ""),
                str(item.get("answer") or ""),
                " ".join(item.get("tags") or []),
            ]
        )
        for item in local
    )
    assert "DGX Spark" in local_blob
    assert "CUDA" in local_blob
    assert "微调" in local_blob
    stems = "\n".join(str(item.get("question") or "") for item in local)
    for sku in ("R9700", "9070 XT", "PRO 6000D"):
        assert sku not in stems

