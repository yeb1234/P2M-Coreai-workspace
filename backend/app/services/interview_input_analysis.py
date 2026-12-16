"""面试计划表单输入解析：岗位多方向融合 / 别名改写判断，以及薪资多写法折算。

只做确定性的文本解析，不调用模型：
- 岗位：识别「A 或者 B」「A/B」「A + B」「主岗兼岗」等多岗位写法，先把同义
  改写与常见缩写归一到岗位族，再决定是单岗位还是融合岗，避免把「AI Agent 开发」
  这类同义叫法误拆成多个岗位。
- 薪资：把 K / 万 / W、月薪 / 年薪 / 日薪 / 时薪、×13–16 薪、以上 / 起 / 面议
  等写法统一折算成月薪 K 口径，用于校准岗位级别；用户原文始终原样保留。
"""

from __future__ import annotations

import re
from typing import Any

# 岗位分隔符：只处理顶层文本，括号里的「Python 或 Go」不作为岗位拆分依据。
_ROLE_SEP_PATTERN = re.compile(
    r"\s*(?:或者|或是|以及|或|和|及|兼|/|／|\||｜|\+|＋|&|＆|、)\s*"
)
_BRACKET_PAIRS = {"（": "）", "(": ")", "【": "】", "[": "]", "「": "」", "《": "》"}
_BRACKET_CLOSE = set(_BRACKET_PAIRS.values())

# 纯技术栈缩写不作为独立岗位方向（如「AI/ML 工程师」不应拆成 AI + ML 工程师）。
_STACK_ONLY_TOKENS = {"ai", "ml", "llm", "nlp", "cv", "rag", "agent"}

# 岗位族：顺序即优先级，先匹配到先归类；词表均为小写无空格写法。
_ROLE_ARCHETYPES: list[tuple[str, tuple[str, ...]]] = [
    ("FDE（Forward Deployed Engineer，交付/驻场全栈）", (
        "fde", "forwarddeployed", "forwarddeployedengineer", "交付工程师", "驻场工程师",
        "现场工程师", "前线部署", "现场交付", "实施工程师", "售前交付",
    )),
    ("AI 应用 / Agent 开发", (
        "ai应用", "ai应用开发", "aiagent", "agent开发", "agent工程师", "智能体开发",
        "大模型应用", "大模型应用开发", "llm应用", "llm应用开发", "生成式ai应用",
        "ai开发", "ai工程师", "ai应用工程师", "aiapplication", "aiapp",
    )),
    ("全栈开发", ("全栈", "fullstack", "full-stack")),
    ("后端开发", ("后端", "服务端", "backend", "back-end")),
    ("前端开发", ("前端", "web前端", "frontend", "front-end")),
    ("算法 / 模型工程", (
        "算法", "模型训练", "模型微调", "大模型算法", "机器学习", "machinelearning",
        "mlengineer", "算法工程师", "llm算法", "nlp算法", "cv算法",
    )),
    ("数据工程 / 分析", ("数据工程", "数据分析", "数据开发", "dataengineer", "dataanalyst", "bi工程")),
    ("测试 / 质量保障", ("测试工程师", "软件测试", "测试开发", "qa", "质量保障", "sdet")),
    ("运维 / DevOps", ("运维", "devops", "sre", "基础设施", "平台运维", "云原生")),
    ("解决方案 / 交付", ("解决方案", "售前", "solutionarchitect", "交付经理", "项目管理")),
    ("产品经理", ("产品经理", "productmanager", "产品设计")),
    ("嵌入式 / 硬件", ("嵌入式", "单片机", "固件", "firmware", "硬件工程师", "嵌入式工程师")),
]

_ROLE_ALIAS_NOTE = (
    "同义改写先归一：AI 应用开发 / AI Agent 开发 / LLM 应用开发 / 大模型应用开发属于同一岗位族；"
    "FDE = Forward Deployed Engineer（交付/驻场全栈，重客户现场交付、需求拆解、部署排障）；"
    "岗位简称、英文缩写、同义称呼不是多个岗位，只有真正不同方向并列时才按多岗位融合处理。"
)


def _clean_text(value: Any, limit: int = 80) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip())[:limit]


def _compact_role(value: str) -> str:
    return re.sub(r"[\s·•_\-]+", "", value).lower()


