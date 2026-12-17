"""回答正文里的《视频标题》反向匹配视频表。

模型在正文里写的是自己概括/截断后的标题，例如数据库里是
「27：对你的上级，做到4 点职业准则，就一定能成为职场赢家」，
模型可能写成「27：对你的上级，做到4点职业准则」。旧实现直接用
`ilike %原文%` 查表，空格、标点或后半句一省就匹配不到，标题于是
退化成黑色不可点的普通文字。

这里把匹配拆成两步：
1. 优先在「本轮检索真正命中的视频」里找，避免同名课程选错；
2. 回视频表时按去空白/标点后的标题做包含匹配，再做一次打分选最优。
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

from sqlalchemy import func, or_

from app.models import Video

# 《标题 3:28-03:47》/《标题 194:47》末尾的时长；模型常把它写进书名号里。
_TIME_TAIL_RE = re.compile(
    r"\s*\d{1,2}[:：]\d{2}(?:[:：]\d{2})?"
    r"(?:\s*[-–—~～]\s*\d{1,2}[:：]\d{2}(?:[:：]\d{2})?)?\s*$"
)
_BRACKET_TITLE_RE = re.compile(r"《([^》]{2,120})》")
_SPLIT_RE = re.compile(
    r"[\s_\-—–·•,，。.!！?？:：;；、'\"“”‘’（）()【】\[\]《》<>|/\\]+"
)


def normalize_video_title(value: str) -> str:
    """比较用的标题归一化：全半角、大小写、空白、标点差异都不算差异。"""
    text = unicodedata.normalize("NFKC", str(value or "")).lower()
    return _SPLIT_RE.sub("", text)


def score_title_match(candidate: str, title: str) -> float:
    """候选标题与真实标题的匹配分；0 表示不匹配，100 表示完全一致。"""
    c = normalize_video_title(candidate)
    t = normalize_video_title(title)
    if not c or not t:
        return 0.0
    if c == t:
        return 100.0
    if c in t:
        # 太短的「《AI》」「《01》」容易误伤无关课程，宁可保持普通文字。
        if len(c) < 3:
            return 0.0
        return 70.0 + 30.0 * (len(c) / len(t))
    if t in c:
        if len(t) < 3:
            return 0.0
        return 60.0 + 25.0 * (len(t) / len(c))
    # 模型偶尔会改一两个字/顺序，长标题给一次保守的相似度兜底。
    if len(c) >= 6 and len(t) >= 6:
        ratio = SequenceMatcher(None, c, t).ratio()
        if ratio >= 0.88:
            return 55.0 + 35.0 * ratio
    return 0.0


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _candidate_terms(candidate: str) -> list[str]:
    """从候选标题取回表查询用的锚点，避免全表扫描也避免空泛短词。"""
    normalized = unicodedata.normalize("NFKC", str(candidate or "")).lower()
    pieces = [p for p in _SPLIT_RE.split(normalized) if len(p) >= 2 and not p.isdigit()]
    pieces.sort(key=len, reverse=True)
    terms: list[str] = []
    for piece in pieces[:3]:
        if piece not in terms:
            terms.append(piece)
    return terms


def _pick_best(candidate: str, rows: list[tuple[int, str]], bonus: float = 0.0):
    best = None
    for video_id, title in rows:
        score = score_title_match(candidate, title)
        if score <= 0:
            continue
        key = (score + bonus, -len(normalize_video_title(title)), -int(video_id))
        if best is None or key > best[0]:
            best = (key, int(video_id), title or "")
    return best


def _lookup_video_id(candidate: str, db, trusted: list[tuple[int, str]]) -> int | None:
    # 先信本轮检索真正看过的命中：同一门课有多个分集时，比全库模糊匹配可靠。
    trusted_best = _pick_best(candidate, trusted, bonus=5.0)
    db_best = None

    terms = _candidate_terms(candidate)
    if terms:
        compact_title = func.replace(func.replace(Video.title, " ", ""), "\u3000", "")
        filters = []
        for term in terms:
            escaped = _escape_like(term)
            filters.append(Video.title.ilike(f"%{escaped}%", escape="\\"))
            filters.append(compact_title.ilike(f"%{escaped}%", escape="\\"))
        rows = (
            db.query(Video.id, Video.title)
            .filter(or_(*filters))
            .limit(300)
            .all()
        )
        # 数据库里同标题的重复视频很常见，按视频 id 去重后再比。
        unique_rows: list[tuple[int, str]] = []
        seen: set[int] = set()
        for video_id, title in rows:
            if int(video_id) in seen:
                continue
            seen.add(int(video_id))
            unique_rows.append((int(video_id), title or ""))
        db_best = _pick_best(candidate, unique_rows)

    best = trusted_best
    if db_best and (best is None or db_best[0] > best[0]):
        best = db_best
    return best[1] if best else None


def resolve_mentioned_videos(
    answer: str,
    db,
    trusted_videos: list[tuple[int, str]] | None = None,
    *,
    skip_texts: set[str] | None = None,
) -> list[dict]:
    """把正文里的《标题》映射成 `[{text, video_id}]`，供前端渲染可点链接。

    返回项按正文里每段不同写法分别保留：模型可能第一次写全称、后文写简称，
    两者都应能点开同一个视频。

    skip_texts 是调用方历史上已经存过链接的原文写法（含书名号）。读历史消息时
    这些条目无需再回表模糊匹配，避免每打开一次长会话就做一轮 N+1 标题查询。
    """
    raw_titles = _BRACKET_TITLE_RE.findall(answer or "")
    if not raw_titles:
        return []

    trusted: list[tuple[int, str]] = []
    seen_trusted: set[tuple[int, str]] = set()
    for video_id, title in trusted_videos or []:
        try:
            key = (int(video_id), str(title or ""))
        except (TypeError, ValueError):
            continue
        if key in seen_trusted:
            continue
        seen_trusted.add(key)
        trusted.append(key)

    out: list[dict] = []
    seen_texts: set[str] = set()
    for raw in raw_titles:
        text = f"《{raw}》"
        if text in seen_texts or (skip_texts and text in skip_texts):
            continue
        candidate = _TIME_TAIL_RE.sub("", raw).strip()
        if len(candidate) < 2:
            continue
        video_id = _lookup_video_id(candidate, db, trusted)
        if video_id is None:
            continue
        out.append({"text": text, "video_id": video_id})
        seen_texts.add(text)
    return out