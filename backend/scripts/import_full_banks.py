"""把「超全学习版」原始 JSON 幂等合并进静态题库。

用法：
    python backend/scripts/import_full_banks.py

- 输入：`.ui-audit/full_banks_raw.json`（由 generate_full_banks.py 生成）
- 真源：`frontend/src/data/interview/questions.json`
- 同步副本：`backend/app/data/interview_questions.json`
- 计数快照：`frontend/src/data/interview/bankCounts.ts`（计划页预设卡片无需加载整套题库即可显示题量）
- 幂等：先删除所有 `id` 以 `FULL-` 开头的旧题，再追加本次导入的题；不触碰原有基础题。
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RAW_PATH = ROOT / ".ui-audit" / "full_banks_raw.json"
FRONTEND_PATH = ROOT / "frontend" / "src" / "data" / "interview" / "questions.json"
BACKEND_PATH = ROOT / "backend" / "app" / "data" / "interview_questions.json"
COUNTS_TS_PATH = ROOT / "frontend" / "src" / "data" / "interview" / "bankCounts.ts"

CATEGORY_META = {
    "full-agent-dev": "常规 Agent 开发",
    "full-agent-fde": "常规 Agent FDE",
    "full-manufacturing-fde": "制造业 FDE",
    "full-local-llm": "本地大模型与端侧部署",
}

QUESTION_FIELDS = (
    "id",
    "group",
    "groupLabel",
    "resumeGroup",
    "resumeGroupLabel",
    "projectId",
    "track",
    "type",
    "difficulty",
    "source",
    "bookId",
    "bookPage",
    "chapter",
    "title",
    "question",
    "answer",
    "oralAnswer",
    "contextNote",
    "followUps",
    "rubric",
    "tags",
    "zone",
)


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _validate(raw_questions: list[Any]) -> list[dict[str, Any]]:
    """导入前校验结构、分类覆盖与重复题，问题严重时直接中止。"""
    rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for item in raw_questions:
        if not isinstance(item, dict):
            continue
        qid = str(item.get("id") or "").strip()
        if not qid.startswith("FULL-"):
            raise SystemExit(f"发现非 FULL- 前缀题目：{qid or '（空）'}")
        if qid in seen_ids:
            raise SystemExit(f"题目 id 重复：{qid}")
        seen_ids.add(qid)
        if not str(item.get("question") or "").strip() or not str(item.get("answer") or "").strip():
            raise SystemExit(f"题目 {qid} 缺少题干或答案")
        rows.append(item)

    by_category = Counter(str(item.get("resumeGroup") or "") for item in rows)
    for category_id in CATEGORY_META:
        if by_category.get(category_id, 0) <= 0:
            raise SystemExit(f"分类 {category_id} 没有题目，先运行 generate_full_banks.py")

    exact_questions: dict[tuple[str, str], int] = {}
    duplicate_titles: list[str] = []
    for item in rows:
        key = (str(item.get("resumeGroup") or ""), " ".join(str(item.get("question") or "").split()))
        if key in exact_questions:
            duplicate_titles.append(str(item.get("title") or ""))
        exact_questions[key] = exact_questions.get(key, 0) + 1
    if duplicate_titles:
        raise SystemExit(f"同一分类存在完全重复题干：{duplicate_titles[:5]}")
    return rows


def _write_counts_ts(counts: dict[str, int]) -> None:
    lines = [
        "/** 由 backend/scripts/import_full_banks.py 自动生成，请勿手工修改。 */",
        "export const FULL_BANK_COUNTS: Record<string, number> = {",
    ]
    for category_id, count in counts.items():
        lines.append(f"  '{category_id}': {count},")
    lines.append("};")
    lines.append("")
    _atomic_write(COUNTS_TS_PATH, "\n".join(lines))


def main() -> None:
    raw = json.loads(RAW_PATH.read_text(encoding="utf-8"))
    raw_questions = _validate(raw.get("questions") or [])

    bank = json.loads(FRONTEND_PATH.read_text(encoding="utf-8"))
    existing = [q for q in (bank.get("questions") or []) if not str(q.get("id") or "").startswith("FULL-")]
    imported: list[dict[str, Any]] = []
    for item in raw_questions:
        row = {field: item.get(field) for field in QUESTION_FIELDS if field in item}
        row.setdefault("group", "complete")
        row.setdefault("groupLabel", "完整版 · 学习题库")
        row.setdefault("resumeGroup", item.get("categoryId") or "full-custom")
        row.setdefault("resumeGroupLabel", CATEGORY_META.get(str(row.get("resumeGroup")), "完整版学习"))
        row.setdefault("projectId", None)
        row.setdefault("track", "general")
        row.setdefault("source", "完整版")
        row.setdefault("bookId", None)
        row.setdefault("bookPage", None)
        row.setdefault("zone", "main")
        row.setdefault("followUps", [])
        row.setdefault("rubric", [])
        row.setdefault("tags", [])
        imported.append(row)

    bank["questions"] = existing + imported
    bank["count"] = len(bank["questions"])
    groups = dict(bank.get("groups") or {})
    groups["complete"] = "完整版 · 学习题库"
    bank["groups"] = groups
    resume_groups = dict(bank.get("resumeGroups") or {})
    for category_id, label in CATEGORY_META.items():
        resume_groups[category_id] = label
    bank["resumeGroups"] = resume_groups
    bank["version"] = 2

    text = json.dumps(bank, ensure_ascii=False, indent=2) + "\n"
    _atomic_write(FRONTEND_PATH, text)
    _atomic_write(BACKEND_PATH, text)

    counts = {category_id: sum(1 for q in imported if q.get("resumeGroup") == category_id) for category_id in CATEGORY_META}
    _write_counts_ts(counts)

    print(
        f"已导入 {len(imported)} 道完整版题：原有保留 {len(existing)} 题，"
        f"题库总题数 {bank['count']}；已同步前端、后端副本与 bankCounts.ts。"
    )
    for category_id, label in CATEGORY_META.items():
        rows = [q for q in imported if q.get("resumeGroup") == category_id]
        avg_q = round(sum(len(str(q.get("question") or "")) for q in rows) / max(1, len(rows)), 1)
        avg_a = round(sum(len(str(q.get("answer") or "")) for q in rows) / max(1, len(rows)), 1)
        avg_fu = round(sum(len(q.get("followUps") or []) for q in rows) / max(1, len(rows)), 1)
        chapters = len({q.get("chapter") for q in rows})
        print(
            f"  - {label}（{category_id}）：{counts[category_id]} 题 / {chapters} 个模块，"
            f"题干均长 {avg_q} 字，答案均长 {avg_a} 字，追问均 {avg_fu} 条"
        )


if __name__ == "__main__":
    main()