def _split_role_top_level(raw: str) -> list[str]:
    """只在括号外拆分岗位方向，保留「（Python 或 Go）」这类括号内说明。"""
    parts: list[str] = []
    buf: list[str] = []
    stack: list[str] = []
    index = 0
    length = len(raw)
    while index < length:
        char = raw[index]
        if char in _BRACKET_PAIRS:
            stack.append(_BRACKET_PAIRS[char])
            buf.append(char)
            index += 1
            continue
        if char in _BRACKET_CLOSE and stack:
            if char == stack[-1]:
                stack.pop()
            buf.append(char)
            index += 1
            continue
        if not stack:
            match = _ROLE_SEP_PATTERN.match(raw, index)
            if match:
                piece = "".join(buf).strip()
                if piece:
                    parts.append(piece)
                buf = []
                index = match.end()
                continue
        buf.append(char)
        index += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _strip_brackets(value: str) -> str:
    return re.sub(r"[（(【\[「《][^）)】\]」》]*[）)】\]」》]", "", value).strip()


def _canonical_role(part: str) -> str:
    compact = _compact_role(_strip_brackets(part) or part)
    for label, keywords in _ROLE_ARCHETYPES:
        for keyword in keywords:
            key = _compact_role(keyword)
            if key and key in compact:
                return label
    return _clean_text(part, 40)


def analyze_role(role: str) -> dict[str, Any]:
    """判断岗位输入是单岗位、同义改写还是多岗位融合。

    返回字段保持稳定，供 prompt、联网检索和页面提示共用：
    raw / components / canonicalRoles / isMultiRole / primaryRole / secondaryRoles /
    summary / guidance。
    """
    raw = _clean_text(role, 80)
    raw_parts = _split_role_top_level(raw) if raw else []

    components: list[str] = []
    seen_compact: set[str] = set()
    for part in raw_parts:
        cleaned = _clean_text(part, 40).strip("、,，;；:：")
        if not cleaned:
            continue
        compact = _compact_role(cleaned)
        # 单独的技术栈缩写（AI / ML）不视为岗位方向；但如果整段只有它则仍保留。
        if compact in _STACK_ONLY_TOKENS and len(raw_parts) > 1:
            continue
        if compact and compact not in seen_compact:
            seen_compact.add(compact)
            components.append(cleaned)

    if not components and raw:
        components = [raw]
    is_multi_role = len(components) > 1

    canonical_roles: list[str] = []
    for part in components:
        label = _canonical_role(part)
        if label and label not in canonical_roles:
            canonical_roles.append(label)

    primary = components[0] if components else raw
    secondary = components[1:] if is_multi_role else []
    if is_multi_role:
        roles_text = " + ".join(components)
        canonical_text = " + ".join(canonical_roles) if canonical_roles else roles_text
        summary = f"多岗位融合（{len(components)} 个方向）：主岗「{primary}」，兼岗「{'、'.join(secondary)}」；归一后为：{canonical_text}"
        guidance = (
            f"这是多岗位融合写法，不要只按「{primary}」一个岗位处理，也不要把它们当成互斥二选一。"
            "公共能力合并，差异化要求分别保留；按用户连接词与 JD/补充要求分配权重，"
            "出题时两个方向都要覆盖（主岗占主要权重，兼岗要有可验证的考察点）。"
        )
    else:
        summary = f"单岗位：{primary}"
        if canonical_roles and canonical_roles[0] != primary:
            summary += f"（归一后：{canonical_roles[0]}）"
        guidance = (
            "按单一岗位处理，但要先完成同义改写与缩写归一，再结合 JD 检索资料确定能力要求；"
            "不要因为岗位名称里包含英文缩写、斜杠或括号说明就误判成多岗位。"
        )

    return {
        "raw": raw,
        "components": components,
        "canonicalRoles": canonical_roles,
        "isMultiRole": is_multi_role,
        "primaryRole": primary,
        "secondaryRoles": secondary,
        "summary": summary,
        "guidance": guidance,
        "aliasNote": _ROLE_ALIAS_NOTE,
    }


# ── 薪资多写法解析 ──────────────────────────────────────────────

_SALARY_TRANSLATE = str.maketrans({
    "－": "-", "–": "-", "—": "-", "~": "-", "～": "-", "至": "-", "到": "-",
    "，": ",", "、": ",", "／": "/", "ｋ": "k", "Ｋ": "k", "ｗ": "w", "Ｗ": "w",
    "＋": "+", "：": ":",
})

_NUM_UNIT_PATTERN = r"(\d+(?:\.\d+)?)(万|w|k|千|元)?"


def _clean_number(value: float, digits: int = 1) -> str:
    rounded = round(float(value), digits)
    if abs(rounded - int(rounded)) < 0.05:
        return str(int(round(rounded)))
    return f"{rounded:.{digits}f}".rstrip("0").rstrip(".")


