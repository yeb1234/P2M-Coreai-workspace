"""生成三类「完整版学习题库」原始 JSON（DeepSeek V4.1 Flash 分段生成）。

用法：
    python backend/scripts/generate_full_banks.py

脚本从仓库根目录 `.env` 读取 EXTERNAL_LLM_*，按分类 × 学习模块分段调用外部模型，
每批 8 道题，输出到 `.ui-audit/full_banks_raw.json`，再交给
`backend/scripts/import_full_banks.py` 幂等导入静态题库。
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = ROOT / ".env"
RESUME_SOURCE = ROOT / ".ui-audit" / "payload-deepseek.json"
OUTPUT_PATH = ROOT / ".ui-audit" / "full_banks_raw.json"


def load_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


ENV = load_dotenv(ENV_PATH)
BASE_URL = ENV.get("EXTERNAL_LLM_BASE_URL", "https://discovery-api.intern-ai.org.cn/v1").rstrip("/")
API_KEY = ENV.get("EXTERNAL_LLM_API_KEY", "")
MODEL = ENV.get("EXTERNAL_LLM_MODEL", "deepseek-v4.1-flash-1017")


def load_resume() -> str:
    try:
        data = json.loads(RESUME_SOURCE.read_text(encoding="utf-8"))
        resume = str(data.get("resume") or "").strip()
        if len(resume) > 200:
            return resume[:4200]
    except Exception:  # noqa: BLE001
        pass
    return "候选人 Enbo：10+ 年澳洲学习与工作经历，Sole Trader 个体商户，Macquarie 通讯工程硕士；个人项目包括 P12 企业 Harness 研发中台、P12M 制造业六视角原型、P4 工具调用与确认、P5 文档解析知识库、P7 评测门禁、P1 SlimTrack、P2 学习视频站。"


CATEGORIES: list[dict[str, Any]] = [
    {
        "id": "full-agent-dev",
        "prefix": "FULL-AD",
        "label": "常规 Agent 开发",
        "role": "AI Agent / LLM 应用开发工程师（偏工程落地）",
        "focus": "面向常规 AI Agent / LLM 应用开发岗位：RAG、工具调用、Agent 编排、状态与记忆、评测、后端工程化、部署与排障，以及结合候选人项目的深挖。",
        "sections": [
            ("01", "LLM 应用与 Agent 基础", "Prompt 工程、Function Calling、上下文管理、Agent 与 Workflow 的边界、基础原理与常见误区"),
            ("02", "RAG 与知识工程", "文档解析、切分、Embedding、混合检索、Reranker、引用回溯、幻觉治理、知识治理与评测"),
            ("03", "Agent 架构与工具系统", "ReAct、规划与任务分解、多 Agent 协作、MCP、工具 schema/权限/幂等/确认、状态机与续跑"),
            ("04", "后端底座与工程化", "FastAPI、异步任务队列、缓存一致性、流式输出、多租户隔离、PostgreSQL/Redis/对象存储"),
            ("05", "评测、可观测性与部署", "Golden Set、门禁、trace、Token 成本、灰度回滚、Docker/Compose、离线部署与线上排障"),
            ("06", "项目深挖与综合场景", "围绕候选人简历里的 P12/P12M/P7/P5/P4/P1/P2 项目做真实追问、架构取舍、失败路径和业务落地"),
        ],
    },
    {
        "id": "full-agent-fde",
        "prefix": "FULL-FDE",
        "label": "常规 Agent FDE",
        "role": "AI Agent FDE（Forward Deployed Engineer，前沿部署工程师）",
        "focus": "面向常规 Agent FDE 岗位：需求发现、方案设计与范围控制、现场部署与集成、客户现场排障、安全与私有化、采用率与交付复盘，以及结合候选人项目的 FDE 场景追问。",
        "sections": [
            ("01", "FDE 角色认知与需求发现", "模糊需求拆解、干系人识别、业务口径、成功标准、范围控制与优先级取舍"),
            ("02", "方案设计与架构取舍", "从业务问题到 Agent/RAG 方案、系统边界、集成方式、成本与效果权衡、PoC 到生产"),
            ("03", "交付物与部署集成", "Docker Compose 离线交付、镜像 digest、配置/备份/回滚/冒烟脚本、接口与数据集成"),
            ("04", "现场排障与稳定性", "模型/网络/依赖/数据四类故障、30 分钟现场定位、降级路径、客户沟通、复盘与门禁"),
            ("05", "安全、合规与私有化", "内网隔离、数据不出厂、权限与审计、租户隔离、密钥管理、PII 与合规边界"),
            ("06", "采用率、项目复盘与综合场景", "客户培训、采用率/采纳率指标、ROI 证明、变更管理、P12M 制造业视角、综合面试案例"),
        ],
    },
    {
        "id": "full-manufacturing-fde",
        "prefix": "FULL-MFG",
        "label": "制造业 FDE",
        "role": "制造业 AI Agent FDE（面向工厂/制造企业现场交付）",
        "focus": "面向制造业 FDE 岗位：MES/QMS/ERP/PLM 等业务系统、现场数据与工业协议、质检/异常/排产/设备等场景、内网私有化部署、安全合规、业务采用与项目交付，以及结合候选人 P12M 制造业原型的追问。",
        "sections": [
            ("01", "制造业业务域与系统版图", "MES / QMS / ERP / PLM / WMS / SCADA / 设备层分工，工单、批次、工艺、质量、追溯、主数据"),
            ("02", "现场数据、接口与边缘", "OPC UA / Modbus / PLC / 时序库、数据采集与清洗、边缘计算、内网单向同步、数据质量与时延"),
            ("03", "工业 AI 与 Agent 场景", "质检报告、异常分析、根因排查、排产、设备预测性维护、工艺优化、SOP 问答与投诉追溯"),
            ("04", "RAG/Agent 在制造业落地", "多源异构文档、图纸/标准/工艺文件、权限与引用回溯、幻觉风险、人审边界、效果评测"),
            ("05", "部署、安全与运维", "工厂内网/离线部署、等保与权限、审计、数据不出厂、边缘算力、监控告警与现场排障"),
            ("06", "项目交付、ROI 与综合案例", "需求拆解、最小闭环、试点到推广、采用率与业务指标、ROI 测算、客户沟通、P12M 六视角与真实案例"),
        ],
    },
]

PROMPT_TEMPLATE = """你是一名资深 AI Agent 面试官兼学习导师。请为候选人生成「完整版学习题库」中的一批高质量面试题，作为长期复习材料，而不是一次 20 题模拟面试。

