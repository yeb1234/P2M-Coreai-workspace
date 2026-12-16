"""面试项目状态知识库。

数据真源是 ``frontend/src/data/interview/projectProfiles.json``：
前端题目页用它展示「我的项目档案」，后端容器构建时把同一份 JSON 复制到
``app/data/interview_projects.json``，助手工具也读这一份，避免前后端出现两套
项目口径。这里只读，不写数据库。
"""

from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "interview_projects.json"
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_LATIN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_+#.\-/]*")


@lru_cache(maxsize=1)
def _load() -> dict:
    try:
        with DATA_PATH.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001 - 数据缺失不应拖垮聊天
        logger.warning("读取项目状态知识库失败 %s: %s", DATA_PATH, exc)
        return {}


def profiles() -> tuple[dict, ...]:
    raw = _load().get("profiles") or []
    return tuple(item for item in raw if isinstance(item, dict))


def profile_by_question() -> dict[str, str]:
    raw = _load().get("profileByQuestion") or {}
    return {str(key): str(value) for key, value in raw.items()} if isinstance(raw, dict) else {}


def project_profile_count() -> int:
    return len(profiles())


def _norm(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def get_project_profile(project_id: str = "") -> dict | None:
    target = _norm(project_id)
    if not target:
        return None
    for profile in profiles():
        if _norm(profile.get("id")) == target or _norm(profile.get("short")) == target:
            return profile
    return None


def profile_for_question(question: dict) -> dict | None:
    qtype = _norm(question.get("type"))
    if qtype and qtype != "project":
        return None
    project_id = str(question.get("projectId") or "").strip()
    if not project_id:
        project_id = profile_by_question().get(str(question.get("id") or ""), "")
    return get_project_profile(project_id)


def _tokens(query: str) -> set[str]:
    text = _norm(query)
    tokens: set[str] = set()
    for token in _LATIN_RE.findall(text):
        if len(token) >= 2:
            tokens.add(token.lower())
    for run in _CJK_RE.findall(text):
        if len(run) <= 4:
            tokens.add(run)
        for size in (2, 3, 4):
            for index in range(0, max(len(run) - size + 1, 0)):
                tokens.add(run[index : index + size])
    return {token for token in tokens if token}


def search_projects(query: str, limit: int = 5) -> list[dict]:
    safe_limit = max(1, min(int(limit or 5), 12))
    normalized = _norm(query)
    if not normalized:
        return list(profiles()[:safe_limit])
    tokens = _tokens(normalized)
    scored: list[tuple[int, dict]] = []
    for profile in profiles():
        haystack = _norm(
            " ".join(
                [
                    str(profile.get("id") or ""),
                    str(profile.get("short") or ""),
                    str(profile.get("name") or ""),
                    str(profile.get("role") or ""),
                    str(profile.get("summary") or ""),
                    " ".join(str(item) for item in (profile.get("stack") or [])),
                    " ".join(str(item) for item in (profile.get("proofs") or [])),
                    " ".join(str(item) for item in (profile.get("focus") or [])),
                    " ".join(str(item) for item in (profile.get("boundaries") or [])),
                ]
            )
        )
        score = 0
        if normalized in haystack:
            score += 30
        for token in tokens:
            if token in haystack:
                score += max(1, min(6, len(token) - 1))
        if score > 0:
            scored.append((score, profile))
    scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("id") or "")))
    return [item for _, item in scored[:safe_limit]]


def format_project_profile(profile: dict, *, brief: bool = False) -> str:
    pid = str(profile.get("id") or "")
    name = str(profile.get("name") or pid)
    role = str(profile.get("role") or "")
    summary = str(profile.get("summary") or "")
    boundaries = [str(item) for item in (profile.get("boundaries") or [])]
    if brief:
        boundary = f"｜边界：{'；'.join(boundaries[:2])}" if boundaries else ""
        return f"- {pid}｜{name}｜{role}｜{summary}{boundary}"
    lines = [
        f"项目：{name}（{pid}）",
        f"定位：{role}",
        f"一句话：{summary}",
    ]
    stack = [str(item) for item in (profile.get("stack") or [])]
    if stack:
        lines.append("技术栈：" + "、".join(stack))
    proofs = [str(item) for item in (profile.get("proofs") or [])]
    if proofs:
        lines.append("当前状态与真实证据：")
        lines.extend(f"- {item}" for item in proofs)
    focus = [str(item) for item in (profile.get("focus") or [])]
    if focus:
        lines.append("面试官会追：" + "、".join(focus))
    if boundaries:
        lines.append("不能吹的边界：")
        lines.extend(f"- {item}" for item in boundaries)
    return "\n".join(lines).strip()