def _unit_multiplier(unit: str | None, *, period: str, number: float) -> float:
    """把数字换算为 K 的系数：万/w=10K，k/千=1K，元=0.001K。"""
    unit = (unit or "").lower()
    if unit in ("万", "w"):
        return 10.0
    if unit in ("k", "千"):
        return 1.0
    if unit == "元":
        return 0.001
    # 没写单位时按场景兜底：日薪/时薪默认元，月薪默认 K，年薪 1–200 默认万。
    if period in ("daily", "hourly"):
        return 0.001
    if period == "annual":
        return 10.0 if 0 < number <= 200 else 0.001
    return 1.0 if 0 < number <= 500 else 0.001


def _to_monthly_k(number: float, unit: str | None, period: str) -> float:
    k_amount = number * _unit_multiplier(unit, period=period, number=number)
    if period == "annual":
        return k_amount / 12
    if period == "daily":
        return k_amount * 22
    if period == "hourly":
        return k_amount * 176
    return k_amount


def _detect_salary_period(compact: str) -> str:
    if re.search(r"日薪|/天|/日|每天|元/天|元/日", compact):
        return "daily"
    if re.search(r"时薪|/时|/小时|每小时|元/时|元/小时", compact):
        return "hourly"
    if re.search(r"年薪|年包|/年|每年|年度", compact):
        return "annual"
    return "monthly"


def _detect_salary_months(compact: str) -> int:
    match = re.search(r"(\d{1,2})\s*(?:薪|个月)", compact)
    if match:
        try:
            months = int(match.group(1))
            if 12 <= months <= 24:
                return months
        except ValueError:
            pass
    return 12


def _salary_level(max_monthly_k: float) -> str:
    if max_monthly_k <= 0:
        return "按用户填写的薪资口径校准级别"
    if max_monthly_k <= 15:
        return "初级到中初级（重基础与可培养性）"
    if max_monthly_k <= 30:
        return "中高级（能独立负责模块，重工程落地、排障与一定设计取舍）"
    if max_monthly_k <= 50:
        return "高级/资深（重架构取舍、稳定性治理与跨团队推进）"
    return "专家/负责人（重体系设计、业务影响与技术决策）"


