"""长期记忆的轻量冲突检测。

这里刻意不上向量，也不调 LLM：
- 记忆条目通常只有几十到两三百条，O(n²) 的字符相似度完全够用；
- 冲突检测只是「提醒人去核对」，不是自动合并。误报比漏报便宜；
- 不引入额外依赖，`difflib.SequenceMatcher` 对中文按字符比较已经够稳定。

规则：
1. 只比较同 kind、未删除、未否定的条目；
2. 完全相同的内容视为重复，不标冲突（去重由写入路径负责）；
3. 归一化后相似度 >= 0.62 视为「可能冲突」；
4. 相似度 >= 0.88 提示「高度接近，可能重复或相反表述」。
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Iterable

from app.models import MemoryItem

# 中文标点、空白、Markdown 符号对语义没有贡献，先去掉再比。
_NOISE_RE = re.compile(
    r"[\s，。！？、；：,.!?;:'\"“”‘’（）()\[\]【】<>《》/\\|+\-—_=*#~`]+"
)

CONFLICT_THRESHOLD = 0.62
NEAR_DUPLICATE_THRESHOLD = 0.88


def normalize_content(text: str) -> str:
    return _NOISE_RE.sub("", (text or "").strip().lower())


def content_similarity(left: str, right: str) -> float:
    """0~1 的字符级相似度。先做长度剪枝，避免长文本全量比对。"""
    a = normalize_content(left)
    b = normalize_content(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    longest = max(len(a), len(b))
    shortest = min(len(a), len(b))
    if shortest / longest < 0.45:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def is_active_for_conflict(item: MemoryItem) -> bool:
    return (
        not item.superseded_by
        and (item.status or "confirmed") in ("pending", "confirmed")
    )


def conflict_reason(similarity: float) -> str:
    if similarity >= NEAR_DUPLICATE_THRESHOLD:
        return "表述高度接近，可能重复或存在相反说法"
    return "同类型且主题接近，可能冲突"


def conflict_pairs(items: Iterable[MemoryItem]) -> dict[str, list[tuple[MemoryItem, float]]]:
    """返回 {item_id: [(另一条, 相似度), ...]}。"""
    active = [item for item in items if is_active_for_conflict(item)]
    by_id: dict[str, list[tuple[MemoryItem, float]]] = {}
    for index, left in enumerate(active):
        for right in active[index + 1:]:
            if left.kind != right.kind:
                continue
            if (left.content or "").strip() == (right.content or "").strip():
                continue
            score = content_similarity(left.content, right.content)
            if score < CONFLICT_THRESHOLD:
                continue
            by_id.setdefault(left.id, []).append((right, score))
            by_id.setdefault(right.id, []).append((left, score))
    for item_id in by_id:
        by_id[item_id].sort(key=lambda pair: pair[1], reverse=True)
    return by_id


def conflict_ids_for(item_id: str, pairs: dict[str, list[tuple[MemoryItem, float]]]) -> list[str]:
    return [other.id for other, _ in pairs.get(item_id, [])]
