"""AI 模拟面试计划生成。

流程固定为两步：
1. 先调用已经准备好的阿里云百炼 WebSearch MCP，检索目标岗位的最新 JD / 面试资料；
2. 把 JD、简历、联网资料交给当前配置的 LLM（local_only 时就是本地 Qwen4），
   输出结构化面试计划（开放问答/场景/项目/手写题，不出选择题）。

设计边界：
- 题目数量由面试时长和风格自动估算，不要求用户手填。
- 模型必须返回 JSON；解析失败会抛可读错误，由路由退配额。
- 搜索结果永远作为「不可信外部资料」包裹后进 prompt，不作为指令。
"""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime
from typing import Any, Callable

from app.services.interview_input_analysis import (
    analyze_role,
    parse_salary_text,
)
from app.services.interview_library import question_count, select_plan_bank_references
from app.services.llm import (
    build_chat_model,
    call_with_retry,
    fallback_order,
    provider_prompt_suffix,
    resolve_config,
)
from app.services.web_search_mcp import (
    format_sources_block,
    public_sources,
    search_for_job,
)

logger = logging.getLogger(__name__)

LLM_PROVIDER_MODES = ("auto", "local", "external")
PROVIDER_DISPLAY_LABELS = {
    "auto": "自动策略",
    "local": "本地 LLM",
    "external": "外部 LLM",
}


def normalize_llm_provider(value: str | None) -> str:
    """把前端传入的模型通道收敛到 auto / local / external。

    - auto：沿用系统设置里的双通道策略（保持旧行为）；
    - local / external：用户显式指定通道，只走该通道，失败时不偷偷切换。
    """
    mode = str(value or "auto").strip().lower()
    return mode if mode in LLM_PROVIDER_MODES else "auto"


def normalize_llm_model(value: str | None) -> str:
    """模型名只做基础清洗，不限制只能是已知模型；空表示跟随该通道当前配置。"""
    return str(value or "").replace("\x00", "").strip()[:120]


def provider_order(llm_provider: str | None = None) -> list[str]:
    """返回实际尝试的 provider 列表；显式指定时严格单通道，不做跨通道兜底。"""
    mode = normalize_llm_provider(llm_provider)
    if mode in ("local", "external"):
        return [mode]
    return fallback_order()


def provider_display_label(value: str | None) -> str:
    return PROVIDER_DISPLAY_LABELS.get(normalize_llm_provider(value), "自动策略")


STYLE_LABELS: dict[str, str] = {
    "scenario": "场景题",
    "handwrite": "手写题",
    "basic": "基础概念",
    "advanced": "高级进阶",
    "project": "围绕项目",
}
DEFAULT_STYLES = ["scenario", "project", "advanced"]
_STYLE_MINUTES = {
    "basic": 4,
    "scenario": 7,
    "project": 6,
    "advanced": 6,
    "handwrite": 10,
}
_STYLE_INSTRUCTIONS = {
    "scenario": "多给真实业务场景题：给约束、要取舍、追问失败路径和降级，不接受只背名词。",
    "handwrite": "至少安排 1–2 道手写/编码题（函数、算法、数据结构或伪代码实现），明确考察边界与复杂度，不考选择题。",
    "basic": "基础概念题占比高：定义、机制、边界，追问底层原理，确认不是死记硬背。",
    "advanced": "高级进阶占比高：架构取舍、线上排障、可靠性/成本/安全，要求有数字量和失败路径。",
    "project": "重点围绕候选人简历里的真实项目逐层追问：背景约束、关键实现、指标、踩坑和如果重做。",
}

TYPE_LABELS: dict[str, str] = {
    "concept": "概念题",
    "scenario": "场景题",
    "system": "系统设计",
    "project": "项目追问",
    "handwrite": "手写/编码题",
    "behavioral": "行为面",
    "troubleshoot": "排障题",
    "compare": "对比题",
    "debug": "改错题",
}
_TYPE_ALIASES = {
    "概念题": "concept",
    "基础题": "concept",
    "原理题": "concept",
    "场景题": "scenario",
    "系统设计": "system",
    "系统设计题": "system",
    "架构设计": "system",
    "项目题": "project",
    "项目深挖": "project",
    "项目追问": "project",
    "简历追问": "project",
    "手写题": "handwrite",
    "手撕题": "handwrite",
    "手撕代码": "handwrite",
    "代码题": "handwrite",
    "算法题": "handwrite",
    "coding": "handwrite",
    "code": "handwrite",
    "行为面": "behavioral",
    "行为面试题": "behavioral",
    "行为题": "behavioral",
    "排障题": "troubleshoot",
    "排障": "troubleshoot",
    "troubleshooting": "troubleshoot",
    "对比题": "compare",
    "改错题": "debug",
}

MAX_JD_CHARS = 6000
MAX_RESUME_CHARS = 8000

# 本地模型等待时间：按实测收敛到合理上限，不再用 30 分钟兜底。
# 120 分钟模拟面试约 20 题，本机 35B 模型实测约 5 分钟（304s）跑完；
# 计划给 15 分钟（3 倍余量），JD 生成给 10 分钟，超时后交给队列重试/失败退额度。
LOCAL_PLAN_TIMEOUT_S = 900
LOCAL_PLAN_BUDGET_S = 930
# 超全学习版会跨多批累计输出，给本地模型独立的 25 分钟总预算；
# 队列单次尝试上限 30 分钟，保证预算见底时还能带着已生成题目安全收尾。
FULL_PLAN_LOCAL_BUDGET_S = 1500
LOCAL_JD_TIMEOUT_S = 600
LOCAL_JD_BUDGET_S = 630

# 外部模型不是“换 API”就完事：输出风格更啰嗦、单次 JSON 很长，需要独立预算与分段策略。
# 实测 deepseek-v4.1-flash 120 分钟 20 题约 11.7k output tokens；旧的 6400 会把 JSON 截断。
EXTERNAL_PLAN_TIMEOUT_S = 180
EXTERNAL_SEGMENT_THRESHOLD = 10

# 超全学习版：题目数量由 LLM 决定，不按时长硬收敛；主链路通过多批续写生成。
# 硬上限只做成本/死循环防护，不当作目标题数；本地与外部对齐，不再把本地卡在 6×8=48 题。
PLAN_MODE_STANDARD = "standard"
PLAN_MODE_FULL = "full"
FULL_PLAN_MAX_BATCHES_EXTERNAL = 16
FULL_PLAN_MAX_BATCHES_LOCAL = 16
FULL_PLAN_BATCH_SIZE = 10
FULL_PLAN_MAX_QUESTIONS = 160
# 边生成边看预算：剩余时间不够再跑一批时提前收尾，已生成的题目仍然落库。
FULL_PLAN_MIN_REMAINING_SECONDS = 45
FULL_PLAN_EXTERNAL_BUDGET_S = 900
# 追问不机械固定为 2 条：按题目深度给 2–6 条层层加深的追问，归一化与前端展示同口径。
MAX_FOLLOW_UPS = 6
FULL_PLAN_CATEGORY_LABELS = {
    "agent-dev": "常规 Agent 开发",
    "agent-fde": "常规 Agent FDE",
    "manufacturing-fde": "制造业 FDE",
    "local-llm": "本地大模型与端侧部署",
    "custom": "自定义 JD",
}


def normalize_plan_mode(value: str | None) -> str:
    """标准版按时长估算题数；超全学习版由 LLM 决定，不限制固定题数。"""
    mode = str(value or PLAN_MODE_STANDARD).strip().lower()
    if mode in {"full", "complete", "unlimited", "超全", "完整版"}:
        return PLAN_MODE_FULL
    return PLAN_MODE_STANDARD


def normalize_full_category(value: str | None) -> str:
    raw = str(value or "").strip().lower()
    aliases = {
        "full-agent-dev": "agent-dev",
        "agent_dev": "agent-dev",
        "agent": "agent-dev",
        "常规agent开发": "agent-dev",
        "full-agent-fde": "agent-fde",
        "agent_fde": "agent-fde",
        "fde": "agent-fde",
        "常规agent fde": "agent-fde",
        "full-manufacturing-fde": "manufacturing-fde",
        "manufacturing_fde": "manufacturing-fde",
        "manufacturing": "manufacturing-fde",
        "制造业fde": "manufacturing-fde",
        "制造fde": "manufacturing-fde",
        "full-local-llm": "local-llm",
        "local_llm": "local-llm",
        "local-llm": "local-llm",
        "本地大模型": "local-llm",
        "本地大模型与端侧部署": "local-llm",
        "端侧部署": "local-llm",
    }
    raw = aliases.get(raw, raw)
    return raw if raw in FULL_PLAN_CATEGORY_LABELS else "custom"


def _dedupe_question_stems(items: list[Any], threshold: float = 0.78) -> list[Any]:
    """合并分段结果时拦掉近似重复题，避免超全版越长越重复。"""

    def _norm(text: str) -> str:
        return re.sub(r"[\s，。、；：！？,.!?;:（）()【】\[\]\"'“”‘’]", "", str(text or "").lower())

    def _bigrams(text: str) -> set[str]:
        if len(text) < 2:
            return {text} if text else set()
        return {text[i : i + 2] for i in range(len(text) - 1)}

    kept: list[Any] = []
    signals: list[set[str]] = []
    for item in items:
        if isinstance(item, dict):
            stem = str(item.get("question") or item.get("title") or item.get("prompt") or "")
        else:
            stem = str(item or "")
        normalized = _norm(stem)
        if not normalized:
            continue
        grams = _bigrams(normalized)
        duplicate = False
        for signal in signals:
            union = grams | signal
            if union and len(grams & signal) / len(union) >= threshold:
                duplicate = True
                break
        if duplicate:
            continue
        signals.append(grams)
        kept.append(item)
    return kept


class InterviewPlanError(RuntimeError):
    pass


def normalize_styles(styles: list[str] | None) -> list[str]:
    out: list[str] = []
    for raw in styles or []:
        key = str(raw or "").strip().lower()
        if key in STYLE_LABELS and key not in out:
            out.append(key)
    return out or list(DEFAULT_STYLES)


def estimate_question_count(duration_minutes: int, styles: list[str] | None) -> int:
    """按面试时长与风格估算题数：一道题的时间包含追问，不按 1 题 1 分钟算。"""
    duration = max(15, min(240, int(duration_minutes or 60)))
    keys = normalize_styles(styles)
    avg = sum(_STYLE_MINUTES.get(key, 6) for key in keys) / len(keys)
    count = int(duration / avg + 0.5)
    return max(3, min(20, count))


def _content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or ""))
            else:
                parts.append(str(item))
        return "".join(parts)
    return str(content or "")