def parse_salary_text(salary: str) -> dict[str, Any]:
    """把各种薪资写法折算成统一口径，同时保留用户原文供展示。

    支持示例：23-50K、2.3-5万/月、23-50K·14薪、年薪30-60万、30-60W/年、
    25K以上、20K起、300-500元/天、80-120元/小时、面议。
    """
    raw = _clean_text(salary, 40)
    compact = re.sub(r"\s+", "", raw.translate(_SALARY_TRANSLATE)).lower()
    base: dict[str, Any] = {
        "raw": raw,
        "parsed": False,
        "kind": "unknown",
        "period": "unknown",
        "periodLabel": "未识别",
        "months": 12,
        "monthlyMinK": None,
        "monthlyMaxK": None,
        "annualMinWan": None,
        "annualMaxWan": None,
        "summary": f"按原文「{raw}」理解" if raw else "未填写",
        "level": "按用户填写的薪资口径校准级别",
    }
    if not raw:
        return base

    period = _detect_salary_period(compact)
    period_label = {"annual": "年薪", "monthly": "月薪", "daily": "日薪", "hourly": "时薪"}[period]
    months = _detect_salary_months(compact)

    has_digits = bool(re.search(r"\d", compact))
    if not has_digits or re.search(r"面议|面谈|可议|协商|待定", compact):
        if re.search(r"面议|面谈|可议|协商|待定", compact) or not has_digits:
            base.update(
                {
                    "parsed": False,
                    "kind": "negotiable",
                    "period": "negotiable",
                    "periodLabel": "面议",
                    "summary": "薪资面议（不要编造具体数字区间）" if raw else "未填写",
                    "level": "按岗位常见要求与 JD 校准级别（薪资面议，不编造数字）",
                }
            )
            return base

    range_match = re.search(
        rf"{_NUM_UNIT_PATTERN}\s*-\s*{_NUM_UNIT_PATTERN}",
        compact,
    )
    kind = "range"
    if range_match:
        min_num = float(range_match.group(1))
        max_num = float(range_match.group(3))
        unit_min = range_match.group(2)
        unit_max = range_match.group(4)
        # 2.3-5万：前一个数字省略单位时沿用后一个数字的单位；反之亦然。
        if not unit_min and unit_max:
            unit_min = unit_max
        if not unit_max and unit_min:
            unit_max = unit_min
    else:
        single_match = re.search(_NUM_UNIT_PATTERN, compact)
        if not single_match:
            return base
        number = float(single_match.group(1))
        unit = single_match.group(2)
        min_num = max_num = number
        unit_min = unit_max = unit
        if re.search(r"以上|起|\+", compact):
            kind = "min"
        elif re.search(r"以下|以内|封顶", compact):
            kind = "max"
        else:
            kind = "fixed"

    min_k = _to_monthly_k(min_num, unit_min, period)
    max_k = _to_monthly_k(max_num, unit_max, period)
    if max_k < min_k:
        min_k, max_k = max_k, min_k
    max_k_for_level = max_k
    annual_min_wan = min_k * months / 10.0
    annual_max_wan = max_k * months / 10.0

    # 展示折算结果：月薪原文如「2.3-5万」时补充 K 口径；年薪补充折合月薪。
    if period == "annual":
        if kind == "range":
            period_text = f"年薪 {_clean_number(min_num)}–{_clean_number(max_num)} 万/年"
        else:
            period_text = f"年薪 {_clean_number(min_num)} 万/年"
        summary = f"{period_text}（折合月薪约 {_clean_number(min_k)}–{_clean_number(max_k)}K）"
        if kind == "min":
            summary = f"年薪 {_clean_number(min_num)} 万以上（折合月薪约 {_clean_number(min_k)}K 起）"
    elif period == "daily":
        if kind == "range":
            period_text = f"日薪 {_clean_number(min_num)}–{_clean_number(max_num)} 元/天"
        else:
            period_text = f"日薪 {_clean_number(min_num)} 元/天"
        summary = f"{period_text}（按 22 个工作日折合月薪约 {_clean_number(min_k)}–{_clean_number(max_k)}K）"
    elif period == "hourly":
        if kind == "range":
            period_text = f"时薪 {_clean_number(min_num)}–{_clean_number(max_num)} 元/小时"
        else:
            period_text = f"时薪 {_clean_number(min_num)} 元/小时"
        summary = f"{period_text}（按 176 小时/月折合月薪约 {_clean_number(min_k)}–{_clean_number(max_k)}K）"
    else:
        # 月薪：尽量保留用户原文的数字单位，同时给标准 K 口径与年包估算。
        if kind == "range":
            period_text = f"月薪 {_clean_number(min_num)}{unit_min or 'K'}–{_clean_number(max_num)}{unit_max or 'K'}"
        else:
            period_text = f"月薪 {_clean_number(min_num)}{unit_min or 'K'}"
        if kind == "min":
            summary = f"{period_text} 以上（折合月薪约 {_clean_number(min_k)}K 起）"
        elif kind == "max":
            summary = f"{period_text} 以下（折合月薪约不超过 {_clean_number(max_k)}K）"
        else:
            summary = f"{period_text}"
            if abs(min_k - min_num) > 0.05 or abs(max_k - max_num) > 0.05 or (unit_min or "").lower() in ("万", "w"):
                if kind == "range":
                    summary += f"（折合月薪约 {_clean_number(min_k)}–{_clean_number(max_k)}K）"
                else:
                    summary += f"（折合月薪约 {_clean_number(min_k)}K）"
        if months > 12:
            summary += f"，{months} 薪（年包约 {_clean_number(annual_min_wan)}–{_clean_number(annual_max_wan)} 万）"
        elif kind == "range":
            summary += f"，年包约 {_clean_number(annual_min_wan)}–{_clean_number(annual_max_wan)} 万"

    return {
        "raw": raw,
        "parsed": True,
        "kind": kind,
        "period": period,
        "periodLabel": period_label,
        "months": months,
        "monthlyMinK": round(min_k, 1),
        "monthlyMaxK": round(max_k, 1),
        "annualMinWan": round(annual_min_wan, 1),
        "annualMaxWan": round(annual_max_wan, 1),
        "summary": summary,
        "level": _salary_level(max_k_for_level),
    }


def salary_equivalent(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """判断两份薪资解析是否等价（折算后的月薪区间和周期一致即视为等价）。"""
    if not left.get("parsed") or not right.get("parsed"):
        return False
    if left.get("period") != right.get("period"):
        return False
    try:
        lmin = float(left["monthlyMinK"])
        lmax = float(left["monthlyMaxK"])
        rmin = float(right["monthlyMinK"])
        rmax = float(right["monthlyMaxK"])
    except (KeyError, TypeError, ValueError):
        return False
    tolerance = 0.8  # K，容忍四舍五入与 22/176 小时折算误差
    return abs(lmin - rmin) <= tolerance and abs(lmax - rmax) <= tolerance