<岗位方向>
{role}
{focus}
</岗位方向>

<候选人简历摘要>
{resume}
</候选人简历摘要>

<本批学习模块>
{section_no} · {section_title}
覆盖范围：{section_focus}
</本批学习模块>

<已经生成过的题目（不要重复，也不要只换措辞）>
{prior}
</已经生成过的题目>

要求：
1. 输出严格的 JSON 对象：{{"questions": [ ... ]}}，不要 Markdown 代码围栏，不要解释。
2. 本批生成 {batch_size} 道题，题目类型要混合：concept / scenario / system / project / troubleshoot / compare / behavioral / debug（不要手写算法题，不要选择题）。
3. 题目要像真实面试官会问的开放题：题干 40–120 字，尽量是一题一个主问题，必要时带 1 个自然追问；不要出现“JD 要求……请讲清 A、B、C、D”这类把整段 JD 搬进题干的写法。
4. 每道题必须包含：
   - title：10–24 字标题
   - question：题干
   - type：上列类型之一
   - difficulty：基础 / 中档 / 高级 / 压轴 之一
   - minutes：建议学习或作答分钟数（整数 3–12）
   - why：为什么问这题，考察什么（20–80 字）
   - answer：完整参考答案（300–600 字，使用 Markdown 小段落：**结论** / **展开** / **面试口径**；要讲机制、边界、失败路径，必要时结合候选人的真实项目，但不得编造简历里没有的事实；如果涉及候选人未验证的内容，明确提醒“面试时不要说成生产已验证”）
   - oralAnswer：60–120 字的口述版，适合面试现场直接说
   - followUps：3 个有区分度的追问
   - rubric：4–5 条评分点（每条 8–20 字）
   - tags：4–6 个标签（技术/场景关键词）
