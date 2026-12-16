"""面试题库 / 知识库只读检索层。

题库和知识库的真源是 `src/data/interview/*.json`，构建时同步到
`backend/app/data/`，让 Agent 工具可以检索整套数据，而不是只看聊天请求里
带过来的当前题目。这里不做写入、不做向量索引；360 道题规模用轻量词法
打分足够，而且结果可解释、冷启动为零。

注意：这个模块只返回文本，工具层负责长度截断。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.versions import OBJECT_CACHE_SCHEMA_VERSION
from app.services import cache_store

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
QUESTIONS_PATH = DATA_DIR / "interview_questions.json"
KNOWLEDGE_PATH = DATA_DIR / "interview_knowledge.json"

_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_LATIN_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_+#.\-]*")
_SPACE_RE = re.compile(r"\s+")

_CACHE_TTL_SECONDS = 600

_TYPE_LABELS = {
    "concept": "概念",
    "code": "代码",
    "handwrite": "手写",
    "debug": "改错",
    "scenario": "场景",
    "compare": "对比",
    "troubleshoot": "排障",
    "system": "系统设计",
    "project": "项目深挖",
    "behavioral": "行为面试",
}


def _norm(value: Any) -> str:
    return _SPACE_RE.sub(" ", str(value or "")).strip().lower()


def _truncate(value: str, limit: int) -> str:
    text = (value or "").strip()
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n...[已截断 {len(text) - limit} 字]"


@lru_cache(maxsize=2)
def _load_json(path: str) -> dict:
    try:
        with Path(path).open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001 - 数据缺失不应拖垮聊天
        logger.warning("读取面试资料失败 %s: %s", path, exc)
        return {}


@lru_cache(maxsize=1)
def bank() -> dict:
    return _load_json(str(QUESTIONS_PATH))


@lru_cache(maxsize=1)
def knowledge_base() -> dict:
    return _load_json(str(KNOWLEDGE_PATH))


@lru_cache(maxsize=1)
def questions() -> tuple[dict, ...]:
    raw = bank().get("questions") or []
    return tuple(item for item in raw if isinstance(item, dict))


@lru_cache(maxsize=1)
def knowledge_articles() -> tuple[dict, ...]:
    raw = knowledge_base().get("articles") or []
    return tuple(item for item in raw if isinstance(item, dict))


def question_count() -> int:
    return len(questions())


def knowledge_count() -> int:
    return len(knowledge_articles())


@lru_cache(maxsize=1)
def data_version() -> str:
    """用文件内容哈希做缓存命名空间；换题后旧 key 自然失效。"""
    digest = hashlib.sha1()
    for path in (QUESTIONS_PATH, KNOWLEDGE_PATH):
        try:
            digest.update(path.name.encode("utf-8"))
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
        except Exception as exc:  # noqa: BLE001
            logger.warning("面试资料版本计算失败 %s: %s", path, exc)
            digest.update(b"missing")
    return digest.hexdigest()[:16]


def _cache_key(kind: str, payload: Any = None) -> str:
    revision = f"{OBJECT_CACHE_SCHEMA_VERSION}:{data_version()}"
    if payload is None:
        return cache_store.cache_key(f"interview_library:{kind}", version=revision)
    # 保留 payload 摘要在 key 中；cache_store 内部会做 JSON 规范化哈希。
    return cache_store.cache_key(f"interview_library:{kind}", payload, version=revision)


def _read_through(key: str, builder, ttl: int = _CACHE_TTL_SECONDS):
    """统一对象缓存 read-through：L1 + Redis；故障时直接走 builder。"""
    return cache_store.remember(key, builder, ttl, label="interview_library")


_QUESTION_SUMMARY_FIELDS = (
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
    "contextNote",
    "tags",
    "bookTitle",
    "zone",
    "createdAt",
    "updatedAt",
)


def _question_summary(question: dict) -> dict:
    """列表/搜索只带轻字段；参考答案、rubric、追问留给详情接口。"""
    return {field: question.get(field) for field in _QUESTION_SUMMARY_FIELDS}


def track_of(question: dict) -> str:
    """三大入口归类；旧数据没有 track 时按题型推断，保证向后兼容。"""
    track = str(question.get("track") or "").strip().lower()
    if track in {"general", "project", "handwrite"}:
        return track
    qtype = str(question.get("type") or "").strip().lower()
    if qtype == "project":
        return "project"
    if qtype in {"code", "handwrite"}:
        return "handwrite"
    return "general"


def question_summaries() -> tuple[dict, ...]:
    return tuple(_question_summary(question) for question in questions())


def knowledge_summaries() -> tuple[dict, ...]:
    return tuple(
        {
            "id": article.get("id"),
            "category": article.get("category"),
            "title": article.get("title"),
            "subtitle": article.get("subtitle"),
            "readingMinutes": article.get("readingMinutes"),
            "tags": article.get("tags"),
            "summary": article.get("summary"),
            "relatedQuestions": article.get("relatedQuestions"),
        }
        for article in knowledge_articles()
    )


def _with_extra_questions(extra_questions: tuple[dict, ...] | list[dict] | None) -> tuple[dict, ...]:
    """把当前用户主动加入的新题放到静态题库前面，列表第一页即可看到新题。"""
    if not extra_questions:
        return ()
    return tuple(question for question in extra_questions if isinstance(question, dict))


def library_meta(extra_questions: tuple[dict, ...] | list[dict] | None = None) -> dict:
    def build(pool: tuple[dict, ...]) -> dict:
        source_counts: dict[str, int] = {}
        type_counts: dict[str, int] = {}
        group_counts: dict[str, int] = {}
        track_counts: dict[str, int] = {}
        project_counts: dict[str, int] = {}
        for question in pool:
            source = str(question.get("source") or "")
            qtype = str(question.get("type") or "")
            group = str(question.get("group") or "")
            track = track_of(question)
            source_counts[source] = source_counts.get(source, 0) + 1
            type_counts[qtype] = type_counts.get(qtype, 0) + 1
            group_counts[group] = group_counts.get(group, 0) + 1
            track_counts[track] = track_counts.get(track, 0) + 1
            if track == "project":
                project_id = str(question.get("projectId") or "").strip()
                if project_id:
                    project_counts[project_id] = project_counts.get(project_id, 0) + 1
        groups = dict(bank().get("groups") or {})
        resume_groups = dict(bank().get("resumeGroups") or {})
        custom_rows = [q for q in pool if str(q.get("zone") or "") == "new"]
        if custom_rows:
            groups.setdefault("custom", "新题收藏")
            resume_groups.setdefault("custom", "AI 新增")
        return {
            "version": data_version(),
            "count": len(pool),
            "knowledgeCount": knowledge_count(),
            "groups": groups,
            "resumeGroups": resume_groups,
            "sourceCounts": source_counts,
            "typeCounts": type_counts,
            "groupCounts": group_counts,
            "trackCounts": track_counts,
            "projectCounts": project_counts,
        }

    extra = _with_extra_questions(extra_questions)
    if extra:
        return build(extra + questions())
    return _read_through(_cache_key("meta"), lambda: build(questions()), ttl=3600)


def _score_summary(question: dict, query: str, tokens: set[str]) -> int:
    title = _norm(question.get("title"))
    stem = _norm(question.get("question"))
    tags = _norm(" ".join(str(item) for item in (question.get("tags") or [])))
    chapter = _norm(question.get("chapter"))
    group_label = _norm(question.get("groupLabel"))
    resume_label = _norm(question.get("resumeGroupLabel"))
    haystack = " ".join((title, stem, tags, chapter, group_label, resume_label))
    normalized_query = _norm(query)

    score = 0
    if normalized_query and normalized_query in haystack:
        score += 24
    if normalized_query and normalized_query in title:
        score += 20
    for token in tokens:
        weight = max(1, min(6, len(token) - 1))
        if token in title:
            score += 6 * weight
        elif token in tags:
            score += 5 * weight
        elif token in stem:
            score += 3 * weight
        elif token in chapter or token in group_label or token in resume_label:
            score += 2 * weight
    return score


def list_question_summaries(
    query: str = "",
    group: str = "",
    qtype: str = "",
    source: str = "",
    track: str = "",
    project: str = "",
    offset: int = 0,
    limit: int = 60,
    extra_questions: tuple[dict, ...] | list[dict] | None = None,
) -> dict:
    """分页题目列表；默认顺序稳定，带关键词时按相关度排序。

    extra_questions 为当前用户「新题收藏」全量详情，合并时排在静态题库之前，
    保证新题在默认第一页可见（旧题超过单页上限也不会把新题挤到分页外）。
    """
    safe_limit = max(1, min(int(limit or 60), 1200))
    safe_offset = max(0, int(offset or 0))
    payload = {
        "query": _norm(query),
        "group": _norm(group),
        "qtype": _norm(qtype),
        "source": _norm(source),
        "track": _norm(track),
        "project": _norm(project),
        "offset": safe_offset,
        "limit": safe_limit,
    }

    def build(pool: tuple[dict, ...]) -> dict:
        normalized_query = payload["query"]
        tokens = _query_tokens(normalized_query) if normalized_query else set()
        candidates: list[tuple[int, dict]] = []
        for question in pool:
            if payload["group"] and _norm(question.get("group")) != payload["group"]:
                continue
            if payload["qtype"] and _norm(question.get("type")) != payload["qtype"]:
                continue
            if payload["source"] and _norm(question.get("source")) != payload["source"]:
                continue
            if payload["track"] and track_of(question) != payload["track"]:
                continue
            if payload["project"] and _norm(question.get("projectId")) != payload["project"]:
                continue
            score = _score_summary(question, normalized_query, tokens) if normalized_query else 0
            if normalized_query and score <= 0:
                continue
            candidates.append((score, question))
        if normalized_query:
            candidates.sort(key=lambda pair: (-pair[0], str(pair[1].get("id") or "")))
        sliced = candidates[safe_offset : safe_offset + safe_limit]
        return {
            "version": data_version(),
            "total": len(candidates),
            "offset": safe_offset,
            "limit": safe_limit,
            "items": [question for _, question in sliced],
        }

    extra = _with_extra_questions(extra_questions)
    if extra:
        pool = tuple(_question_summary(item) for item in extra) + question_summaries()
        return build(pool)
    return _read_through(_cache_key("questions", payload), lambda: build(question_summaries()), ttl=_CACHE_TTL_SECONDS)


def question_detail(
    question_id: str,
    extra_questions: tuple[dict, ...] | list[dict] | None = None,
) -> dict | None:
    normalized_id = _norm(question_id)
    if not normalized_id:
        return None
    extra = _with_extra_questions(extra_questions)
    if extra:
        for item in extra:
            if _norm(item.get("id")) == normalized_id:
                return item

    def build() -> dict | None:
        return get_question(question_id=normalized_id)

    return _read_through(_cache_key("question", normalized_id), build, ttl=1800)


def random_question(
    track: str = "",
    project: str = "",
    extra_questions: tuple[dict, ...] | list[dict] | None = None,
) -> dict | None:
    """随机开考直接返回整题；可按 track/project 收窄，避免默认抽到手撕题。"""
    import random

    normalized_track = _norm(track)
    normalized_project = _norm(project)
    pool = _with_extra_questions(extra_questions) + questions()
    rows = [
        question
        for question in pool
        if (not normalized_track or track_of(question) == normalized_track)
        and (not normalized_project or _norm(question.get("projectId")) == normalized_project)
    ]
    return random.choice(rows) if rows else None


def list_knowledge_summaries() -> dict:
    def build() -> dict:
        return {
            "version": data_version(),
            "count": knowledge_count(),
            "items": list(knowledge_summaries()),
        }

    return _read_through(_cache_key("knowledge-list"), build, ttl=_CACHE_TTL_SECONDS)


def knowledge_detail(article_id: str) -> dict | None:
    normalized_id = _norm(article_id)
    if not normalized_id:
        return None

    def build() -> dict | None:
        return next(
            (article for article in knowledge_articles() if _norm(article.get("id")) == normalized_id),
            None,
        )

    return _read_through(_cache_key("knowledge", normalized_id), build, ttl=1800)


_TRACK_LABELS = {"general": "常规题", "project": "我的项目追问", "handwrite": "手撕代码"}


def select_plan_bank_references(
    *,
    jd: str,
    resume: str,
    role: str = "",
    styles: list[str] | None = None,
    limit: int = 6,
) -> list[dict]:
    """从本应用的个人题库里挑出与 JD / 简历 / 风格最贴合的参考答案题。

    面试计划生成的第一阶段联网检索岗位资料之后，会把这里选出的题作为
    「个人题库参考」塞进 prompt，让模型优先复用/改编用户自己的题，而不是纯编新题。
    返回轻量详情（答案只截摘要），不暴露给无关页面。
    """
    if not question_count():
        return []
    safe_limit = max(1, min(int(limit or 6), 12))
    payload = {
        "jd": str(jd or ""),
        "resume": str(resume or ""),
        "role": str(role or ""),
        "styles": sorted({str(item or "").strip().lower() for item in (styles or [])}),
        "limit": safe_limit,
    }
    return _read_through(
        _cache_key("plan-bank-refs", payload),
        lambda: _build_plan_bank_references(
            jd=jd,
            resume=resume,
            role=role,
            styles=styles,
            limit=safe_limit,
        ),
        ttl=3600,
    )


def _build_plan_bank_references(
    *,
    jd: str,
    resume: str,
    role: str = "",
    styles: list[str] | None = None,
    limit: int = 6,
) -> list[dict]:
    safe_limit = max(1, min(int(limit or 6), 12))
    style_set = {str(item or "").strip().lower() for item in (styles or [])}
    queries: list[str] = []
    for part in (role, (jd or "")[:900], (resume or "")[:900]):
        text = _norm(part)
        if text:
            queries.append(text)
    # 风格关键词补一条，保证场景/项目/高级等偏好能命中相应标签。
    style_terms = {
        "scenario": "场景 设计 取舍 降级 排障",
        "project": "项目 实现 架构 指标",
        "advanced": "并发 缓存 可靠性 超时 权限",
        "basic": "原理 机制 区别 基础",
        "handwrite": "手写 算法 数据结构 代码",
    }
    for key in sorted(style_set):
        if key in style_terms:
            queries.append(_norm(style_terms[key]))
    if not queries:
        queries = [""]
    query_tokens = [(query, _query_tokens(query)) for query in queries]

    scored: list[tuple[float, dict]] = []
    for question in questions():
        track = track_of(question)
        # 没选手写风格就不把 78 道手撕题塞进参考，避免模型硬排手写题。
        if track == "handwrite" and "handwrite" not in style_set:
            continue
        best = 0
        total = 0
        for query, tokens in query_tokens:
            value = _score_question(question, query, tokens)
            best = max(best, value)
            total += value
        score = best + total * 0.12
        if track == "project" and "project" in style_set:
            score += 18
        if track == "handwrite" and "handwrite" in style_set:
            score += 12
        if "advanced" in style_set and str(question.get("difficulty") or "") in {"高级", "压轴"}:
            score += 5
        if "basic" in style_set and str(question.get("difficulty") or "") in {"基础", "中档"}:
            score += 3
        if score > 0:
            scored.append((score, question))
    if not scored:
        # 极端情况下（JD/简历全是冷门词）至少给项目题或常规高频题兜底。
        fallback_track = "project" if "project" in style_set else "general"
        scored = [(1.0, question) for question in questions() if track_of(question) == fallback_track][:safe_limit]
    scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("id") or "")))
    selected: list[dict] = []
    seen: set[str] = set()
    for _, question in scored:
        qid = str(question.get("id") or "").strip()
        if not qid or qid in seen:
            continue
        seen.add(qid)
        track = track_of(question)
        answer_source = question.get("oralAnswer") or question.get("answer") or ""
        answer = _truncate(str(answer_source), 220).replace("\n", " ")
        context_note = str(question.get("contextNote") or "")
        rubric = question.get("rubric") or []
        if not isinstance(rubric, list):
            rubric = [str(rubric)]
        selected.append(
            {
                "id": qid,
                "title": str(question.get("title") or qid),
                "question": str(question.get("question") or "")[:260],
                "contextNote": context_note[:300],
                "track": track,
                "trackLabel": _TRACK_LABELS.get(track, "常规题"),
                "type": str(question.get("type") or ""),
                "typeLabel": _TYPE_LABELS.get(str(question.get("type") or ""), "概念"),
                "difficulty": str(question.get("difficulty") or ""),
                "projectId": question.get("projectId"),
                "tags": [str(tag) for tag in (question.get("tags") or [])][:4],
                "answerExcerpt": answer,
                "rubric": [str(item) for item in rubric][:3],
            }
        )
        if len(selected) >= safe_limit:
            break
    return selected


def search_library(
    query: str,
    limit: int = 8,
    extra_questions: tuple[dict, ...] | list[dict] | None = None,
) -> dict:
    """页面级搜索：题目 + 知识库一次返回，前端不需要本地整包。"""
    safe_limit = max(1, min(int(limit or 8), 20))
    payload = {"query": _norm(query), "limit": safe_limit}

    def build(pool: tuple[dict, ...]) -> dict:
        normalized_query = payload["query"]
        tokens = _query_tokens(normalized_query) if normalized_query else set()
        scored = [
            (_score_summary(question, normalized_query, tokens), question)
            for question in pool
        ]
        scored = [(score, question) for score, question in scored if score > 0]
        scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("id") or "")))

        article_scored = [
            (_score_article(article, normalized_query, tokens), article)
            for article in knowledge_articles()
        ]
        article_scored = [(score, article) for score, article in article_scored if score > 0]
        article_scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("id") or "")))

        return {
            "version": data_version(),
            "query": normalized_query,
            "questions": [question for _, question in scored[:safe_limit]],
            "knowledge": [
                next(
                    (
                        summary
                        for summary in knowledge_summaries()
                        if summary.get("id") == article.get("id")
                    ),
                    {},
                )
                for _, article in article_scored[:safe_limit]
            ],
        }

    extra = _with_extra_questions(extra_questions)
    if extra:
        pool = tuple(_question_summary(item) for item in extra) + question_summaries()
        return build(pool)
    return _read_through(_cache_key("search", payload), lambda: build(question_summaries()), ttl=_CACHE_TTL_SECONDS)


def _query_tokens(query: str) -> set[str]:
    """中英混合的轻量分词。

    中文按 2/3/4-gram 切，英文按单词切；不引第三方分词器。
    对「RAG 权限」「DeepSeek V4.1」这类面试关键词足够用。
    """
    text = _norm(query)
    tokens: set[str] = set()
    for run in _CJK_RE.findall(text):
        if len(run) <= 4:
            tokens.add(run)
        for size in (2, 3, 4):
            if len(run) < size:
                continue
            for index in range(len(run) - size + 1):
                tokens.add(run[index : index + size])
    for token in _LATIN_RE.findall(text):
        if len(token) >= 2:
            tokens.add(token.lower())
    return set(sorted(tokens, key=lambda item: (len(item), item), reverse=True)[:48])


def _score_question(question: dict, query: str, tokens: set[str]) -> int:
    title = _norm(question.get("title"))
    stem = _norm(question.get("question"))
    answer = _norm(question.get("answer"))
    oral_answer = _norm(question.get("oralAnswer"))
    context_note = _norm(question.get("contextNote"))
    tags = _norm(" ".join(str(item) for item in (question.get("tags") or [])))
    chapter = _norm(question.get("chapter"))
    group_label = _norm(question.get("groupLabel"))
    haystack = " ".join((title, stem, context_note, tags, chapter, group_label))
    normalized_query = _norm(query)

    score = 0
    if normalized_query and normalized_query in haystack:
        score += 24
    if normalized_query and normalized_query in title:
        score += 20
    for token in tokens:
        weight = max(1, min(6, len(token) - 1))
        if token in title:
            score += 6 * weight
        elif token in tags:
            score += 5 * weight
        elif token in stem:
            score += 3 * weight
        elif token in context_note:
            score += 3 * weight
        elif token in chapter or token in group_label:
            score += 2 * weight
        elif token in answer or token in oral_answer:
            score += 1 * weight
    return score


def _score_article(article: dict, query: str, tokens: set[str]) -> int:
    title = _norm(article.get("title"))
    subtitle = _norm(article.get("subtitle"))
    summary = _norm(article.get("summary"))
    body = _norm(article.get("body"))
    tags = _norm(" ".join(str(item) for item in (article.get("tags") or [])))
    category = _norm(article.get("category"))
    haystack = " ".join((title, subtitle, summary, tags, category))
    normalized_query = _norm(query)

    score = 0
    if normalized_query and normalized_query in haystack:
        score += 20
    if normalized_query and normalized_query in body:
        score += 12
    for token in tokens:
        weight = max(1, min(6, len(token) - 1))
        if token in title:
            score += 5 * weight
        elif token in tags:
            score += 4 * weight
        elif token in summary:
            score += 3 * weight
        elif token in category:
            score += 2 * weight
        elif token in body:
            score += 1 * weight
    return score


def search_questions(
    query: str,
    limit: int = 5,
    group: str = "",
    qtype: str = "",
) -> list[dict]:
    """按关键词检索题目；返回原 dict，方便上层继续格式化。"""
    normalized_query = _norm(query)
    wanted_group = _norm(group)
    wanted_type = _norm(qtype)
    safe_limit = max(1, min(int(limit or 5), 10))

    candidates = []
    if normalized_query:
        tokens = _query_tokens(normalized_query)
        for question in questions():
            if wanted_group and _norm(question.get("group")) != wanted_group:
                continue
            if wanted_type and _norm(question.get("type")) != wanted_type:
                continue
            score = _score_question(question, normalized_query, tokens)
            if score > 0:
                candidates.append((score, question))
    else:
        candidates = [(0, question) for question in questions()]
        if wanted_group:
            candidates = [(s, q) for s, q in candidates if _norm(q.get("group")) == wanted_group]
        if wanted_type:
            candidates = [(s, q) for s, q in candidates if _norm(q.get("type")) == wanted_type]

    candidates.sort(
        key=lambda pair: (
            -pair[0],
            str(pair[1].get("id") or ""),
        )
    )
    return [item for _, item in candidates[:safe_limit]]


def get_question(
    question_id: str = "",
    title: str = "",
    extra_questions: tuple[dict, ...] | list[dict] | None = None,
) -> dict | None:
    """按题号优先、标题其次取单题。"""
    normalized_id = _norm(question_id)
    normalized_title = _norm(title)
    pool = _with_extra_questions(extra_questions) + questions()
    if normalized_id:
        for question in pool:
            if _norm(question.get("id")) == normalized_id:
                return question
    if normalized_title:
        exact = next(
            (q for q in pool if _norm(q.get("title")) == normalized_title),
            None,
        )
        if exact:
            return exact
        contains = next(
            (q for q in pool if normalized_title in _norm(q.get("title"))),
            None,
        )
        if contains:
            return contains
    return None


def format_question(question: dict, include_answer: bool = True, answer_limit: int = 5200) -> str:
    qid = str(question.get("id") or "")
    title = str(question.get("title") or "")
    qtype = _TYPE_LABELS.get(str(question.get("type") or ""), str(question.get("type") or ""))
    lines = [
        f"题号：{qid}",
        f"标题：{title}",
        f"分组：{question.get('groupLabel') or question.get('group') or ''}",
        f"类型：{qtype}｜难度：{question.get('difficulty') or ''}｜来源：{question.get('source') or ''}",
    ]
    if question.get("chapter"):
        lines.append(f"章节：{question.get('chapter')}")
    if question.get("bookId") and question.get("bookPage"):
        lines.append(f"原书：书{question.get('bookId')} p.{question.get('bookPage')}")
    lines.append("")
    lines.append("题干：")
    lines.append(str(question.get("question") or ""))
    if question.get("contextNote"):
        lines.append("")
        lines.append("题干指代说明：")
        lines.append(str(question.get("contextNote")))
    try:
        from app.services.interview_projects import format_project_profile, profile_for_question

        project_profile = profile_for_question(question)
    except Exception:  # noqa: BLE001 - 项目档案读取失败不影响普通题库讲解
        project_profile = None
    if project_profile:
        lines.append("")
        lines.append("我的项目真实状态（回答项目细节时以此为准，不能吹的边界必须保留）：")
        lines.append(format_project_profile(project_profile))
    rubric = question.get("rubric") or []
    if rubric:
        lines.append("")
        lines.append("评分点：")
        lines.extend(f"- {item}" for item in rubric)
    follow_ups = question.get("followUps") or []
    if follow_ups:
        lines.append("")
        lines.append("常见追问：")
        lines.extend(f"- {item}" for item in follow_ups)
    if include_answer:
        oral_answer = str(question.get("oralAnswer") or "").strip()
        study_answer = str(question.get("answer") or "").strip()
        if oral_answer and oral_answer != study_answer:
            lines.append("")
            lines.append("面试口述版（模拟面试/计划优先使用）：")
            lines.append(_truncate(oral_answer, max(200, int(answer_limit))))
            lines.append("")
            lines.append("学习详解（仅在用户要求展开/学习时使用）：")
            lines.append(_truncate(study_answer, max(200, int(answer_limit))))
        else:
            lines.append("")
            lines.append("参考答案（题库原文）：")
            lines.append(_truncate(study_answer, max(200, int(answer_limit))))
    tags = question.get("tags") or []
    if tags:
        lines.append("")
        lines.append("标签：" + " / ".join(str(item) for item in tags))
    return "\n".join(lines).strip()


def format_question_brief(question: dict, stem_limit: int = 180) -> str:
    qid = str(question.get("id") or "")
    qtype = _TYPE_LABELS.get(str(question.get("type") or ""), str(question.get("type") or ""))
    title = str(question.get("title") or "")
    stem = _truncate(str(question.get("question") or ""), stem_limit).replace("\n", " ")
    tags = " / ".join(str(item) for item in (question.get("tags") or [])[:3])
    project_id = str(question.get("projectId") or "").strip()
    return (
        f"- {qid}｜{title}｜{qtype}｜{question.get('difficulty') or ''}"
        + (f"｜项目：{project_id}" if project_id else "")
        + f"｜题干：{stem}"
        + (f"｜标签：{tags}" if tags else "")
    )


def search_knowledge(query: str, limit: int = 3) -> list[dict]:
    normalized_query = _norm(query)
    safe_limit = max(1, min(int(limit or 3), 6))
    if not normalized_query:
        return list(knowledge_articles()[:safe_limit])
    tokens = _query_tokens(normalized_query)
    scored = [
        (_score_article(article, normalized_query, tokens), article)
        for article in knowledge_articles()
    ]
    scored = [(score, article) for score, article in scored if score > 0]
    scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("id") or "")))
    return [article for _, article in scored[:safe_limit]]


def format_knowledge(article: dict, body_limit: int = 2400) -> str:
    lines = [
        f"《{article.get('title') or ''}》",
        f"分类：{article.get('category') or ''}｜阅读约 {article.get('readingMinutes') or 0} 分钟",
    ]
    if article.get("summary"):
        lines.append("摘要：" + str(article.get("summary")))
    tags = article.get("tags") or []
    if tags:
        lines.append("标签：" + " / ".join(str(item) for item in tags))
    if article.get("body"):
        lines.append("")
        lines.append("正文节选：")
        lines.append(_truncate(str(article.get("body")), max(400, int(body_limit))))
    sources = article.get("sources") or []
    if sources:
        lines.append("")
        lines.append("来源：")
        for source in sources[:4]:
            lines.append(f"- {source.get('title') or ''} {source.get('url') or ''}".strip())
    return "\n".join(lines).strip()
