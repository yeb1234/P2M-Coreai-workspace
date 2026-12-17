#!/usr/bin/env python3
"""Strata 本地 LLM 压测脚本（P2 / Qwen4-35B-A3B）。

设计目标：按 P2 真实业务负载给本地 OpenAI 兼容端点做“验收级压力测试”，
而不是只发一句“你好”。覆盖：
- 短问答 / 流式首 token / 关闭思考链
- 结构化 JSON 抽取
- 面试题批量生成（长输出）
- 约 30k token 长上下文检索（头/中/尾三处 needle）
- 多轮对话记忆
- 连续串行 soak
- 3 路并发 + 事后恢复探活

只用标准库，Windows / Linux 都可直接运行：
    python ops/scripts/strata_llm_stress.py --model qwen4-35b-a3b-gsq-rco-q3_k_xxs

默认把原始结果写到 `.tmp/strata_llm_stress_<timestamp>.json`（已 gitignore）。
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def estimate_tokens_usage(data: dict) -> dict:
    usage = data.get("usage") or {}
    details = usage.get("completion_tokens_details") or {}
    return {
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "total_tokens": usage.get("total_tokens"),
        "reasoning_tokens": details.get("reasoning_tokens"),
        "cached_tokens": (usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
    }


def strip_json_text(text: str) -> str:
    t = (text or "").strip()
    if t.startswith("```"):
        lines = t.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        t = "\n".join(lines).strip()
    return t


def parse_json_output(text: str):
    """与 backend/app/services/interview_plan.py:parse_json_object 同口径的宽松解析。

    模型偶发输出尾随逗号、字符串内换行或前后解释；应用层已容忍这些格式问题，
    压测必须按应用真实解析链路判定，而不是用严格 json.loads 误杀。
    真正截断（finish_reason=length）仍由单独检查判失败。
    """
    t = strip_json_text(text)
    if not t:
        raise ValueError("空输出")
    for strict in (True, False):
        try:
            return json.loads(t, strict=strict)
        except Exception:
            pass
    start = min([i for i in (t.find("{"), t.find("[")) if i >= 0], default=-1)
    end = max(t.rfind("}"), t.rfind("]"))
    if start >= 0 and end > start:
        candidate = t[start : end + 1]
        import re
        candidate = re.sub(r",(\s*[}\]])", r"\1", candidate)
        for strict in (True, False):
            try:
                return json.loads(candidate, strict=strict)
            except Exception:
                pass
    raise ValueError("模型返回的 JSON 不合法")


def chat_request(
    base_url: str,
    model: str,
    messages: list[dict],
    *,
    max_tokens: int = 256,
    temperature: float = 0.2,
    timeout: float = 300.0,
    disable_thinking: bool = True,
) -> dict:
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
    }
    if disable_thinking:
        payload["chat_template_kwargs"] = {"enable_thinking": False}
        payload["reasoning_effort"] = "none"
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        elapsed = time.perf_counter() - started
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        usage = estimate_tokens_usage(data)
        comp = usage.get("completion_tokens") or 0
        return {
            "ok": True,
            "http_status": 200,
            "elapsed_s": round(elapsed, 3),
            "tok_s": round(comp / elapsed, 2) if elapsed > 0 and comp else None,
            "finish_reason": choice.get("finish_reason"),
            "content": msg.get("content") or "",
            "reasoning_content": msg.get("reasoning_content"),
            "usage": usage,
        }
    except urllib.error.HTTPError as exc:
        elapsed = time.perf_counter() - started
        body = exc.read().decode("utf-8", "ignore")[:500]
        return {
            "ok": False,
            "http_status": exc.code,
            "elapsed_s": round(elapsed, 3),
            "error": f"HTTP {exc.code}: {body}",
        }
    except Exception as exc:  # noqa: BLE001
        elapsed = time.perf_counter() - started
        return {
            "ok": False,
            "http_status": None,
            "elapsed_s": round(elapsed, 3),
            "error": f"{type(exc).__name__}: {exc}",
        }


def stream_chat_request(
    base_url: str,
    model: str,
    messages: list[dict],
    *,
    max_tokens: int = 256,
    temperature: float = 0.2,
    timeout: float = 300.0,
    disable_thinking: bool = True,
) -> dict:
    """流式请求，记录首内容 token 延迟（TTFT）与端到端耗时。"""
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": True,
    }
    if disable_thinking:
        payload["chat_template_kwargs"] = {"enable_thinking": False}
        payload["reasoning_effort"] = "none"
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    started = time.perf_counter()
    first_content_s = None
    chunks = 0
    text_parts: list[str] = []
    finish_reason = None
    usage = None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "ignore").strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    obj = json.loads(data_str)
                except Exception:
                    continue
                if obj.get("usage"):
                    usage = obj.get("usage")
                for ch in obj.get("choices") or []:
                    if ch.get("finish_reason"):
                        finish_reason = ch.get("finish_reason")
                    delta = ch.get("delta") or {}
                    piece = delta.get("content")
                    if piece:
                        if first_content_s is None:
                            first_content_s = time.perf_counter() - started
                        chunks += 1
                        text_parts.append(piece)
        elapsed = time.perf_counter() - started
        text = "".join(text_parts)
        est_tokens = (
            (usage or {}).get("completion_tokens")
            or (usage or {}).get("total_tokens")
            or max(1, len(text) // 2)
        )
        decode_s = (elapsed - first_content_s) if first_content_s else None
        return {
            "ok": True,
            "http_status": 200,
            "elapsed_s": round(elapsed, 3),
            "ttft_s": round(first_content_s, 3) if first_content_s else None,
            "decode_tok_s": round(est_tokens / decode_s, 2) if decode_s and decode_s > 0 else None,
            "chunks": chunks,
            "finish_reason": finish_reason,
            "content": text,
            "usage": usage,
        }
    except Exception as exc:  # noqa: BLE001
        elapsed = time.perf_counter() - started
        return {
            "ok": False,
            "http_status": getattr(exc, "code", None),
            "elapsed_s": round(elapsed, 3),
            "error": f"{type(exc).__name__}: {exc}",
        }


def model_list(base_url: str, timeout: float = 10.0) -> dict:
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(f"{base_url.rstrip('/')}/models", timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        ids = []
        for item in data.get("data") or []:
            ids.append(
                {
                    "id": item.get("id"),
                    "status": (item.get("status") or {}).get("value")
                    if isinstance(item.get("status"), dict)
                    else item.get("status"),
                    "context_length": item.get("context_length"),
                }
            )
        return {"ok": True, "elapsed_s": round(time.perf_counter() - started, 3), "models": ids}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "elapsed_s": round(time.perf_counter() - started, 3), "error": str(exc)}


def summarize_run(name: str, result: dict, checks: list[tuple[str, bool, str]] | None = None) -> dict:
    entry = {"name": name, **{k: v for k, v in result.items() if k not in ("content", "reasoning_content")}}
    if "content" in result:
        entry["content_chars"] = len(result.get("content") or "")
        entry["content_preview"] = (result.get("content") or "")[:120]
    if checks is not None:
        entry["checks"] = [{"name": c[0], "ok": bool(c[1]), "detail": c[2]} for c in checks]
        entry["passed"] = all(c[1] for c in checks)
    else:
        entry["passed"] = bool(result.get("ok"))
    return entry


def run_all(args: argparse.Namespace) -> dict:
    base = args.base_url.rstrip("/")
    model = args.model
    if not model:
        listed = model_list(base)
        loaded = [m["id"] for m in listed.get("models", []) if m.get("status") == "loaded"]
        if not loaded:
            raise SystemExit(f"没有找到 loaded 状态的 Strata 模型：{listed}")
        model = loaded[0]

    report: dict = {
        "started_at": now_iso(),
        "base_url": base,
        "model": model,
        "disable_thinking": True,
        "scenarios": [],
        "stage_health": [],
        "errors": [],
        "passed": True,
    }

    def record(name: str, result: dict, checks: list[tuple[str, bool, str]] | None = None):
        entry = summarize_run(name, result, checks)
        report["scenarios"].append(entry)
        if not entry.get("passed"):
            report["passed"] = False
            if not result.get("ok"):
                report["errors"].append({"scenario": name, "error": result.get("error")})
        ok = result.get("ok")
        status = "PASS" if entry.get("passed") else "FAIL"
        extra = ""
        if ok:
            extra = f"elapsed={result.get('elapsed_s')}s tok_s={result.get('tok_s')}"
        else:
            extra = f"error={str(result.get('error'))[:200]}"
        print(f"[{status}] {name} {extra}")
        return entry

    def health(stage: str):
        item = {"stage": stage, **model_list(base)}
        report["stage_health"].append(item)
        print(f"[HEALTH] {stage} ok={item['ok']} models={item.get('models')}")

    health("start")

    # 1. 短问答
    r = chat_request(
        base, model,
        [{"role": "user", "content": "只回复两个字：在线"}],
        max_tokens=32, temperature=0,
    )
    checks = [
        ("http_ok", bool(r.get("ok")), str(r.get("error") or "")),
        ("answer_online", "在线" in (r.get("content") or ""), (r.get("content") or "")[:80]),
        ("thinking_off", (r.get("usage", {}).get("reasoning_tokens") in (0, None)), str(r.get("usage"))),
    ]
    record("01_short_chat", r, checks)

    # 2. 流式输出
    r = stream_chat_request(
        base, model,
        [{"role": "user", "content": "用三句话说明 FastAPI 的三个核心特点，每句一个要点。"}],
        max_tokens=220, temperature=0.2,
    )
    checks = [
        ("http_ok", bool(r.get("ok")), str(r.get("error") or "")),
        ("has_content", len(r.get("content") or "") > 30, f"chars={len(r.get('content') or '')}"),
        ("has_ttft", r.get("ttft_s") is not None, str(r.get("ttft_s"))),
    ]
    record("02_stream_chat", r, checks)

    # 3. JSON 抽取
    jd_text = (
        "【岗位】高级 AI Agent FDE 工程师；【公司】深圳某智能制造科技公司；【城市】深圳；"
        "薪资 25-40K·14薪；要求 3 年以上 Python/FastAPI 经验，熟悉 LangGraph、RAG、PostgreSQL，"
        "能接受客户现场交付，有制造业 MES 经验优先。"
    )
    prompt = (
        "从下面的招聘信息中抽取字段，只输出一个合法 JSON 对象，不要 markdown 代码块，不要解释。\n"
        "JSON 必须包含: company(string), role(string), city(string), salary_min_k(number), "
        "salary_max_k(number), skills(array of string)。\n\n" + jd_text
    )
    r = chat_request(base, model, [{"role": "user", "content": prompt}], max_tokens=300, temperature=0)
    parsed = None
    parse_err = ""
    if r.get("ok"):
        try:
            parsed = parse_json_output(r.get("content") or "")
        except Exception as exc:  # noqa: BLE001
            parse_err = str(exc)
    checks = [
        ("http_ok", bool(r.get("ok")), str(r.get("error") or "")),
        ("json_valid", isinstance(parsed, dict), parse_err or str(type(parsed).__name__)),
        ("fields_present", bool(isinstance(parsed, dict) and {"company", "role", "city", "salary_min_k", "salary_max_k", "skills"} <= set(parsed)), str(list(parsed.keys()) if isinstance(parsed, dict) else parsed)),
        ("skills_nonempty", bool(isinstance(parsed, dict) and isinstance(parsed.get("skills"), list) and len(parsed["skills"]) >= 3), str(parsed.get("skills") if isinstance(parsed, dict) else None)),
    ]
    record("03_json_extraction", r, checks)

    # 4. 面试题批量生成（接近出题 Agent 的 JSON 结构，规模缩小到 10 题）
    prompt = (
        "你是 AI Agent FDE 面试官。请围绕「制造业 FDE 现场交付」生成 10 道面试题，"
        "只输出合法 JSON，不要代码块，不要额外解释。格式："
        '{"questions":[{"question":"主问题，60-80字","answer":"参考答案，120字以内",'
        '"followUps":["追问1","追问2"],"difficulty":"easy|medium|hard"}]}。'
        "题目要覆盖 Agent 落地、数据接入、权限与安全、客户沟通、排障与验收，避免重复主题。"
    )
    r = chat_request(base, model, [{"role": "user", "content": prompt}], max_tokens=3000, temperature=0.3)
    parsed = None
    parse_err = ""
    strict_ok = False
    if r.get("ok"):
        try:
            json.loads(strip_json_text(r.get("content") or ""))
            strict_ok = True
        except Exception:
            strict_ok = False
        try:
            parsed = parse_json_output(r.get("content") or "")
        except Exception as exc:  # noqa: BLE001
            parse_err = str(exc)
    r["strict_json_ok"] = strict_ok
    qs = parsed.get("questions") if isinstance(parsed, dict) else None
    checks = [
        ("http_ok", bool(r.get("ok")), str(r.get("error") or "")),
        ("json_valid", isinstance(parsed, dict), parse_err or str(type(parsed).__name__)),
        ("question_count", isinstance(qs, list) and len(qs) >= 8, f"count={len(qs) if isinstance(qs, list) else None}"),
        ("question_fields", all(isinstance(q, dict) and all(k in q for k in ("question", "answer", "followUps", "difficulty")) for q in (qs or [])), f"checked={len(qs or [])}"),
        ("not_truncated", r.get("finish_reason") != "length", str(r.get("finish_reason"))),
    ]
    record("04_interview_questions_json", r, checks)

    # 5. 约 30k token 长上下文 needle 检索
    filler = (
        "系统运行日志片段：服务状态正常，检索链路命中缓存，队列任务按序完成，"
        "客户现场数据采集与工单回传均无异常。"
    )
    unit = filler * 4
    target_chars = args.long_context_chars
    repeat = max(10, target_chars // len(unit))
    parts = [unit * (repeat // 3)]
    parts.append("\n【关键记录 BETA】隐藏编号是 P2-BETA-4826，请记住它。\n")
    parts.append(unit * (repeat // 3))
    parts.append("\n【关键记录 GAMMA】隐藏编号是 P2-GAMMA-9561，请记住它。\n")
    parts.append(unit * (repeat - 2 * (repeat // 3)))
    long_text = "\n【关键记录 ALPHA】隐藏编号是 P2-ALPHA-7319，请记住它。\n" + "".join(parts)
    long_prompt = (
        "阅读下面的长材料，找出开头 ALPHA、中间 BETA、结尾 GAMMA 三处隐藏编号，"
        "只输出合法 JSON：{\"alpha\":\"...\",\"beta\":\"...\",\"gamma\":\"...\"}，不要解释。\n\n"
        + long_text
    )
    r = chat_request(base, model, [{"role": "user", "content": long_prompt}], max_tokens=128, temperature=0, timeout=args.timeout)
    parsed = None
    parse_err = ""
    if r.get("ok"):
        try:
            parsed = parse_json_output(r.get("content") or "")
        except Exception as exc:  # noqa: BLE001
            parse_err = str(exc)
    got = json.dumps(parsed, ensure_ascii=False) if isinstance(parsed, dict) else (r.get("content") or "")
    checks = [
        ("http_ok", bool(r.get("ok")), str(r.get("error") or "")),
        ("prompt_ge_10k", (r.get("usage", {}).get("prompt_tokens") or 0) >= 10000, f"prompt_tokens={r.get('usage', {}).get('prompt_tokens')}"),
        ("alpha_found", "P2-ALPHA-7319" in got, got[:160]),
        ("beta_found", "P2-BETA-4826" in got, got[:160]),
        ("gamma_found", "P2-GAMMA-9561" in got, got[:160]),
    ]
    record("05_long_context_needle", r, checks)

    # 6. 长输出持续生成
    prompt = "写一篇约 800 字的技术说明，主题：本地 35B MoE 模型在中小企业客户现场做 Agent 推理的取舍。要求分点、有工程细节。"
    r = chat_request(base, model, [{"role": "user", "content": prompt}], max_tokens=1200, temperature=0.3, timeout=args.timeout)
    checks = [
        ("http_ok", bool(r.get("ok")), str(r.get("error") or "")),
        ("completion_ge_500", (r.get("usage", {}).get("completion_tokens") or 0) >= 500, f"completion_tokens={r.get('usage', {}).get('completion_tokens')}"),
        ("content_chars", len(r.get("content") or "") >= 500, f"chars={len(r.get('content') or '')}"),
    ]
    record("06_long_generation", r, checks)

    # 7. 多轮对话记忆
    messages = [{"role": "system", "content": "你是项目助理，回答简洁准确。"}]
    r = chat_request(
        base, model,
        messages + [{"role": "user", "content": "记住两个项目参数：项目代号「青岚」，交付城市「深圳」，上线日期「2027-01-15」。回复已记住。"}],
        max_tokens=96, temperature=0,
    )
    ok_turn = bool(r.get("ok"))
    if ok_turn:
        messages += [{"role": "user", "content": "记住两个项目参数：项目代号「青岚」，交付城市「深圳」，上线日期「2027-01-15」。回复已记住。"}]
        messages += [{"role": "assistant", "content": r.get("content") or "已记住。"}]
        r = chat_request(
            base, model,
            messages + [{"role": "user", "content": "这个项目的交付城市和上线日期分别是什么？请用一行回答。"}],
            max_tokens=128, temperature=0,
        )
    content = r.get("content") or ""
    checks = [
        ("http_ok", bool(r.get("ok")), str(r.get("error") or "")),
        ("city_recalled", "深圳" in content, content[:120]),
        ("date_recalled", "2027-01-15" in content or "2027年1月15日" in content, content[:120]),
    ]
    record("07_multi_turn_memory", r, checks)

    # 8. 连续串行 soak（8 轮，模拟真实用户连续点击/连续出题）
    soak_results = []
    prompts = [
        ("用 3 句话解释 RAG 的基本流程。", 220),
        ("把这句话抽取为 JSON：深圳 25-40K 招 AI Agent FDE，要求 Python 和 FastAPI。字段 role/city/salary/skills。", 220),
        ("给出一条排查 FastAPI 接口 502 的检查顺序，最多 5 步。", 260),
        ("用表格对比 PostgreSQL 与 Redis 在 Agent 系统里的职责，3 行以内。", 260),
        ("写一个 Python 函数，判断字符串是否是回文，只输出代码。", 220),
        ("总结你应该如何向制造业老板解释 Agent 不能替代确定性规则。", 260),
        ("列出 5 个 AI Agent FDE 现场交付常见风险。", 260),
        ("用一句话回答：本地 LLM 断网时应该如何降级？", 160),
    ]
    for i, (p, mt) in enumerate(prompts, 1):
        rr = chat_request(base, model, [{"role": "user", "content": p}], max_tokens=mt, temperature=0.2)
        soak_results.append(rr)
        print(f"  soak {i}/{len(prompts)} ok={rr.get('ok')} elapsed={rr.get('elapsed_s')}s tok_s={rr.get('tok_s')}")
    elapsed_list = [x["elapsed_s"] for x in soak_results if x.get("ok")]
    soak = {
        "ok": all(x.get("ok") for x in soak_results),
        "count": len(soak_results),
        "ok_count": sum(1 for x in soak_results if x.get("ok")),
        "total_s": round(sum(x.get("elapsed_s", 0) for x in soak_results), 3),
        "avg_s": round(statistics.mean(elapsed_list), 3) if elapsed_list else None,
        "p95_s": round(sorted(elapsed_list)[int(len(elapsed_list) * 0.95) - 1], 3) if elapsed_list else None,
        "tok_s_avg": round(statistics.mean([x["tok_s"] for x in soak_results if x.get("tok_s")]), 2) if elapsed_list else None,
        "runs": [
            {
                "ok": x.get("ok"),
                "elapsed_s": x.get("elapsed_s"),
                "tok_s": x.get("tok_s"),
                "finish_reason": x.get("finish_reason"),
                "error": x.get("error"),
            }
            for x in soak_results
        ],
    }
    record("08_sequential_soak", soak, [
        ("all_ok", soak["ok"] and soak["ok_count"] == soak["count"], f"{soak['ok_count']}/{soak['count']}"),
        ("avg_under_20s", soak["avg_s"] is not None and soak["avg_s"] < 20, f"avg={soak['avg_s']}s"),
    ])

    # 9. 3 路并发（本地模型在应用内是串行，但服务端要有并发余量）
    concurrency = args.concurrency
    def one_concurrent(i: int) -> dict:
        return chat_request(
            base, model,
            [{"role": "user", "content": f"请用 4 条要点说明本地 LLM 生产部署要注意什么。编号 {i}。"}],
            max_tokens=220, temperature=0.2, timeout=args.timeout,
        )

    wall_start = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        results = list(pool.map(one_concurrent, range(1, concurrency + 1)))
    wall_s = time.perf_counter() - wall_start
    conc = {
        "ok": all(x.get("ok") for x in results),
        "concurrency": concurrency,
        "ok_count": sum(1 for x in results if x.get("ok")),
        "wall_s": round(wall_s, 3),
        "latencies_s": [x.get("elapsed_s") for x in results],
        "tok_s": [x.get("tok_s") for x in results],
        "errors": [x.get("error") for x in results if x.get("error")],
    }
    record("09_concurrent_requests", conc, [
        ("all_ok", conc["ok"] and conc["ok_count"] == concurrency, f"{conc['ok_count']}/{concurrency}"),
        ("no_5xx", all((x.get("http_status") or 200) < 500 for x in results), str(conc["errors"])),
    ])

    # 10. 并发后恢复探活
    r = chat_request(base, model, [{"role": "user", "content": "只回复：恢复"}], max_tokens=32, temperature=0, timeout=120)
    record("10_recovery_probe", r, [
        ("http_ok", bool(r.get("ok")), str(r.get("error") or "")),
        ("answer_recovery", "恢复" in (r.get("content") or ""), (r.get("content") or "")[:80]),
    ])
    health("end")

    report["finished_at"] = now_iso()
    report["summary"] = {
        "total_scenarios": len(report["scenarios"]),
        "passed": sum(1 for x in report["scenarios"] if x.get("passed")),
        "failed": sum(1 for x in report["scenarios"] if not x.get("passed")),
    }
    report["passed"] = report["passed"] and report["summary"]["failed"] == 0
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Strata 本地 LLM 压测")
    ap.add_argument("--base-url", default="http://127.0.0.1:47832/v1")
    ap.add_argument("--model", default="", help="默认自动取 /v1/models 中 loaded 的模型")
    ap.add_argument("--timeout", type=float, default=300.0, help="长上下文/长输出单请求超时秒数")
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--long-context-chars", type=int, default=48000, help="长上下文材料字符数（约 25-35k tokens）")
    ap.add_argument("--out-dir", default=str(Path(".tmp")))
    args = ap.parse_args()

    report = run_all(args)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_path = out_dir / f"strata_llm_stress_{stamp}.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nRESULT {'PASS' if report['passed'] else 'FAIL'} "
          f"{report['summary']['passed']}/{report['summary']['total_scenarios']} -> {out_path}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())