5. 项目深挖类题目只能引用简历中出现的项目和事实；没有证据的细节要写成“如果被问到怎么诚实回答/如何补证据”。
6. 避免输出重复题：本批内部以及与已生成题目之间都要有明确区分；优先覆盖本模块的空白点。
7. 只输出 JSON。"""


def call_llm(prompt: str) -> dict[str, Any]:
    body = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.35,
        "max_tokens": 7500,
        "thinking": {"type": "disabled"},
    }
    request = urllib.request.Request(
        f"{BASE_URL}/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
    )
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                payload = json.loads(response.read().decode("utf-8"))
            content = payload["choices"][0]["message"].get("content") or ""
            content = re.sub(r"^```(?:json)?\s*", "", content.strip())
            content = re.sub(r"\s*```$", "", content)
            start = content.find("{")
            end = content.rfind("}")
            if start < 0 or end <= start:
                raise ValueError("模型输出没有 JSON 对象")
            return json.loads(content[start : end + 1])
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            time.sleep(2 + attempt * 2)
    raise RuntimeError(f"LLM 调用失败：{last_error}")


def normalize_question(raw: dict[str, Any], category: dict[str, Any], section: tuple[str, str, str], index: int) -> dict[str, Any] | None:
    question = str(raw.get("question") or "").strip()
    answer = str(raw.get("answer") or "").strip()
    if len(question) < 8 or len(answer) < 40:
        return None
    qtype = str(raw.get("type") or "concept").strip().lower()
    if qtype not in {"concept", "scenario", "system", "project", "troubleshoot", "compare", "behavioral", "debug"}:
        qtype = "concept"
    difficulty = str(raw.get("difficulty") or "中档").strip()
    if difficulty not in {"基础", "中档", "高级", "压轴"}:
        difficulty = "中档"
    return {
        "id": f"{category['prefix']}-{int(section[0]) * 100 + index + 1:03d}",
        "categoryId": category["id"],
        "sectionNo": section[0],
        "group": "complete",
        "groupLabel": "完整版 · 学习题库",
        "resumeGroup": category["id"],
        "resumeGroupLabel": category["label"],
        "projectId": None,
        "track": "general",
        "type": qtype,
        "difficulty": difficulty,
        "source": "完整版",
        "bookId": None,
        "bookPage": None,
        "chapter": section[1],
        "title": str(raw.get("title") or question[:20]).strip()[:60],
        "question": question[:400],
        "answer": answer[:1600],
        "oralAnswer": str(raw.get("oralAnswer") or "").strip()[:400],
        "contextNote": str(raw.get("why") or "").strip()[:300],
        "followUps": [str(x).strip()[:80] for x in (raw.get("followUps") or []) if str(x).strip()][:5],
        "rubric": [str(x).strip()[:60] for x in (raw.get("rubric") or []) if str(x).strip()][:6],
        "tags": [str(x).strip()[:24] for x in (raw.get("tags") or []) if str(x).strip()][:8],
        "zone": "main",
        "_meta": {
            "generatedBy": MODEL,
            "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
            "section": f"{section[0]} {section[1]}",
            "minutes": int(raw.get("minutes") or 6),
        },
    }


def generate_category(category: dict[str, Any], resume: str) -> list[dict[str, Any]]:
    prior: list[str] = []
    results: list[dict[str, Any]] = []
    for section in category["sections"]:
        batch_size = 8
        prompt = PROMPT_TEMPLATE.format(
            role=category["role"],
            focus=category["focus"],
            resume=resume,
            section_no=section[0],
            section_title=section[1],
            section_focus=section[2],
            prior="\n".join(f"- {q}" for q in prior[-40:]) or "（无）",
            batch_size=batch_size,
        )
        parsed = call_llm(prompt)
        raw_questions = parsed.get("questions") or []
        if not isinstance(raw_questions, list):
            raise RuntimeError(f"{category['label']} {section[1]} 输出格式错误")
        count = 0
        for index, raw in enumerate(raw_questions):
            if not isinstance(raw, dict):
                continue
            item = normalize_question(raw, category, section, index)
            if item is None:
                continue
            results.append(item)
            prior.append(item["question"])
            count += 1
        print(f"[{category['label']}] {section[0]} {section[1]} -> {count} 题", flush=True)
        time.sleep(0.4)
    return results


def main() -> None:
    if not API_KEY:
        raise SystemExit("缺少 EXTERNAL_LLM_API_KEY（请检查仓库根目录 .env）")
    resume = load_resume()
    all_questions: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(generate_category, category, resume): category for category in CATEGORIES}
        by_category = {category["id"]: [] for category in CATEGORIES}
        for future in concurrent.futures.as_completed(futures):
            category = futures[future]
            items = future.result()
            by_category[category["id"]] = items
    for category in CATEGORIES:
        items = by_category[category["id"]]
        print(f"完成 {category['label']}：{len(items)} 题")
        all_questions.extend(items)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps({"generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), "model": MODEL, "questions": all_questions}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"已写入 {OUTPUT_PATH}，共 {len(all_questions)} 题")


if __name__ == "__main__":
    main()