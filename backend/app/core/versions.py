"""统一版本口径：产品、缓存、日志、出题提示词与结果结构。

产品版本以 `frontend/package.json` 为准；后端容器里通常只有 backend 目录，
因此读取不到时回退到 `FALLBACK_APP_VERSION`（由单测保证与 package.json 一致）。
其它版本号都从本模块取，禁止在业务代码里再散落硬编码字符串。
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

# 与 frontend/package.json 同步；容器镜像无前端目录时作为兜底。
FALLBACK_APP_VERSION = "7.7.4"

# 缓存 key 结构变更时递增，保证旧 key 自然失效。
API_CACHE_SCHEMA_VERSION = "v1"
OBJECT_CACHE_SCHEMA_VERSION = "v1"

# 跨域事件日志 / 任务日志结构版本。
EVENT_LOG_SCHEMA_VERSION = "v1"
JOB_LOG_SCHEMA_VERSION = "v1"

# 出题提示词版本：改 _plan_prompt / _jd_prompt / 外部分段提示后必须递增。
INTERVIEW_PLAN_PROMPT_VERSION = "ip-plan-2026.12.17.4"
INTERVIEW_JD_PROMPT_VERSION = "ip-jd-2026.12.16.2"
# 生成结果 JSON 结构版本：改结果字段契约后递增。
INTERVIEW_RESULT_SCHEMA_VERSION = "1"


def _frontend_package_version() -> str:
    root = Path(__file__).resolve().parents[3]
    package = root / "frontend" / "package.json"
    try:
        data = json.loads(package.read_text(encoding="utf-8"))
        version = str(data.get("version") or "").strip()
        if version:
            return version[:32]
    except Exception:  # noqa: BLE001 —— 读不到就走兜底
        pass
    return ""


@lru_cache(maxsize=1)
def app_version() -> str:
    for env_name in ("P2_APP_VERSION", "APP_VERSION"):
        env_value = (os.getenv(env_name) or "").strip()
        if env_value:
            return env_value[:32]
    return _frontend_package_version() or FALLBACK_APP_VERSION


def prompt_version(kind: str) -> str:
    return INTERVIEW_JD_PROMPT_VERSION if kind == "jd" else INTERVIEW_PLAN_PROMPT_VERSION


def version_payload() -> dict[str, str]:
    return {
        "appVersion": app_version(),
        "apiCacheSchema": API_CACHE_SCHEMA_VERSION,
        "objectCacheSchema": OBJECT_CACHE_SCHEMA_VERSION,
        "eventLogSchema": EVENT_LOG_SCHEMA_VERSION,
        "jobLogSchema": JOB_LOG_SCHEMA_VERSION,
        "interviewPlanPrompt": INTERVIEW_PLAN_PROMPT_VERSION,
        "interviewJdPrompt": INTERVIEW_JD_PROMPT_VERSION,
        "interviewResultSchema": INTERVIEW_RESULT_SCHEMA_VERSION,
    }