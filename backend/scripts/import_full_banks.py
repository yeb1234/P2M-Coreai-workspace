"""把「完整版学习题库」原始 JSON 幂等合并进静态题库。

用法：
    python backend/scripts/import_full_banks.py

- 输入：`.ui-audit/full_banks_raw.json`（由 generate_full_banks.py 生成）
- 真源：`frontend/src/data/interview/questions.json`
- 同步副本：`backend/app/data/interview_questions.json`
- 幂等：先删除所有 `id` 以 `FULL-` 开头的旧题，再追加本次导入的题；
  不触碰原有 428 题。
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW_PATH = ROOT / ".ui-audit" / "full_banks_raw.json"
FRONTEND_PATH = ROOT / "frontend" / "src" / "data" / "interview" / "questions.json"
BACKEND_PATH = ROOT / "backend" / "app" / "data" / "interview_questions.json"

CATEGORY_META = {
    "full-agent-dev": ("常规 Agent 开发", "full-agent-dev"),
    "full-agent-fde": ("常规 Agent FDE", "full-agent-fde"),
    "full-manufacturing-fde": ("制造业 FDE", "full-manufacturing-fde"),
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


def main() -> None:
    raw = json.loads(RAW_PATH.read_text(encoding="utf-8"))
    raw_questions = raw.get("questions") or []
    if not isinstance(raw_questions, list) or not raw_questions:
        raise SystemExit("原始题库为空，先运行 generate_full_banks.py")

    bank = json.loads(FRONTEND_PATH.read_text(encoding="utf-8"))
    existing = [q for q in (bank.get("questions") or []) if not str(q.get("id") or "").startswith("FULL-")]
    imported: list[dict] = []
    for item in raw_questions:
        if not isinstance(item, dict):
            continue
        qid = str(item.get("id") or "").strip()
        if not qid.startswith("FULL-"):
            continue
        row = {field: item.get(field) for field in QUESTION_FIELDS if field in item}
        row.setdefault("group", "complete")
        row.setdefault("groupLabel", "完整版 · 学习题库")
        row.setdefault("resumeGroup", item.get("categoryId") or "full-custom")
        row.setdefault("resumeGroupLabel", CATEGORY_META.get(str(row.get("resumeGroup")), ("完整版学习", ""))[0])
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
    for category_id, (label, _key) in CATEGORY_META.items():
        resume_groups[category_id] = label
    bank["resumeGroups"] = resume_groups
    bank["version"] = 2

    text = json.dumps(bank, ensure_ascii=False, indent=2) + "\n"
    FRONTEND_PATH.write_text(text, encoding="utf-8")
    BACKEND_PATH.write_text(text, encoding="utf-8")
    print(
        f"已导入 {len(imported)} 道完整版题：原有保留 {len(existing)} 题，"
        f"题库总题数 {bank['count']}；已同步前端与后端副本。"
    )


if __name__ == "__main__":
    main()