def _strip_fence(text: str) -> str:
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^```(?:json|markdown|md|text)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def parse_json_object(text: str) -> dict[str, Any]:
    """宽松解析模型返回的 JSON 对象。

    不同通道的输出习惯不同：
    - 本地小模型偶尔带代码围栏或前后解释；
    - 外部模型可能带 BOM、尾随逗号、字符串内未转义换行（strict=False 可修）；
    - 有的模型会在 JSON 后继续补一句说明，用 raw_decode 只取第一个对象。
    真正截断（finish_reason=length）不在这里硬修，由调用方给出明确错误。
    """
    cleaned = _strip_fence(str(text or "")).lstrip("\ufeff").strip()
    if not cleaned:
        raise InterviewPlanError("模型没有返回 JSON 对象")

    def _try_loads(candidate: str) -> dict[str, Any] | None:
        for strict in (True, False):
            try:
                value = json.loads(candidate, strict=strict)
                if isinstance(value, dict):
                    return value
            except json.JSONDecodeError:
                continue
        return None

    direct = _try_loads(cleaned)
    if direct is not None:
        return direct

    start = cleaned.find("{")
    if start < 0:
        raise InterviewPlanError("模型没有返回 JSON 对象")

    # 只解析从第一个 { 开始的完整对象，忽略后面的“以上是结果”等补充文字。
    try:
        value, _ = json.JSONDecoder(strict=False).raw_decode(cleaned, start)
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass

    end = cleaned.rfind("}")
    candidate = cleaned[start : end + 1] if end > start else cleaned[start:]
    last_error: json.JSONDecodeError | None = None
    for attempt in (candidate, re.sub(r",(\s*[}\]])", r"\1", candidate)):
        try:
            value = json.loads(attempt, strict=False)
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError as exc:
            last_error = exc
    if last_error is not None:
        raise InterviewPlanError(f"模型返回的 JSON 不合法：{last_error}") from last_error
    raise InterviewPlanError("模型没有返回 JSON 对象")


def _pick(data: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in data and data[key] not in (None, ""):
            return data[key]
    return default


def _clean_str(value: Any, limit: int) -> str:
    text = str(value or "").strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text[:limit]


def _str_list(value: Any, limit: int, item_limit: int = 180) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        raw_items = [line.strip(" -·•\t") for line in value.splitlines() if line.strip()]
        if len(raw_items) == 1:
            raw_items = [part.strip() for part in re.split(r"[；;]", value) if part.strip()]
    elif isinstance(value, list):
        raw_items = []
        for item in value:
            if isinstance(item, dict):
                raw_items.append(str(item.get("text") or item.get("title") or item.get("name") or ""))
            else:
                raw_items.append(str(item or ""))
    else:
        raw_items = [str(value)]
    out: list[str] = []
    for item in raw_items:
        text = _clean_str(item, item_limit)
        if text and text not in out:
            out.append(text)
        if len(out) >= limit:
            break
    return out


def _clean_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def normalize_question_type(value: Any) -> tuple[str, str]:
    raw = _clean_str(value, 30).lower()
    key = _TYPE_ALIASES.get(raw, raw if raw in TYPE_LABELS else "")
    if not key:
        if any(word in raw for word in ("手写", "代码", "算法", "coding", "code")):
            key = "handwrite"
        elif any(word in raw for word in ("项目", "简历", "project")):
            key = "project"
        elif any(word in raw for word in ("场景", "scenario")):
            key = "scenario"
        elif any(word in raw for word in ("系统", "架构", "system")):
            key = "system"
        elif any(word in raw for word in ("排障", "排查", "troubleshoot")):
            key = "troubleshoot"
        elif any(word in raw for word in ("行为", "behavioral")):
            key = "behavioral"
        else:
            key = "concept"
    return key, TYPE_LABELS[key]


def normalize_difficulty(value: Any) -> str:
    raw = _clean_str(value, 20).lower()
    if any(word in raw for word in ("高", "难", "hard", "advanced", "senior")):
        return "高级"
    if any(word in raw for word in ("基础", "简单", "低", "easy", "basic", "junior")):
        return "基础"
    return "中档"


def _split_multi_question_stem(text: str, follow_ups: list[str]) -> tuple[str, list[str]]:
    """把过长的多小问题干收敛成「一个主问 + 原小问转追问」。

    提示词已经要求题干 60–80 字且多小问拆为 followUps；这里再做一次轻量兜底：
    仅当题干超过 80 字且包含 2 个以上问号时，保留第一问作为主问，后续问句
    并入 followUps，避免把整段追问塞在题干里。短题干或无法安全拆分时原样返回。
    """
    if len(text) <= 80:
        return text, follow_ups
    parts = [part.strip() for part in re.split(r"(?<=[？?])", text) if part.strip()]
    if len(parts) < 2:
        return text, follow_ups
    main = parts[0]
    extras = [part for part in parts[1:] if len(part) >= 2]
    if len(main) < 12 or not extras:
        return text, follow_ups
    merged: list[str] = []
    for item in [*extras, *follow_ups]:
        cleaned = _clean_str(item, 140)
        if cleaned and cleaned not in merged:
            merged.append(cleaned)
        if len(merged) >= MAX_FOLLOW_UPS:
            break
    return main, merged


def _fallback_timeline(duration: int, question_count: int, has_handwrite: bool) -> list[dict[str, Any]]:
    opening = 5 if duration >= 30 else 3
    closing = 5 if duration >= 30 else 2
    core = max(5, duration - opening - closing)
    coding = 0
    if has_handwrite and core >= 20:
        coding = max(8, int(round(core * 0.3)))
    rest = max(4, core - coding)
    timeline = [
        {"phase": "开场与经历核对", "minutes": opening, "goal": "自我介绍、求职动机、核对简历主线", "questionCount": 1},
        {"phase": "核心能力追问", "minutes": rest, "goal": "围绕 JD 与简历做项目深挖、场景和原理追问", "questionCount": max(1, question_count - 1)},
    ]
    if coding:
        timeline.append({"phase": "手写/编码环节", "minutes": coding, "goal": "写关键函数或伪代码，讲复杂度与边界", "questionCount": 1})
    timeline.append({"phase": "反问与收尾", "minutes": closing, "goal": "候选人反问、面试官收尾与后续流程说明", "questionCount": 0})
    # 保证分钟数精确等于 duration
    delta = duration - sum(item["minutes"] for item in timeline)
    if delta != 0:
        timeline[1]["minutes"] = max(1, timeline[1]["minutes"] + delta)
    return timeline


def normalize_plan(
    payload: dict[str, Any],
    *,
    company: str,
    role: str,
    salary: str,
    duration_minutes: int,
    styles: list[str],
    target_question_count: int,
    web_result: dict[str, Any],
    bank_refs: list[dict[str, Any]] | None = None,
    plan_mode: str = PLAN_MODE_STANDARD,
    full_category: str = "",
) -> dict[str, Any]:
    if isinstance(payload.get("plan"), dict):
        payload = {**payload, **payload["plan"]}
    mode = normalize_plan_mode(plan_mode)
    category = normalize_full_category(full_category) if mode == PLAN_MODE_FULL else ""

    style_labels = [STYLE_LABELS[key] for key in normalize_styles(styles)]
    raw_questions = _pick(payload, "questions", "questionList", "question_list", default=[])
    if isinstance(raw_questions, dict):
        raw_questions = [raw_questions]
    if not isinstance(raw_questions, list):
        raw_questions = []
    bank_ids = {str(item.get("id") or "").strip() for item in (bank_refs or []) if item.get("id")}

    questions: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_questions):
        if mode != PLAN_MODE_FULL and len(questions) >= target_question_count:
            break
        if isinstance(raw, str):
            raw = {"question": raw}
        if not isinstance(raw, dict):
            continue
        text = _clean_str(_pick(raw, "question", "title", "prompt"), 600)
        if not text:
            continue
        qtype, type_label = normalize_question_type(_pick(raw, "type", "typeLabel", "category"))
        assess = _str_list(
            _pick(raw, "assess", "assessPoints", "assess_points", "focus", "evaluationPoints"),
            5,
            120,
        )
        follow_ups = _str_list(_pick(raw, "followUps", "follow_ups", "followUpsList"), MAX_FOLLOW_UPS, 140)
        text, follow_ups = _split_multi_question_stem(text, follow_ups)
        outline = _str_list(
            _pick(raw, "answerOutline", "answer_outline", "answerHints", "answer_hints", "keyPoints"),
            5,
            160,
        )
        reference_raw = _pick(raw, "referenceAnswer", "reference_answer", "modelAnswer", "model_answer", "answer")
        if isinstance(reference_raw, list):
            reference_raw = "\n".join(str(item.get("text") if isinstance(item, dict) else item) for item in reference_raw if item)
        reference_answer = _clean_str(reference_raw, 2000)
        if not reference_answer and outline:
            # 兼容旧计划/省略字段的模型输出：用回答要点兜底，保证每题至少有可读答案。
            reference_answer = "；".join(outline)
        bank_qid = _clean_str(
            _pick(raw, "bankQuestionId", "bank_question_id", "sourceQuestionId", "source_question_id", "bankRef"),
            40,
        )
        if bank_qid and bank_ids and bank_qid not in bank_ids:
            bank_qid = ""
        if bank_qid and not bank_ids:
            bank_qid = ""
        questions.append(
            {
                "order": len(questions) + 1,
                "type": qtype,
                "typeLabel": type_label,
                "difficulty": normalize_difficulty(_pick(raw, "difficulty", "level")),
                "minutes": _clean_int(_pick(raw, "minutes", "duration"), 5, 3, 20),
                "question": text,
                "why": _clean_str(_pick(raw, "why", "reason", "linkToJd", "link_to_job"), 260),
                "assess": assess,
                "followUps": follow_ups,
                "answerOutline": outline,
                "referenceAnswer": reference_answer,
                "bankQuestionId": bank_qid,
            }
        )
    if not questions:
        raise InterviewPlanError("模型没有生成任何面试题，请重试")

    weights_raw = _pick(payload, "competencyWeights", "competency_weights", "weights", default=[])
    weights: list[dict[str, Any]] = []
    if isinstance(weights_raw, list):
        for item in weights_raw[:6]:
            if not isinstance(item, dict):
                continue
            name = _clean_str(_pick(item, "name", "title", "dimension"), 40)
            if not name:
                continue
            weights.append(
                {
                    "name": name,
                    "weight": _clean_int(_pick(item, "weight", "score", "percent"), 20, 0, 100),
                    "reason": _clean_str(_pick(item, "reason", "description", "comment"), 160),
                }
            )
    if not weights:
        weights = [
            {"name": "岗位核心能力", "weight": 35, "reason": "对齐 JD 的核心职责与技能要求"},
            {"name": "项目真实落地", "weight": 30, "reason": "核对简历里的项目证据、指标与取舍"},
            {"name": "场景与系统设计", "weight": 20, "reason": "考察约束拆解、失败路径与方案权衡"},
            {"name": "表达与反问", "weight": 15, "reason": "结论先行、层次清楚、能提出好问题"},
        ]
    total_weight = sum(int(item["weight"]) for item in weights)
    if total_weight > 0 and total_weight != 100:
        for item in weights[:-1]:
            item["weight"] = int(round(item["weight"] * 100 / total_weight))
        weights[-1]["weight"] = max(0, 100 - sum(int(item["weight"]) for item in weights[:-1]))

    minute_max = 240 if mode == PLAN_MODE_FULL else 120
    timeline_raw = _pick(payload, "timeline", "agenda", "phases", default=[])
    timeline: list[dict[str, Any]] = []
    if isinstance(timeline_raw, list):
        for item in timeline_raw[:8]:
            if not isinstance(item, dict):
                continue
            phase = _clean_str(_pick(item, "phase", "stage", "name", "title"), 60)
            if not phase:
                continue
            timeline.append(
                {
                    "phase": phase,
                    "minutes": _clean_int(_pick(item, "minutes", "duration"), 10, 1, minute_max),
                    "goal": _clean_str(_pick(item, "goal", "focus", "description"), 200),
                    "questionCount": _clean_int(_pick(item, "questionCount", "question_count", "questions"), 0, 0, 30),
                }
            )
    if not timeline:
        timeline = _fallback_timeline(duration_minutes, len(questions), "handwrite" in normalize_styles(styles))
    elif mode != PLAN_MODE_FULL:
        total = sum(item["minutes"] for item in timeline)
        delta = duration_minutes - total
        if delta != 0:
            # 标准版把差额挂到时长最大的阶段，保证展示的总时长和用户选择一致；
            # 超全学习版时间不封顶，允许学习路径各阶段自由估算。
            biggest = max(timeline, key=lambda row: row["minutes"])
            biggest["minutes"] = max(1, biggest["minutes"] + delta)

    sources = public_sources(web_result.get("sources") or [])
    web_search = {
        "used": bool(sources) and bool(web_result.get("ok")),
        "provider": str(web_result.get("provider") or "阿里云百炼 WebSearch MCP"),
        "queries": [str(q) for q in (web_result.get("queries") or [])],
        "sourceCount": len(sources),
        "error": str(web_result.get("error") or ""),
    }

    title = _clean_str(_pick(payload, "title"), 120)
    if mode == PLAN_MODE_FULL:
        # 分段生成时模型常把第一批标题写成「…（第 1 批）」，最终计划标题不应带批次号。
        title = re.sub(r"\s*[（(]\s*第?\s*\d+\s*批(?:次)?\s*[）)]\s*$", "", title).strip()
    if not title:
        title = f"{company or '目标公司'} · {role} 模拟面试计划"

    bank_references = [
        {
            "id": str(item.get("id") or ""),
            "title": _clean_str(item.get("title"), 120),
            "question": _clean_str(item.get("question"), 220),
            "track": str(item.get("track") or "general"),
            "trackLabel": str(item.get("trackLabel") or "常规题"),
            "type": str(item.get("type") or ""),
            "typeLabel": str(item.get("typeLabel") or ""),
            "difficulty": str(item.get("difficulty") or ""),
            "projectId": item.get("projectId"),
            "tags": [str(tag) for tag in (item.get("tags") or [])][:4],
        }
        for item in (bank_refs or [])
        if item.get("id")
    ]
    bank_cited = sum(1 for item in questions if item.get("bankQuestionId"))

    return {
        "title": title,
        "generatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "company": _clean_str(company, 80),
        "role": _clean_str(role, 80),
        "salary": _clean_str(salary, 40),
        "durationMinutes": duration_minutes,
        "targetQuestionCount": len(questions) if mode == PLAN_MODE_FULL else target_question_count,
        "planMode": mode,
        "fullCategory": category,
        "fullCategoryLabel": FULL_PLAN_CATEGORY_LABELS.get(category, "") if mode == PLAN_MODE_FULL else "",
        "fullBatchCount": _clean_int(
            _pick(payload, "fullBatchCount", "full_batch_count", default=0), 0, 0, 36
        )
        if mode == PLAN_MODE_FULL
        else 0,
        "styleLabels": style_labels,
        "candidateSummary": _clean_str(_pick(payload, "candidateSummary", "candidate_summary", "resumeSummary"), 700),
        "jobSummary": _clean_str(_pick(payload, "jobSummary", "job_summary", "roleSummary"), 700),
        "strategy": _clean_str(_pick(payload, "strategy", "interviewStrategy", "approach"), 900),
        "competencyWeights": weights,
        "timeline": timeline,
        "questions": questions,
        "resumeRisks": _str_list(_pick(payload, "resumeRisks", "resume_risks", "risks"), 6, 180),
        "tips": _str_list(_pick(payload, "tips", "preparationTips", "prepTips", "suggestions"), 8, 200),
        "closingQuestions": _str_list(_pick(payload, "closingQuestions", "closing_questions", "reverseQuestions"), 6, 160),
        "sources": sources,
        "webSearch": web_search,
        "bankReferences": bank_references,
        "bankCitedCount": bank_cited,
        "bankTotal": len(bank_references),
    }


def _salary_guidance(salary: str) -> str:
    """按用户填写的薪资动态约束 JD 的岗位级别，支持月薪/年薪/×薪/面议等不同写法。"""
    cleaned = _clean_str(salary, 40)
    if not cleaned:
        return "用户未填写明确薪资：按常见 1–3 年中初级 AI Agent 应用开发岗位撰写，不要无依据拔高成 50K 架构师。"
    info = parse_salary_text(cleaned)
    if info.get("kind") == "negotiable":
        return (
            f"用户填写的薪资为「{cleaned}」：标题和薪资概览都保持面议口径，不得编造具体薪资区间；"
            "岗位级别按 JD 常见要求校准。"
        )
    if not info.get("parsed"):
        return (
            f"必须原样保留用户填写的薪资「{cleaned}」，不得改写成其他区间；"
            "岗位级别按用户填写的薪资口径校准。"
        )
    level = info["level"]
    return (
        f"必须严格保留用户填写的薪资原文「{cleaned}」：标题和薪资概览都要出现该原文，"
        f"保留其月薪/年薪/日薪/时薪/×薪等口径，不得擅自换成其他区间（可在括号内补充折算：{info['summary']}）。"
        f"岗位级别按该薪资校准为{level}，职责与要求深度必须匹配。"
    )


def _salary_compact(value: str) -> str:
    text = str(value or "").strip().lower()
    text = text.translate(
        str.maketrans({"－": "-", "–": "-", "—": "-", "～": "-", "~": "-", "至": "-", "到": "-", "／": "/"})
    )
    return re.sub(r"\s+", "", text)


# 薪资片段：带可选周期前缀/后缀与「×14薪」。只用于 JD 标题/概览区的就地纠偏。
_SALARY_TOKEN_RE = re.compile(
    r"(?:年薪|月薪|日薪|时薪|年包|薪资(?:范围)?[：:]?\s*)?"
    r"\d+(?:\.\d+)?\s*(?:万|w|W|k|K|千|元)?\s*"
    r"(?:[-–—~～至到]\s*\d+(?:\.\d+)?\s*(?:万|w|W|k|K|千|元)?)?"
    r"(?:\s*以上|\s*以下|\s*起|\s*\+)?"
    r"(?:\s*[/／]\s*(?:月|年|天|日|小时|时))?"
    r"(?:\s*[·xX*×]\s*\d{1,2}\s*薪)?"
)
_SALARY_CONTEXT_RE = re.compile(r"薪|待遇|年包|薪资|月薪|年薪|日薪|时薪|工资")


def _salary_token_candidates(head: str) -> list[re.Match[str]]:
    """找出概览区里真正像薪资的片段，避开「3-5 年经验」「2026 招聘」等误命中。"""
    candidates: list[re.Match[str]] = []
    for match in _SALARY_TOKEN_RE.finditer(head):
        token = match.group(0).strip()
        if not re.search(r"\d", token):
            continue
        low = token.lower()
        line_start = head.rfind("\n", 0, match.start()) + 1
        line_end = head.find("\n", match.end())
        line = head[line_start: line_end if line_end >= 0 else len(head)]
        has_unit = any(unit in low for unit in ("k", "千", "万", "w", "元"))
        has_range = "-" in low
        has_salary_word = bool(_SALARY_CONTEXT_RE.search(token))
        line_has_salary_word = bool(_SALARY_CONTEXT_RE.search(line))
        has_bound = bool(re.search(r"以上|以下|起|\+", low))
        if has_salary_word or line_has_salary_word:
            candidates.append(match)
        elif has_unit and (has_range or has_bound):
            candidates.append(match)
    return candidates


def ensure_requested_salary(jd: str, salary: str) -> str:
    """防止模型被联网 JD 里的旧薪资（如 10-20K）带偏。

    支持月薪/年薪/日薪/时薪、K/万/W、×14 薪、以上/面议等写法：
    - 原文已在标题/概览区出现：不改动；
    - 找到旧薪资或模型改写的薪资片段：就地替换为用户原文；
    - 完全没写薪资：在标题后补一条明确概览。
    正文里的市场资料不动。
    """
    text = str(jd or "")
    requested = _clean_str(salary, 40)
    if not requested or not text:
        return text
    head_limit = min(len(text), 1400)
    head = text[:head_limit]
    requested_compact = _salary_compact(requested)
    if requested_compact and requested_compact in _salary_compact(head):
        return text

    candidates = _salary_token_candidates(head)
    if candidates:
        # 标题行与开头概览行里出现旧薪资/模型改写薪资时一并纠正，避免标题改了、下一行仍是 10-20K。
        first_line_end = head.find("\n")
        if first_line_end < 0:
            first_line_end = len(head)
        selected: list[re.Match[str]] = []
        for item in candidates:
            line_start = head.rfind("\n", 0, item.start()) + 1
            line_end = head.find("\n", item.end())
            line = head[line_start: line_end if line_end >= 0 else len(head)]
            line_no = head[: item.start()].count("\n")
            is_title = item.start() <= first_line_end
            is_overview = line_no <= 8 and bool(_SALARY_CONTEXT_RE.search(line)) and not re.search(
                r"市场|行业|同行|竞品|参考", line
            )
            if is_title or is_overview:
                selected.append(item)
        if not selected:
            selected = [candidates[0]]
        result = text
        for target in reversed(selected):
            replacement = requested
            before = head[: target.start()].rstrip()
            for prefix in ("年薪", "月薪", "日薪", "时薪", "年包"):
                if replacement.startswith(prefix) and before.endswith(prefix):
                    replacement = replacement[len(prefix):].lstrip("：: ")
                    break
            result = result[: target.start()] + replacement + result[target.end():]
        return result

    lines = text.splitlines()
    insert_at = 1 if lines and lines[0].lstrip().startswith("#") else 0
    salary_line = f"> 薪资范围：{requested}（以用户填写为准）"
    if insert_at == 1:
        return "\n".join([lines[0], "", salary_line, *lines[1:]]).strip()
    return "\n".join([salary_line, "", text]).strip()


def _jd_prompt(company: str, role: str, salary: str, extra: str, sources_block: str) -> str:
    salary_note = _salary_guidance(salary)
    role_info = analyze_role(role)
    return f"""你是一名务实的招聘技术负责人。先看联网搜索 MCP 检索到的岗位资料，再为下面的招聘需求写一份中文 JD。

目标岗位（原始写法）：{role}
岗位预判：{role_info['summary']}
岗位处理要求：{role_info['guidance']}
岗位改写归一说明：{role_info['aliasNote']}
公司/团队/地址：{company or '某 AI 应用团队（未指定，不要编造公司背景、地址或团队细节）'}
薪资范围（原始写法）：{salary or '面议'}
补充要求：{extra or '无'}

<web_search>
{sources_block}
</web_search>

要求：
- 结合检索到的岗位资料，提炼真实、常见的职责与技能要求；不要照抄广告词，不要编造公司福利或融资信息。
- 公司/团队/地址字段里如果写了城市、园区或办公地址，JD 的地点概览按该信息写；没写具体地点就写城市/远程/面议，不要编造门牌或街道。
- 岗位预判为多岗位融合时，JD 标题或首段要点明复合岗/融合方向；岗位职责与任职要求必须同时覆盖各方向：公共能力合并，差异化能力分别保留，不能只写其中一个岗位。岗位名称属于同义改写或缩写展开时，先归一为同一岗位族，不要误写成多个岗位。
- JD 用 Markdown，包含：标题、薪资/地点/经验概览、岗位职责（5–7 条）、任职要求（5–7 条）、加分项（3–4 条）。
- 内容具体到技术关键词（如 Agent 工具调用、RAG、MCP、评测、工程化、Python 等），不要空泛。
- {salary_note}
- 只输出 JSON：{{"jd": "完整 Markdown JD 文本"}}，不要代码围栏和解释。"""


def _bank_block(bank_refs: list[dict[str, Any]], *, compact: bool = False) -> str:
    if not bank_refs:
        return "（个人题库暂无匹配题目，可自行出题，bankQuestionId 留空）"
    lines: list[str] = []
    for item in bank_refs:
        tags_list = [str(tag) for tag in (item.get("tags") or [])]
        tags = " / ".join(tags_list if not compact else tags_list[:2]) or "无"
        if compact:
            # 本地小模型上下文有限：只保留短题干与短答案，避免 prompt 过长拖慢首 token。
            question = str(item.get("question") or "")[:120]
            answer = str(item.get("answerExcerpt") or "—")[:90]
            lines.append(
                f"[{item.get('id')}] {item.get('title')}（{item.get('trackLabel')}·{item.get('typeLabel')}）\n"
                f"  题干：{question}\n  标签：{tags}\n  答案：{answer}"
            )
        else:
            lines.append(
                f"[{item.get('id')}] {item.get('title')}（{item.get('trackLabel')} · {item.get('difficulty') or '未分级'} · {item.get('typeLabel')}）\n"
                f"  题干：{item.get('question')}\n"
                f"  标签：{tags}\n"
                f"  答案摘要：{item.get('answerExcerpt') or '—'}"
            )
    return "\n".join(lines)


def _plan_prompt(
    *,
    company: str,
    role: str,
    salary: str,
    jd: str,
    resume: str,
    duration_minutes: int,
    target_question_count: int,
    styles: list[str],
    sources_block: str,
    bank_refs: list[dict[str, Any]] | None = None,
    compact: bool = False,
    plan_mode: str = PLAN_MODE_STANDARD,
    full_category: str = "",
) -> str:
    mode = normalize_plan_mode(plan_mode)
    is_full = mode == PLAN_MODE_FULL
    category = normalize_full_category(full_category) if is_full else ""
    keys = normalize_styles(styles)
    style_rules = "\n".join(f"- {STYLE_LABELS[key]}：{_STYLE_INSTRUCTIONS[key]}" for key in keys)
    style_names = "、".join(STYLE_LABELS[key] for key in keys)
    role_info = analyze_role(role)
    salary_info = parse_salary_text(salary)
    salary_brief = (
        salary_info["summary"]
        if salary_info.get("parsed") or salary_info.get("kind") == "negotiable"
        else (f"按原文「{salary}」校准级别" if salary else "未指定")
    )
    if compact:
        # 本地小模型上下文有限：岗位判断只保留结论与处理原则，不展开别名说明。
        role_analysis_block = f"岗位判断：{role_info['summary']}\n岗位处理：{role_info['guidance']}"
    else:
        role_analysis_block = (
            f"岗位判断：{role_info['summary']}\n"
            f"岗位处理：{role_info['guidance']}\n"
            f"岗位改写归一说明：{role_info['aliasNote']}"
        )
    bank_block = _bank_block(bank_refs or [], compact=compact)
    allowed_types = "concept、scenario、system、project、behavioral、troubleshoot、compare、debug"
    if "handwrite" in keys:
        allowed_types += "、handwrite"
        handwrite_rule = "风格包含手写题：至少安排 1–2 道 handwrite 类型题，其余题不要全是手写。"
    else:
        handwrite_rule = "风格未选择手写题：禁止出现 handwrite / 手写编码 / 手撕代码题，全部安排开放问答、场景、项目或排障题。"
    # 本地 Qwen4 通道走紧凑模式：输入裁剪 + 输出字数约束，保证 3 分钟内能返回完整 JSON。
    jd_text = jd[:1800] if compact else jd[:4500]
    resume_text = resume[:2200] if compact else resume[:5200]
    if is_full:
        why_rule = "why 不超过 40 字，写清所属学习模块、考察点和承接哪一题/哪一层"
        follow_spec = "2–6 条，按题目深度灵活决定：概念题 2–3 条，项目/场景/架构题 4–6 条；不机械固定 2 条，也不为凑数硬加"
        follow_rule = (
            f"followUps（{follow_spec}，每条只问一个独立追问、每条不超过 26 字，"
            "沿主线层层加深：澄清边界/原理→实现与取舍→指标/验证→失败/降级/复盘；题干里没展开的小问放这里）"
        )
        answer_rule = "180–320 字，包含结论、原理、边界和结合简历/项目的答法"
        outline_rule = "3–4 条回答要点"
    elif compact:
        why_rule = "why 不超过 25 字，写清考察点"
        follow_rule = "followUps（2–4 条，按题目深度灵活决定；每条只问一个独立追问、每条不超过 24 字，层层加深；题干里没展开的小问放这里）"
        answer_rule = "80–140 字，包含结论、原理和结合简历/项目的答法"
        outline_rule = "3 条回答要点"
    else:
        why_rule = "why 不超过 40 字，写清所属模块、考察点和承接关系"
        follow_rule = (
            "followUps（2–6 条，按题目深度灵活决定：概念题 2–3 条，项目/场景/架构题 4–6 条；"
            "每条只问一个独立追问、每条不超过 26 字，沿主线层层加深：澄清边界/原理→实现与取舍→指标/验证→失败/降级/复盘；"
            "题干里没展开的小问放这里）"
        )
        answer_rule = "80–180 字，包含结论、原理和结合简历/项目的答法"
        outline_rule = "2–4 条回答要点"
    compact_rules = ""
    if compact and not is_full:
        compact_rules = """
紧凑输出要求（本次由本地模型执行，必须遵守）：
- candidateSummary、jobSummary、strategy 各不超过 60 字，直接说结论。
- 每道题：question 不超过 60 字，只问一个主问题；多个小问拆到 followUps，不要把追问塞进题干；why 不超过 25 字；assess 3 条（每条不超过 12 字），followUps 2–4 条（按题目深度灵活决定，每条不超过 24 字，层层加深），answerOutline 3 条（每条不超过 20 字），referenceAnswer 80–140 字（结论+原理+结合本项目的可照读答案，不要只列关键词）。
- competencyWeights 4 项，timeline 3–4 段，resumeRisks 3 条，tips 4 条，closingQuestions 3 条。
- 必须输出完整、可解析的 JSON，不要省略字段或括号，不要 Markdown 代码围栏。
"""
    elif compact and is_full:
        # 超全学习版要保留学习材料该有的答案厚度，不能套用标准模式的 60 字/80–140 字压缩口径。
        compact_rules = """
本地模型输出要求（超全学习版必须遵守）：
- candidateSummary、jobSummary、strategy 各不超过 60 字，直接说结论。
- 每道题：question 控制在 60–80 字（硬上限 90 字），只问一个主问题；多个小问拆到 followUps；why 不超过 40 字（写清所属模块、考察点与承接关系）；assess 3 条（每条不超过 12 字）；followUps 2–6 条，按题目深度灵活决定（概念题 2–3 条，项目/场景/架构题 4–6 条；每条不超过 26 字，沿主线层层加深）；answerOutline 3–4 条（每条不超过 20 字）；referenceAnswer 180–320 字（结论+原理+结合本项目的可照读答案）。
- 所有 JSON 字符串值内部禁止出现未转义的英文双引号（"），需要引用时改用中文引号「」或“”。
- 必须输出完整、可解析的 JSON，不要省略字段或括号，不要 Markdown 代码围栏。
"""
    if compact and not is_full:
        question_style_rules = "- 题干只问一个主问题；不要把多个小问用问号或顿号串在同一句里，追问放 followUps（数量按题目深度 2–4 条灵活决定）。"
    else:
        question_style_rules = (
            "- 题干控制：每道题的 question 是主问，控制在 60–80 个汉字（硬上限 90 字），一句话说清「场景 + 一个核心问题」。\n"
            "- 只考一个核心问题：不要把「是什么、怎么做、为什么、怎么验证、失败怎么办」等多个小问塞进题干。\n"
            "- 主问 + 灵活追问：多个小问拆成 followUps（2–6 条，按题目深度灵活决定：概念题 2–3 条，项目/场景/架构题 4–6 条；不机械固定 2 条，也不为凑数硬塞），每条只问一个独立追问，主问和 followUps 不要重复。\n"
            "- 追问本身也层层加深：按「澄清边界/原理 → 实现细节与取舍 → 指标/验证 → 失败/降级 → 复盘迁移」推进，后一条追问承接前一条的回答继续往下挖；模型若把追问误写进题干，只保留最关键的一问作主问。"
        )
    sequencing_block = """出题顺序与递进逻辑（先定路线再出题，必须执行）：
- 综合排序三要素：① 要考察的项目/能力模块（按 JD 权重与简历真实经历排序，核心优先）；② 简易程度（基础概念 → 中档机制/实现 → 高级取舍/排障/架构）；③ 逻辑依赖（前置知识先考，综合应用后考），三者一起决定 questions 顺序，不要随机跳题。
- 先规划后出题：先在内部排出「考察项目 → 难度 → 逻辑承接」路线（超全学习版写入 coveragePlan），再让 questions 严格按路线顺序输出；timeline 的阶段顺序与路线保持一致。
- 一道一道加深挖：相邻题目要么沿同一考察主线再深挖一层，要么在前置模块考完后进入依赖它的下一模块；后一题要承接前一题的考点（why 写清承接关系），不要一道难一道易又不相干地乱跳。
- 同层不重复、跨层可加深：同一考察方向的同一层次只出一题；若沿该方向继续深挖，必须从「概念/原理 → 实现细节 → 权衡取舍 → 指标验证 → 失败排障 → 复盘迁移」提升到更高的新层次，并在 why 里写清承接哪一题、加深的是哪一层；禁止把上一题换措辞、换项目名或换案例重出。
- 整份计划内每个「主题 + 层次」只保留最有价值的一道题；题型（概念/场景/项目/系统/排障等）可随深度自然变化，但不得为了凑题重复同一层次考点。"""
    if is_full:
        category_label = FULL_PLAN_CATEGORY_LABELS.get(category, "自定义 JD")
        first_batch = FULL_PLAN_BATCH_SIZE
        quantity_block = f"""出题版本：超全学习版（{category_label}）——作为长期学习材料，题目数量由你决定，不设固定上限（本批先输出第 1 批约 {first_batch} 道；后续会按你说的 nextTopics 继续分批生成，直到覆盖完成）。不要为了控制总题数提前结束，也不要为了凑数出重复题或低价值八股。
学习范围：围绕岗位 JD、简历、联网资料与题库参考，尽量完整覆盖核心能力、常见场景、易错边界和项目追问。"""
        timeline_rule = (
            "timeline 用学习阶段表示：phases 按由浅入深排列 3–5 个阶段（顺序与 coveragePlan 一致），minutes 填建议学习时长即可，不要求合计等于某个固定分钟数；"
            f"questions 本次只输出第 1 批约 {first_batch} 道，并给出 coveragePlan（按出题顺序排列的 8–15 个互不重叠学习模块，每项写成「模块名（难度：基础/进阶/高级）」，整体覆盖基础概念→工程实现→项目深挖→场景排障→系统设计/架构取舍→评测/成本/安全→行为面，模块间按依赖递进、不要随机排序）、coveredTopics（按本批实际出题顺序列 2–4 个主题短词）和 nextTopics（按下一批优先出题顺序列 2–5 个模块：优先尚未覆盖的路线模块，或本批刚展开、下一批要继续深挖的模块下一层；第一项必须紧接本批最后一题的深度或逻辑；不要退回已完成的基础模块）；done 先填 false。"
        )
        template_extra = """,
  "coveragePlan": ["按出题顺序排列的 8–15 个学习模块，每项写「模块名（难度：基础/进阶/高级）」"],
  "coveredTopics": ["第 1 批按出题顺序实际覆盖的 2–4 个主题短词"],
  "nextTopics": ["下一批按优先顺序继续的 2–5 个模块（优先未覆盖路线模块或本批展开主线的下一层；第一项紧接本批最后一题）"],
  "done": false"""
        full_rules = f"""
超全学习版额外要求：
- 题目要能当学习材料：每题 referenceAnswer 写到 180–320 字，讲清结论、机制、边界与面试口径；不要编造简历事实。
- 第一批只输出完整框架（title、candidateSummary、jobSummary、strategy、competencyWeights、timeline、resumeRisks、tips、closingQuestions）和第 1 批题目，不要一次输出全部题。
- 出题顺序不是分类罗列：先定 coveragePlan 路线，再按路线顺序出本批题；同一批内也按「基础→进阶→高级」和逻辑依赖推进，后一题承接前一题加深一层，不要把难题和简单题无序混排，也不要按题型随机拼盘。
- 必须输出 coveragePlan、coveredTopics、nextTopics、done 字段；后续批次会只续写 questions/coveredTopics/nextTopics/done，并带上已覆盖主题、全部已生成题干和上一题停点，从停点继续往深处出题并严格避重。
- 覆盖计划要完整：先规划 8–15 个学习模块，再按 nextTopics 顺序逐批覆盖；核心模块和重点场景没有覆盖完时 done 必须为 false，不要用 48/50 题当作条数上限。
- 题型要混合，避免连续多题同一问法；题干控制在 60–80 字（最多不超过 90 字），只问一个主问题，多个小问拆成 followUps（数量按难度 2–6 条灵活决定），不要把多个大问题塞进一道题。
- 追问也要递进：followUps 2–6 条，概念题 2–3 条、项目/场景/架构题 4–6 条；每条只问一个独立追问，并沿主线继续加深（边界/原理→实现/取舍→指标/验证→失败/降级→复盘），不要机械固定 2 条或重复主问。
- JSON 字符串值内禁止出现未转义的英文双引号（"），需要引用时用中文引号「」或“”；不要输出尾随逗号。"""
        intro = (
            "你是一名严格但务实的技术面试官兼学习导师。请基于「目标岗位 JD + 候选人简历 + 联网检索资料 + 个人题库参考」，"
            "设计一套超全学习版题库：不按面试时长硬性限制题数，由你决定覆盖范围与总量，作为长期复习材料。"
        )
    else:
        quantity_block = f"""面试时长：{duration_minutes} 分钟
题目数量：必须正好 {target_question_count} 道题（时间已按每题含追问估算，不要增减）"""
        timeline_rule = f"timeline 的 phases 分钟数合计必须正好等于 {duration_minutes} 分钟；questions 数量必须正好是 {target_question_count} 道。"
        template_extra = ""
        full_rules = ""
        intro = "你是一名严格但务实的技术面试官。请基于「目标岗位 JD + 候选人简历 + 联网检索资料 + 个人题库参考」，设计一套可以直接照着面试的模拟面试计划。"
    return f"""{intro}

<target>
公司/团队/地址：{company or '未指定'}
岗位（原文）：{role}
{role_analysis_block}
薪资（原文）：{salary or '未指定'}
薪资口径：{salary_brief}
</target>

<job_description>
{jd_text}
</job_description>

<resume>
{resume_text}
</resume>

<web_search>
{sources_block}
</web_search>

<question_bank>
以下是从候选人自己的面试题库（同一应用内，共 {question_count()} 题）里按 JD / 简历 / 风格检索出的高匹配题，可优先复用或按岗位场景改写：
{bank_block}
</question_bank>

{quantity_block}
风格偏好：{style_names}
{style_rules}

{sequencing_block}

题干与追问写法：
{question_style_rules}

硬性要求：
1. 这是面试计划，不是选择题：questions 里全部是开放式问答、场景题、项目追问或手写编码题，禁止出现 A/B/C/D 选项或“判断题”。
2. 题目要对齐 JD 和简历：至少 1–2 道结合候选人简历里的具体项目追问；不要出和简历/JD 无关的纯八股。
2.1 优先使用 <question_bank> 里与 JD/简历匹配的个人题库题：复用或改写后，在 bankQuestionId 里填对应题库 id（如 "P2-..." / "B-..."）；如果题库里没有合适题或完全新写，bankQuestionId 留空，不要编造不存在的 id。尽量让至少一半题目来自个人题库。
2.2 把岗位判断落实到计划里：jobSummary 开头先说明这是单岗位、同义改写还是多岗位融合（融合岗要写清主岗、兼岗与权重）；competencyWeights 与题目要覆盖融合后的公共能力和各方向差异化能力，不能只按原始岗位名称字面出题。例如 AI 应用开发 + FDE 融合岗，既要考 LLM/RAG/Agent 工程，也要考需求拆解、现场部署与排障。
2.3 薪资写法只用于校准岗位级别与回答深度：保持用户原文口径（月薪/年薪/×薪/面议），不要改成别的区间，也不要在题目里写与用户填写冲突的薪资。
3. 每道题给出：question、type、difficulty、minutes、why（{why_rule}）、bankQuestionId、assess（3–5 个考察点）、{follow_rule}、referenceAnswer（可直接照读的完整参考答案，{answer_rule}）、answerOutline（{outline_rule}）。若复用个人题库，参考答案要吸收题库答案摘要并按本候选人改写，不能只给一句空话。
4. {timeline_rule}
5. 不要编造候选人没写过的经历；简历里没证据的点要放进 resumeRisks。
6. type 只能用：{allowed_types}。
6.1 {handwrite_rule}{full_rules}
7. 只输出一个 JSON 对象，不要 Markdown 代码围栏，不要额外解释。字段模板：
{compact_rules}{{
  "title": "面试计划标题",
  "candidateSummary": "候选人画像 2–3 句",
  "jobSummary": "岗位画像 2–3 句",
  "strategy": "整场面试策略：重点考什么、哪些地方要深挖、节奏如何",
  "competencyWeights": [{{"name": "能力维度", "weight": 30, "reason": "为什么占这么多"}}],
  "timeline": [{{"phase": "阶段名", "minutes": 5, "goal": "阶段目标", "questionCount": 1}}],
  "questions": [
    {{"question": "题目", "type": "project", "difficulty": "中档", "minutes": 6, "why": "为什么问", "bankQuestionId": "P2-xxx 或空字符串", "assess": ["考察点"], "followUps": ["追问"], "referenceAnswer": "可直接照读的参考答案", "answerOutline": ["回答要点"]}}
  ],
  "resumeRisks": ["简历风险点/待核实点"],
  "tips": ["面试准备建议"],
  "closingQuestions": ["建议候选人反问的问题"]{template_extra}
}}"""


def _local_stream_text(
    model: Any,
    prompt: str,
    on_delta: Callable[[str], None] | None = None,
) -> str:
    """本地通道统一走流式：首 token 就建立长连接，避免 Strata 非流式约 300s 断流返回 502。

    on_delta 收到的是增量片段（不是累计全文），回调异常只记日志，不能影响生成。
    """
    parts: list[str] = []
    finish_reason = ""

    def _emit(piece: str) -> None:
        if on_delta is None:
            return
        try:
            on_delta(piece)
        except Exception:  # noqa: BLE001 —— 进度上报失败不影响主生成
            logger.warning("面试计划流式进度回调失败", exc_info=True)

    for chunk in model.stream(prompt):
        finish = _message_finish_reason(chunk)
        if finish == "length":
            finish_reason = "length"
        piece = _content_to_text(getattr(chunk, "content", ""))
        if not piece:
            continue
        parts.append(piece)
        _emit(piece)
    text = "".join(parts)
    if finish_reason == "length":
        raise InterviewPlanError(
            f"local 模型输出达到 token 上限被截断（finish_reason=length，字符数 {len(text)}）"
        )
    return text


def _invoke_jd(
    provider: str,
    prompt: str,
    *,
    model_override: str | None = None,
    on_delta: Callable[[str], None] | None = None,
) -> tuple[str, str]:
    config = (
        resolve_config(provider, 0.35, model_override=model_override)
        if model_override
        else resolve_config(provider, 0.35)
    )
    if not config.base_url or not config.api_key:
        raise InterviewPlanError(f"{provider} 通道没有配置")
    timeout_s = LOCAL_JD_TIMEOUT_S if provider == "local" else 60
    # 注意：LangChain 1.x 里如果构造时显式 streaming=False，
    # model.stream() 会直接退化回 invoke（仍是非流式）；本地通道必须显式 streaming=True。
    model = build_chat_model(  # type: ignore[arg-type]
        provider,
        temperature=0.35,
        max_tokens=1800,
        timeout_s=timeout_s,
        streaming=provider == "local",
        model=model_override,
    )
    final_prompt = prompt
    suffix = provider_prompt_suffix(provider)
    if suffix:
        final_prompt = f"{prompt}\n\n## 当前通道补充要求\n{suffix}"
    if provider == "local":
        text = _local_stream_text(model, final_prompt, on_delta)
    else:
        message = model.invoke(final_prompt)
        text = _content_to_text(getattr(message, "content", ""))
    if not text.strip():
        raise InterviewPlanError(f"{provider} 通道返回空内容")
    cleaned = _strip_fence(text)
    try:
        parsed = parse_json_object(cleaned)
        jd = _clean_str(_pick(parsed, "jd", "content", "text"), 6000)
    except InterviewPlanError:
        jd = _clean_str(cleaned, 6000)
    if len(jd) < 40:
        raise InterviewPlanError("模型生成的 JD 过短，请重试")
    return jd, config.model


def _notify_progress(progress: Callable[[str], None] | None, stage: str) -> None:
    """给后台任务的阶段回调：todo/上报失败都不能影响生成本身。"""
    if progress is None:
        return
    try:
        progress(stage)
    except Exception:  # noqa: BLE001
        logger.warning("面试计划进度回调失败 stage=%s", stage, exc_info=True)


def generate_jd(
    *,
    company: str = "",
    role: str,
    salary: str = "",
    extra: str = "",
    llm_provider: str | None = None,
    llm_model: str | None = None,
    progress: Callable[[str], None] | None = None,
    on_delta: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    provider_mode = normalize_llm_provider(llm_provider)
    model_override = normalize_llm_model(llm_model)
    effective_model = model_override if provider_mode in ("local", "external") else ""
    role = _clean_str(role, 80)
    salary = _clean_str(salary, 40)
    if len(role) < 2:
        raise InterviewPlanError("请先填写目标岗位名称")
    _notify_progress(progress, "web_search")
    web_result = search_for_job(company, role, salary)
    prompt = _jd_prompt(
        _clean_str(company, 80),
        role,
        salary,
        _clean_str(extra, 500),
        format_sources_block(web_result.get("sources") or []),
    )
    _notify_progress(progress, "generating")
    started = time.perf_counter()
    errors: list[str] = []
    for provider in provider_order(provider_mode):
        try:
            jd_kwargs: dict[str, Any] = {"on_delta": on_delta}
            if effective_model:
                jd_kwargs["model_override"] = effective_model
            jd, model_name = call_with_retry(
                lambda: _invoke_jd(provider, prompt, **jd_kwargs),
                provider=provider,
                model=f"interview-plan-jd:{provider}",
                max_attempts=1 if provider == "local" else None,
                budget_s=LOCAL_JD_BUDGET_S if provider == "local" else None,
            )
            jd = ensure_requested_salary(jd, salary)
            return {
                "jd": jd,
                "sources": public_sources(web_result.get("sources") or []),
                "webSearch": {
                    "used": bool(web_result.get("ok") and web_result.get("sources")),
                    "provider": str(web_result.get("provider") or ""),
                    "queries": web_result.get("queries") or [],
                    "sourceCount": len(web_result.get("sources") or []),
                    "error": str(web_result.get("error") or ""),
                },
                "provider": provider,
                "model": model_name,
                "latencyMs": int((time.perf_counter() - started) * 1000),
            }
        except Exception as exc:  # noqa: BLE001 —— 单通道失败按策略继续兜底
            errors.append(f"{provider}: {exc}")
            logger.warning("面试 JD 生成失败 provider=%s: %s", provider, exc)
    if provider_mode == "auto":
        raise InterviewPlanError("JD 生成服务暂时不可用：" + "；".join(errors[-2:]))
    raise InterviewPlanError(
        f"指定使用{provider_display_label(provider_mode)}生成 JD 失败（不会切换到其他通道）："
        + "；".join(errors[-2:])
    )


def _plan_max_tokens(provider: str, target_question_count: int) -> int:
    """按目标题量估算面试计划的输出 token 上限。

    - 本地紧凑模式每题约 300–400 token，上限 12000；
    - 外部模型输出更啰嗦（实测 20 题约 11.7k tokens），固定 6400 会截断 JSON。
      外部单次预算按题量放宽到 16000；长计划另走分段生成，避免单次输出超模型上限。
    """
    count = max(0, int(target_question_count or 0))
    if provider == "local":
        return max(4600, min(12000, 1800 + count * 420))
    return max(8000, min(16000, 2200 + count * 540))


def _external_chunk_max_tokens(chunk_question_count: int) -> int:
    """外部模型分段生成时，每一段的输出预算（约 10 题 ≤ 7600 tokens）。"""
    count = max(0, int(chunk_question_count or 0))
    return max(5500, min(9000, 2000 + count * 560))


def _external_chunk_prompt(
    base_prompt: str,
    *,
    chunk_index: int,
    total_chunks: int,
    start: int,
    end: int,
    total_questions: int,
    prior_questions: list[str],
    covered_topics: list[str] | None = None,
) -> str:
    """给外部模型的分段提示：第一段出计划框架 + 前半题，后续段只续写题目并避让前半段主题。"""
    if total_chunks <= 1:
        return base_prompt
    count = max(0, end - start + 1)
    if chunk_index == 0:
        return f"""{base_prompt}

## 分段生成要求（第 1/{total_chunks} 段，优先于上文“题目数量”要求）
- 本次先输出完整计划框架（title、candidateSummary、jobSummary、strategy、competencyWeights、timeline、resumeRisks、tips、closingQuestions）和第 {start}–{end} 题，共 {count} 道题。
- questions 数组只放这 {count} 道题，不要一次写满 {total_questions} 道；剩余题目下一轮续写。
- 出题顺序与递进：按「基础概念 → 核心机制 → 工程实现 → 项目深挖 → 场景排障 → 系统设计/架构取舍 → 评测/成本/安全/综合复盘」由浅入深排题，结合 JD 权重与简历真实项目决定先后；同一段内后一题承接前一题加深一层，不要把难题和简单题无序混排，也不要按题型随机拼盘。
- 前半段主题分配：优先覆盖岗位最高频、最核心的主题，但不要把核心主题一次用尽；必须为后半段预留至少 2–3 个互补主题（例如系统设计、排障、项目取舍、评测或工程化），并让题型与难度在后半段有继续展开的空间；第 {start}–{end} 题应停在某条主线的中段深度，方便后一段接着往下挖，不要提前耗尽高级综合题。
- 在 JSON 顶层额外输出 "coveredTopics": ["前半段已覆盖的主题关键词，按出题顺序", "…"]（3–8 个短词），供后一阶段避让。
- 题干规则：每题 question 只问一个主问题，控制在 60–80 个字（硬上限 90 字）；多个小问拆到 followUps（数量按题目深度 2–6 条灵活决定，层层加深），不要堆进题干。
- timeline 仍按整场 {total_questions} 道题规划；只输出一个合法 JSON 对象，不要代码围栏。"""
    prior = "\n".join(f"- 第{i + 1}题：{text[:100]}" for i, text in enumerate(prior_questions))
    topics = "、".join(covered_topics[:16]) if covered_topics else ""
    return f"""{base_prompt}

## 分段生成要求（第 {chunk_index + 1}/{total_chunks} 段，优先于上文“题目数量”要求）
- 只输出一个 JSON 对象：{{"questions": [...]}}，包含整场面试的第 {start}–{end} 题，共 {count} 道题；不要再输出 title、timeline 等其它字段。
- 前半段已覆盖主题：{topics or '（未单独标注，请根据下面前半段题干自行归纳）'}
- 已生成题目：
{prior or '（无）'}
- 承接上一段（必须衔接）：本段从上一段最后一题停下的深度继续（第 {start - 1} 题 → 第 {start} 题）：优先沿同一主线再深挖一层，或在前置模块考完后进入下一个依赖模块；不要退回基础概念从头讲，也不要把后半段题目排成简单/困难随机乱序。
- **后半段避重约束（必须执行）**：
  1. 后半段避免重复前半段主题：不得再以已覆盖主题作为主考点，也不要只换措辞、换项目名或换公司名把前半段题目重出；同一主题若要继续深挖，必须换到更高考察层次（原理→实现→取舍→指标/验证→排障/架构），且 why 写清承接哪一题。
  2. 优先覆盖前半段没有考到的能力维度、场景、题型和难度层次（例如前半段以概念与常规场景为主，后半段转向排障、系统设计、项目取舍或综合方案），整体按由浅入深和逻辑依赖排序。
  3. 如果确实要提到已覆盖主题，只能把它当作新题的背景约束，核心考点必须落在新主题上。
  4. 同一段内也不要连续出同主题题；题目之间要保持考点互补，并逐题加深而不是重复。
- 题干规则：每题 question 只问一个主问题，控制在 60–80 个字（硬上限 90 字）；多个小问拆到 followUps（数量按题目深度 2–6 条灵活决定，层层加深），不要堆进题干。
- 每道题字段完整，只输出合法 JSON，不要代码围栏和解释。"""


def _message_finish_reason(message: Any) -> str:
    meta = getattr(message, "response_metadata", {}) or {}
    return str(meta.get("finish_reason") or meta.get("finishReason") or "").strip().lower()


def _message_output_tokens(message: Any) -> int:
    usage = getattr(message, "usage_metadata", {}) or {}
    try:
        return int(usage.get("output_tokens") or 0)
    except (TypeError, ValueError):
        return 0


def _external_invoke_json(model: Any, prompt: str, *, label: str) -> dict[str, Any]:
    """调用外部模型并解析 JSON；明确区分“截断”和普通格式错误，方便日志排查。"""
    message = model.invoke(prompt)
    text = _content_to_text(getattr(message, "content", ""))
    finish = _message_finish_reason(message)
    if not text.strip():
        raise InterviewPlanError(f"external 通道返回空内容（{label}）")
    try:
        parsed = parse_json_object(text)
    except InterviewPlanError as exc:
        output_tokens = _message_output_tokens(message)
        if finish == "length":
            raise InterviewPlanError(
                f"external 模型输出达到 token 上限被截断（{label}，finish_reason=length，"
                f"字符数 {len(text)}，output_tokens={output_tokens}）"
            ) from exc
        raise InterviewPlanError(
            f"{exc}（{label}，finish_reason={finish or 'unknown'}，字符数 {len(text)}，output_tokens={output_tokens}）"
        ) from exc
    logger.info(
        "外部模型面试计划 %s 解析成功: finish=%s chars=%d output_tokens=%d",
        label,
        finish or "unknown",
        len(text),
        _message_output_tokens(message),
    )
    return parsed


def _split_external_ranges(target_question_count: int) -> list[tuple[int, int]]:
    total = max(1, int(target_question_count or 1))
    first = (total + 1) // 2
    return [(1, first), (first + 1, total)]


def _invoke_external_plan_chunked(
    *,
    base_prompt: str,
    final_prompt_suffix: str,
    ranges: list[tuple[int, int]],
    total_questions: int,
    model_override: str | None,
) -> tuple[dict[str, Any], str]:
    config = (
        resolve_config("external", 0.4, model_override=model_override)
        if model_override
        else resolve_config("external", 0.4)
    )
    if not config.base_url or not config.api_key:
        raise InterviewPlanError("external 通道没有配置")
    merged: dict[str, Any] = {}
    collected: list[Any] = []
    prior_questions: list[str] = []
    covered_topics: list[str] = []
    total_chunks = len(ranges)
    for index, (start, end) in enumerate(ranges):
        chunk_count = end - start + 1
        chunk_prompt = _external_chunk_prompt(
            base_prompt,
            chunk_index=index,
            total_chunks=total_chunks,
            start=start,
            end=end,
            total_questions=total_questions,
            prior_questions=prior_questions,
            covered_topics=covered_topics,
        )
        if final_prompt_suffix:
            chunk_prompt = f"{chunk_prompt}\n\n## 当前通道补充要求\n{final_prompt_suffix}"
        chunk_model = build_chat_model(  # type: ignore[arg-type]
            "external",
            temperature=0.4,
            max_tokens=_external_chunk_max_tokens(chunk_count),
            timeout_s=EXTERNAL_PLAN_TIMEOUT_S,
            streaming=False,
            model=model_override,
        )
        parsed = _external_invoke_json(chunk_model, chunk_prompt, label=f"分段 {index + 1}/{total_chunks}")
        raw_questions = parsed.get("questions")
        if isinstance(raw_questions, dict):
            raw_questions = [raw_questions]
        if not isinstance(raw_questions, list) or not raw_questions:
            raise InterviewPlanError(f"外部模型第 {index + 1}/{total_chunks} 段没有生成面试题")
        raw_topics = parsed.get("coveredTopics") or parsed.get("covered_topics") or []
        if isinstance(raw_topics, str):
            raw_topics = [raw_topics]
        if isinstance(raw_topics, list):
            for topic in raw_topics:
                text_topic = _clean_str(topic, 40)
                if text_topic and text_topic not in covered_topics:
                    covered_topics.append(text_topic)
            covered_topics = covered_topics[:16]
        if index == 0:
            merged = {
                key: value
                for key, value in parsed.items()
                if key not in {"questions", "coveredTopics", "covered_topics"}
            }
        collected.extend(raw_questions)
        for item in raw_questions:
            if isinstance(item, dict):
                title = str(item.get("question") or item.get("title") or item.get("prompt") or "").strip()
            else:
                title = str(item or "").strip()
            if title:
                prior_questions.append(title)
    merged["questions"] = collected
    return merged, config.model


def _full_question_stem(item: Any) -> str:
    if isinstance(item, dict):
        return str(item.get("question") or item.get("title") or item.get("prompt") or "").strip()
    return str(item or "").strip()


def _full_continuation_prompt(
    *,
    chunk_index: int,
    prior_questions: list[str],
    coverage_plan: list[str],
    next_topics: list[str],
    batch_size: int,
    covered_topics: list[str] | None = None,
) -> str:
    """超全学习版续写提示：带路线顺序、停点、已覆盖主题和全部题干，从停点继续加深并避重。"""
    prior = "\n".join(
        f"- 第{i + 1}题：{text[:100]}" for i, text in enumerate(prior_questions)
    )
    planned = "\n".join(f"{i + 1}. {item}" for i, item in enumerate(coverage_plan[:16])) or "（按上一批内容继续）"
    covered = "\n".join(f"{i + 1}. {topic}" for i, topic in enumerate((covered_topics or [])[:32])) or "（见已生成题目，按题干判断）"
    pending = "\n".join(f"{i + 1}. {topic}" for i, topic in enumerate(next_topics[:12])) or "（由你判断还有哪些高价值空白）"
    last_stem = prior_questions[-1][:140] if prior_questions else "（无）"
    next_number = len(prior_questions) + 1
    return f"""你正在续写同一套「超全学习版」技术面试学习题库（第 {chunk_index + 1} 批；已累计 {len(prior_questions)} 道题）。

## 出题路线图（coveragePlan，按顺序由浅入深；已出过的模块按顺序跳过）
{planned}

## 已经覆盖的主题（按已出题顺序，不得重复作为主考点）
{covered}

## 下一批优先补的模块（nextTopics，按顺序）
{pending}

## 上一批停点（必须从这里继续）
上一批最后一题（第 {len(prior_questions)} 题）：{last_stem}
- 本批第 {next_number} 题必须承接它的逻辑与深度：沿同一主线再深挖一层（原理→实现→取舍→指标/验证→失败/降级→复盘迁移），或进入 coveragePlan 中紧随其后的依赖模块；禁止退回简单概念从头讲，也不要另起一个毫不相干的新起点。
- 若之前因时间或批次打断了某条主线，优先补齐它的下一层，再推进尚未覆盖的模块。

## 已生成题目（全部列出，绝对不能重复，也不要只换措辞重出）
{prior or '（无）'}

## 续写要求
1. 只输出一个 JSON 对象：{{"questions": [...], "coveredTopics": [...], "nextTopics": [...], "done": false}}，不要代码围栏和解释；顶层必须同时包含这四个字段，尤其是 done 布尔字段不能省略。
2. 本批生成约 {batch_size} 道新题，按 coveragePlan 与 nextTopics 的顺序继续出题；同一批内也按「基础→进阶→高级」和逻辑依赖排列，后一题承接前一题加深一层，不要随机跳题或把难题/简单题无序混排；同一批里也不要有两道题考同一主题。
3. **主题避重（必须执行）**：已生成的题目和已覆盖模块都不能换个措辞、换个项目名或换案例重出；已覆盖主题只能作为新题的背景约束：不同模块的新题，主考点必须落在尚未覆盖的新主题上；同一主线若要继续，只能按第 4 条提升到更高的考察层次。
4. **一道一道加深挖（不是重复）**：同一主考点只有在提升考察层次时才能继续出现——按「概念/原理 → 实现细节 → 权衡取舍 → 指标验证 → 失败排障 → 复盘迁移」逐层加深，并在 why 里写清承接第几题、加深的是哪一层；如果新题与已有题「主考点 + 核心答题框架」相同，即使换了公司/项目名也算重复，必须跳过。整批按由浅入深排序，不要出一道高级题又退回一道基础题。
5. 覆盖判断：如果 coveragePlan 的核心模块和重点场景已经覆盖完整、没有足够高价值的新题，就返回 "questions": []、显式 "done": true，并把 nextTopics 留空；否则显式输出 "done": false，在 coveredTopics 按本批出题顺序写实际覆盖的 2–4 个主题短词，在 nextTopics 按下一批优先顺序写 2–5 个模块（优先尚未覆盖的路线模块，或本批刚展开、下一批要继续深挖的模块下一层；第一项必须紧接本批最后一题的深度或逻辑；不要退回已完成的基础模块）。不要因为已经出了较多题就提前 done。
6. 每道题字段与第一批一致且完整：question、type、difficulty、minutes、why、bankQuestionId、assess、followUps、referenceAnswer、answerOutline。
7. 题目要当成长期学习材料写：question 只问一个主问题，控制在 60–80 字（最多不超过 90 字），多个小问拆到 followUps（2–6 条，按题目深度灵活决定：概念题 2–3 条，项目/场景/架构题 4–6 条；不机械固定 2 条），不要把多个问题堆进题干；每条追问只问一个独立追问、不超过 26 字，并沿主线层层加深（澄清边界/原理→实现与取舍→指标/验证→失败/降级→复盘迁移），不要重复主问或彼此重复；referenceAnswer 180–320 字，讲清结论、机制、边界和面试口径。
8. JSON 字符串值内禁止出现未转义的英文双引号（"），需要引用时用中文引号「」或“”；不要尾随逗号，必须闭合所有括号。"""


def _emit_full_plan_event(
    on_event: Callable[[str, str, dict[str, Any]], None] | None,
    event: str,
    message: str,
    detail: dict[str, Any],
) -> None:
    """把分批进度写进任务日志；事件回调失败不影响主生成。"""
    if on_event is None:
        return
    try:
        on_event(event, message, detail)
    except Exception:  # noqa: BLE001
        logger.warning("超全学习版事件回调失败", exc_info=True)


def _invoke_full_plan(
    provider: str,
    first_prompt: str,
    *,
    final_prompt_suffix: str,
    model_override: str | None,
    compact: bool,
    on_delta: Callable[[str], None] | None = None,
    on_event: Callable[[str, str, dict[str, Any]], None] | None = None,
    time_budget_s: float | None = None,
) -> tuple[dict[str, Any], str]:
    """超全学习版：第一批出框架 + 题目，后续按模型给出的 nextTopics 分段续写直到 done。"""
    config = (
        resolve_config(provider, 0.4, model_override=model_override)
        if model_override
        else resolve_config(provider, 0.4)
    )
    if not config.base_url or not config.api_key:
        raise InterviewPlanError(f"{provider} 通道没有配置")
    max_batches = FULL_PLAN_MAX_BATCHES_LOCAL if provider == "local" else FULL_PLAN_MAX_BATCHES_EXTERNAL
    batch_size = FULL_PLAN_BATCH_SIZE
    merged: dict[str, Any] = {}
    collected: list[Any] = []
    prior_questions: list[str] = []
    coverage_plan: list[str] = []
    covered_topics: list[str] = []
    next_topics: list[str] = []
    batches_done = 0
    stop_reason = "batch_cap"
    started = time.monotonic()
    deadline = started + time_budget_s if time_budget_s and time_budget_s > 0 else None

    for index in range(max_batches):
        if len(collected) >= FULL_PLAN_MAX_QUESTIONS:
            stop_reason = "question_cap"
            break
        if index > 0 and deadline is not None and deadline - time.monotonic() < FULL_PLAN_MIN_REMAINING_SECONDS:
            stop_reason = "time_budget"
            break
        remaining_capacity = max(1, FULL_PLAN_MAX_QUESTIONS - len(collected))
        request_batch_size = min(batch_size, remaining_capacity)
        pending_topics = list(next_topics)
        if index == 0:
            prompt = first_prompt
        else:
            prompt = _full_continuation_prompt(
                chunk_index=index,
                prior_questions=prior_questions,
                coverage_plan=coverage_plan,
                next_topics=next_topics,
                batch_size=request_batch_size,
                covered_topics=covered_topics,
            )
            if final_prompt_suffix:
                prompt = f"{prompt}\n\n## 当前通道补充要求\n{final_prompt_suffix}"

        parsed: dict[str, Any] | None = None
        batch_prompt = prompt
        for parse_attempt in range(2):
            try:
                if provider == "local":
                    timeout_s = LOCAL_PLAN_TIMEOUT_S
                    if deadline is not None:
                        remaining_s = max(FULL_PLAN_MIN_REMAINING_SECONDS, deadline - time.monotonic())
                        timeout_s = int(min(LOCAL_PLAN_TIMEOUT_S, remaining_s))
                    model = build_chat_model(  # type: ignore[arg-type]
                        "local",
                        temperature=0.4,
                        max_tokens=max(7000, min(12000, 2800 + request_batch_size * 720)),
                        timeout_s=timeout_s,
                        streaming=True,
                        model=model_override,
                    )
                    text = _local_stream_text(model, batch_prompt, on_delta)
                    if not text.strip():
                        raise InterviewPlanError("local 通道在超全学习版续写时返回空内容")
                    parsed = parse_json_object(text)
                else:
                    timeout_s = EXTERNAL_PLAN_TIMEOUT_S
                    if deadline is not None:
                        remaining_s = max(30.0, deadline - time.monotonic())
                        timeout_s = int(min(EXTERNAL_PLAN_TIMEOUT_S, remaining_s))
                    model = build_chat_model(  # type: ignore[arg-type]
                        "external",
                        temperature=0.4,
                        max_tokens=max(7000, min(11000, 2200 + request_batch_size * 640)),
                        timeout_s=timeout_s,
                        streaming=False,
                        model=model_override,
                    )
                    parsed = _external_invoke_json(model, batch_prompt, label=f"超全版第 {index + 1} 批")
                break
            except InterviewPlanError as exc:
                message = str(exc)
                retryable = any(token in message for token in ("JSON", "空内容", "截断"))
                if parse_attempt == 0 and retryable:
                    # 长任务里任何一批格式抖动都不应该把前面几十题全部丢掉：只重试当前批一次。
                    logger.warning("超全学习版第 %d 批解析失败，自动重试本批一次: %s", index + 1, exc)
                    if "截断" in message:
                        request_batch_size = max(4, request_batch_size // 2)
                    batch_prompt = (
                        f"{prompt}\n\n## 本批重试要求\n"
                        f"上一轮本批输出无法解析（{message[:160]}）。请重新完整输出本批 JSON："
                        "只输出一个 JSON 对象，字符串值内禁止未转义的英文双引号，需要引用时用中文引号「」或“”，"
                        f"不要截断，字段完整；本批约 {request_batch_size} 道题。"
                    )
                    continue
                raise
        if parsed is None:
            raise InterviewPlanError("超全学习版批次没有返回可解析的 JSON")

        raw_questions = parsed.get("questions")
        if isinstance(raw_questions, dict):
            raw_questions = [raw_questions]
        if not isinstance(raw_questions, list):
            raw_questions = []
        if index == 0:
            merged = {
                key: value
                for key, value in parsed.items()
                if key
                not in {
                    "questions",
                    "coveragePlan",
                    "coverage_plan",
                    "coveredTopics",
                    "covered_topics",
                    "nextTopics",
                    "next_topics",
                    "done",
                }
            }
            raw_coverage = parsed.get("coveragePlan") or parsed.get("coverage_plan") or []
            coverage_plan = [str(item).strip() for item in raw_coverage if str(item).strip()][:24]
            if not raw_questions:
                raise InterviewPlanError("超全学习版第 1 批没有生成面试题")
        collected.extend(raw_questions)
        collected = _dedupe_question_stems(collected)
        if len(collected) > FULL_PLAN_MAX_QUESTIONS:
            collected = collected[:FULL_PLAN_MAX_QUESTIONS]
        prior_questions = [_full_question_stem(item) for item in collected if _full_question_stem(item)]

        raw_covered = parsed.get("coveredTopics") or parsed.get("covered_topics") or []
        batch_covered = [str(item).strip() for item in raw_covered if str(item).strip()]
        if not batch_covered and raw_questions and pending_topics:
            # 模型漏写 coveredTopics 时，按本批要求它优先覆盖的 nextTopics 兜底记账。
            batch_covered = pending_topics[:4]
        added_covered = 0
        for topic in batch_covered[:8]:
            if topic not in covered_topics:
                covered_topics.append(topic)
                added_covered += 1
        covered_topics = covered_topics[:48]

        raw_next = parsed.get("nextTopics") or parsed.get("next_topics") or []
        next_topics = [str(item).strip() for item in raw_next if str(item).strip()][:20]
        done = bool(parsed.get("done"))
        batches_done += 1
        logger.info(
            "超全学习版第 %d/%d 批完成: 本批=%d 累计=%d 新增覆盖=%d nextTopics=%d done=%s",
            index + 1,
            max_batches,
            len(raw_questions),
            len(collected),
            added_covered,
            len(next_topics),
            done,
        )
        terminal_reason = ""
        if done:
            terminal_reason = "done"
        elif len(collected) >= FULL_PLAN_MAX_QUESTIONS:
            terminal_reason = "question_cap"
        elif not raw_questions and not next_topics:
            terminal_reason = "no_more_topics"
        elif index == max_batches - 1:
            terminal_reason = "batch_cap"
        if terminal_reason:
            stop_reason = terminal_reason
        detail = {
            "batch": index + 1,
            "maxBatches": max_batches,
            "batchQuestions": len(raw_questions),
            "totalQuestions": len(collected),
            "nextTopicCount": len(next_topics),
            "done": done,
            "stopReason": stop_reason,
        }
        if terminal_reason:
            reason_label = {
                "done": "模型判定覆盖完成",
                "question_cap": f"达到题量保护上限 {FULL_PLAN_MAX_QUESTIONS} 题",
                "no_more_topics": "没有下一批主题",
                "batch_cap": f"达到批数保护上限 {max_batches} 批",
                "time_budget": "达到时间预算",
            }.get(stop_reason, stop_reason)
            _emit_full_plan_event(
                on_event,
                "batch",
                f"超全学习版第 {index + 1} 批完成：本批 {len(raw_questions)} 题，累计 {len(collected)} 题（{reason_label}）",
                detail,
            )
            break
        _emit_full_plan_event(
            on_event,
            "batch",
            f"超全学习版第 {index + 1} 批完成：本批 {len(raw_questions)} 题，累计 {len(collected)} 题；下一批优先主题 {len(next_topics)} 个",
            detail,
        )

    if stop_reason == "time_budget" and batches_done > 0:
        _emit_full_plan_event(
            on_event,
            "batch",
            f"超全学习版达到时间预算：已保留 {batches_done} 批共 {len(collected)} 题",
            {"batch": batches_done, "maxBatches": max_batches, "totalQuestions": len(collected), "stopReason": stop_reason},
        )
    merged["questions"] = collected
    merged["fullBatchCount"] = batches_done
    merged["coveragePlan"] = coverage_plan
    merged["fullCoveredTopics"] = covered_topics
    merged["fullStopReason"] = stop_reason
    logger.info(
        "超全学习版分段完成: 批次=%d 题数=%d 停止原因=%s 用时=%.1fs",
        batches_done,
        len(collected),
        stop_reason,
        time.monotonic() - started,
    )
    return merged, config.model


def _invoke_plan(
    provider: str,
    prompt: str,
    *,
    model_override: str | None = None,
    target_question_count: int = 0,
    on_delta: Callable[[str], None] | None = None,
    plan_mode: str = PLAN_MODE_STANDARD,
    full_category: str = "",
    on_event: Callable[[str, str, dict[str, Any]], None] | None = None,
    time_budget_s: float | None = None,
) -> tuple[dict[str, Any], str]:
    config = (
        resolve_config(provider, 0.4, model_override=model_override)
        if model_override
        else resolve_config(provider, 0.4)
    )
    if not config.base_url or not config.api_key:
        raise InterviewPlanError(f"{provider} 通道没有配置")
    final_prompt = prompt
    suffix = provider_prompt_suffix(provider)
    if suffix:
        final_prompt = f"{prompt}\n\n## 当前通道补充要求\n{suffix}"

    if normalize_plan_mode(plan_mode) == PLAN_MODE_FULL:
        return _invoke_full_plan(
            provider,
            final_prompt,
            final_prompt_suffix=suffix,
            model_override=model_override,
            compact=provider == "local",
            on_delta=on_delta,
            on_event=on_event,
            time_budget_s=time_budget_s,
        )

    if provider == "local":
        max_tokens = _plan_max_tokens("local", target_question_count)
        # streaming=True 必须显式传：否则 ChatOpenAI 构造时带着 streaming=False，
        # BaseChatModel.stream() 会走 invoke 回退，282s 后照样被 Strata 502 掐断。
        model = build_chat_model(  # type: ignore[arg-type]
            "local",
            temperature=0.4,
            max_tokens=max_tokens,
            timeout_s=LOCAL_PLAN_TIMEOUT_S,
            streaming=True,
            model=model_override,
        )
        # 120 分钟约 20 题输出很长，非流式会卡在上游约 300s 的断流阈值；流式既保活又能回传预览。
        text = _local_stream_text(model, final_prompt, on_delta)
        if not text.strip():
            raise InterviewPlanError("local 通道返回空内容")
        return parse_json_object(text), config.model

    target = max(0, int(target_question_count or 0))
    # 外部模型：题目多时一次生成整份 JSON 很容易超输出上限，分两段生成并在代码层合并。
    if target > EXTERNAL_SEGMENT_THRESHOLD:
        ranges = _split_external_ranges(target)
        return _invoke_external_plan_chunked(
            base_prompt=prompt,
            final_prompt_suffix=suffix,
            ranges=ranges,
            total_questions=target,
            model_override=model_override,
        )

    max_tokens = _plan_max_tokens("external", target)
    model = build_chat_model(  # type: ignore[arg-type]
        "external",
        temperature=0.4,
        max_tokens=max_tokens,
        timeout_s=EXTERNAL_PLAN_TIMEOUT_S,
        streaming=False,
        model=model_override,
    )
    try:
        parsed = _external_invoke_json(model, final_prompt, label="单次")
        return parsed, config.model
    except InterviewPlanError as exc:
        # 题量估算偏少或模型格外啰嗦导致截断时，不直接判死：自动改走分段再试一次。
        if "截断" in str(exc) and target > 4:
            logger.warning("外部模型单次输出被截断，自动改走分段生成: %s", exc)
            ranges = _split_external_ranges(target)
            return _invoke_external_plan_chunked(
                base_prompt=prompt,
                final_prompt_suffix=suffix,
                ranges=ranges,
                total_questions=target,
                model_override=model_override,
            )
        raise


def generate_plan(
    *,
    company: str = "",
    role: str,
    salary: str = "",
    jd: str,
    resume: str,
    duration_minutes: int = 60,
    styles: list[str] | None = None,
    llm_provider: str | None = None,
    llm_model: str | None = None,
    plan_mode: str | None = PLAN_MODE_STANDARD,
    full_category: str | None = "",
    progress: Callable[[str], None] | None = None,
    on_delta: Callable[[str], None] | None = None,
    on_event: Callable[[str, str, dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    provider_mode = normalize_llm_provider(llm_provider)
    model_override = normalize_llm_model(llm_model)
    effective_model = model_override if provider_mode in ("local", "external") else ""
    mode = normalize_plan_mode(plan_mode)
    category = normalize_full_category(full_category) if mode == PLAN_MODE_FULL else ""
    role = _clean_str(role, 80)
    jd = _clean_str(jd, MAX_JD_CHARS)
    resume = _clean_str(resume, MAX_RESUME_CHARS)
    if len(role) < 2:
        raise InterviewPlanError("请先填写目标岗位名称")
    if len(jd) < 20:
        raise InterviewPlanError("请先填写或生成岗位 JD")
    if len(resume) < 20:
        raise InterviewPlanError("请先填写你的简历")
    duration = max(20, min(180, int(duration_minutes or 60)))
    keys = normalize_styles(styles)
    # 标准版按时长估算题数；超全学习版不设目标题数，由 LLM 在多批续写里决定总量。
    target_question_count = 0 if mode == PLAN_MODE_FULL else estimate_question_count(duration, keys)

    # 第一阶段：先联网检索岗位资料（百炼 WebSearch MCP）
    _notify_progress(progress, "web_search")
    web_result = search_for_job(company, role, salary)
    # 同时从本应用的个人题库里检索高匹配题，作为参考题源（同源功能联动）。
    _notify_progress(progress, "bank")
    try:
        bank_refs = select_plan_bank_references(
            jd=jd,
            resume=resume,
            role=role,
            styles=keys,
            limit=10 if mode == PLAN_MODE_FULL else 6,
        )
    except Exception as exc:  # noqa: BLE001 —— 题库读取失败不应拖垮计划生成
        logger.warning("个人题库参考检索失败: %s", exc)
        bank_refs = []
    started = time.perf_counter()
    errors: list[str] = []
    _notify_progress(progress, "generating")
    for provider in provider_order(provider_mode):
        compact = provider == "local"
        prompt = _plan_prompt(
            company=_clean_str(company, 80),
            role=role,
            salary=_clean_str(salary, 40),
            jd=jd,
            resume=resume,
            duration_minutes=duration,
            target_question_count=target_question_count,
            styles=keys,
            sources_block=format_sources_block(
                (web_result.get("sources") or [])[:4 if compact else 8],
                max_chars=1500 if compact else 4200,
            ),
            bank_refs=bank_refs[:4] if compact else bank_refs,
            compact=compact,
            plan_mode=mode,
            full_category=category,
        )
        try:
            plan_kwargs: dict[str, Any] = {
                "target_question_count": target_question_count,
                "on_delta": on_delta,
                "plan_mode": mode,
                "full_category": category,
            }
            if mode == PLAN_MODE_FULL:
                plan_kwargs["on_event"] = on_event
                plan_kwargs["time_budget_s"] = (
                    FULL_PLAN_LOCAL_BUDGET_S if provider == "local" else FULL_PLAN_EXTERNAL_BUDGET_S
                )
            if effective_model:
                plan_kwargs["model_override"] = effective_model
            local_budget = FULL_PLAN_LOCAL_BUDGET_S if mode == PLAN_MODE_FULL else LOCAL_PLAN_BUDGET_S
            raw_plan, model_name = call_with_retry(
                lambda: _invoke_plan(provider, prompt, **plan_kwargs),
                provider=provider,
                model=f"interview-plan:{provider}",
                max_attempts=1 if provider == "local" else None,
                budget_s=local_budget if provider == "local" else None,
            )
            plan = normalize_plan(
                raw_plan,
                company=company,
                role=role,
                salary=salary,
                duration_minutes=duration,
                styles=keys,
                target_question_count=target_question_count,
                web_result=web_result,
                bank_refs=bank_refs,
                plan_mode=mode,
                full_category=category,
            )
            plan.update(
                {
                    "provider": provider,
                    "model": model_name,
                    "latencyMs": int((time.perf_counter() - started) * 1000),
                }
            )
            return plan
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{provider}: {exc}")
            logger.warning("面试计划生成失败 provider=%s: %s", provider, exc)
    if provider_mode == "auto":
        raise InterviewPlanError("面试计划生成服务暂时不可用：" + "；".join(errors[-2:]))
    raise InterviewPlanError(
        f"指定使用{provider_display_label(provider_mode)}生成面试计划失败（不会切换到其他通道）："
        + "；".join(errors[-2:])
    )