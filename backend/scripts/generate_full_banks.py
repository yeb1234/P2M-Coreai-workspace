"""生成四类「超全学习版」静态题库原始 JSON（DeepSeek V4.1 Flash 按路线分批生成）。

用法：
    python backend/scripts/generate_full_banks.py
    python backend/scripts/generate_full_banks.py --probe
    python backend/scripts/generate_full_banks.py --category full-agent-dev
    python backend/scripts/generate_full_banks.py --category full-local-llm
    python backend/scripts/generate_full_banks.py --fresh

要点：
- 四个方向使用各自由浅入深的学习路线（模块 → 难度 → 逻辑依赖），互相独立、题量不同，
  不再套用「每类 6 模块 × 8 题 = 48 题」的机械配额。
- 每个模块按计划题量连续分批生成，所有已生成题目都带入下一批提示词，按
  「同层不重复、跨层可加深」严格避重，并要求每批内由浅入深、逐题承接。
- 失败或超时后重新执行会自动读取 `.ui-audit/full_banks_progress.json` 续跑，
  已完成批次不重做；全部完成后写入 `.ui-audit/full_banks_raw.json`。
- 生成完成后运行 `backend/scripts/import_full_banks.py` 幂等导入前后端题库。
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = ROOT / ".env"
RESUME_SOURCE = ROOT / ".ui-audit" / "payload-deepseek.json"
OUTPUT_PATH = ROOT / ".ui-audit" / "full_banks_raw.json"
PROGRESS_PATH = ROOT / ".ui-audit" / "full_banks_progress.json"
PROBE_PATH = ROOT / ".ui-audit" / "full_banks_probe.json"

BATCH_SIZE = 6
MAX_FOLLOW_UPS = 6
MAX_ANSWER_CHARS = 2000
REQUEST_TIMEOUT_S = 240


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
    """优先读取前端默认的最新简历（与出题页真实口径一致），缺失时退回历史载荷或精简摘要。"""
    plan_defaults = ROOT / "frontend" / "src" / "data" / "interview" / "planDefaults.ts"
    try:
        source = plan_defaults.read_text(encoding="utf-8")
        match = re.search(r"export const DEFAULT_CANDIDATE_RESUME\s*=\s*`([\s\S]*?)`;", source)
        if match:
            resume = match.group(1).strip()
            if len(resume) > 200:
                return resume[:6000]
    except Exception:  # noqa: BLE001
        pass
    try:
        data = json.loads(RESUME_SOURCE.read_text(encoding="utf-8"))
        resume = str(data.get("resume") or "").strip()
        if len(resume) > 200:
            return resume[:6000]
    except Exception:  # noqa: BLE001
        pass
    return (
        "候选人 Enbo：10+ 年澳洲学习与工作经历，Sole Trader 个体商户，Macquarie 通讯工程硕士；"
        "个人项目包括 P12 企业 Harness 研发中台、P12M 制造业六视角原型、P2 灵境学习助手、"
        "P4 多 Agent 商城、P5 企业级知识库、P1 SlimTrack、P7 评测门禁、P10 AI Project Manager、"
        "P02 DeepResearch。"
    )


# 每个模块列出「优先考察点（按讲解顺序）」和计划题量；题量按模块深度设计，三套题库总量各不相同。
CATEGORIES: list[dict[str, Any]] = [
    {
        "id": "full-agent-dev",
        "prefix": "FULL-AD",
        "label": "常规 Agent 开发",
        "role": "AI Agent / LLM 应用开发工程师（偏工程落地）",
        "focus": (
            "面向常规 AI Agent / LLM 应用开发岗位：Prompt 与上下文、RAG、Agent 编排与工具系统、"
            "后端工程化、评测与发布、安全治理，以及结合候选人 P12/P2/P4/P5/P1/P7/P10/P02 项目的真实深挖。"
        ),
        "modules": [
            {
                "no": "01",
                "title": "Agent 基础与 Prompt 上下文工程",
                "target": 10,
                "points": [
                    "Agent 与 Workflow 的选型边界",
                    "Prompt 分层、版本化与输出契约",
                    "上下文窗口预算与裁剪压缩",
                    "会话记忆分层与检索记忆",
                    "结构化输出失败与拒答澄清",
                    "模型选型、温度与推理成本取舍",
                    "Prompt 回归评测与变更归因",
                    "幻觉、不确定性与人机边界",
                ],
            },
            {
                "no": "02",
                "title": "RAG 与知识工程",
                "target": 14,
                "points": [
                    "文档解析与表格扫描件处理",
                    "切分粒度与邻段补全",
                    "Embedding 选型与索引迁移",
                    "BM25、向量与多路召回",
                    "RRF 融合与 Reranker",
                    "查询改写与检索路由",
                    "引用回填与忠实度校验",
                    "知识冲突、时效与版本治理",
                    "ACL 前置过滤与租户隔离",
                    "检索指标与 bad case 归因",
                    "混合检索失败与降级路径",
                    "多轮追问的指代改写",
                    "证据去重与上下文组装",
                    "知识库增量更新与重建",
                ],
            },
            {
                "no": "03",
                "title": "Agent 架构与工具系统",
                "target": 14,
                "points": [
                    "ReAct 循环与空转终止",
                    "任务分解、依赖与并行",
                    "并行工具调用与结果汇聚",
                    "工具 Schema 与 MCP 设计",
                    "工具选择错误与参数修复",
                    "工具超时、重试与幂等",
                    "读写分离、确认门与 HITL",
                    "工具权限、最小授权与审计",
                    "多 Agent 协作与冲突合并",
                    "并发取消与长任务队列",
                    "LangGraph interrupt 与恢复",
                    "子 Agent 上下文隔离与输出契约",
                    "工具调用可观测与失败归因",
                    "工具结果治理与截断",
                    "Plan-Execute 与动态重规划",
                ],
            },
            {
                "no": "04",
                "title": "后端底座与工程化",
                "target": 12,
                "points": [
                    "FastAPI 异步与阻塞点识别",
                    "任务队列、重试与死信",
                    "Redis 缓存一致性与防击穿",
                    "Redis 故障降级链路",
                    "PostgreSQL/pgvector 选型与索引",
                    "对象存储与业务数据库分工",
                    "多租户 RLS 与隔离兜底",
                    "SSE 流式输出与断线续传",
                    "限流、背压与超时预算",
                    "连接池与慢请求隔离",
                    "Docker Compose 与离线部署",
                    "配置分层与密钥管理",
                ],
            },
            {
                "no": "05",
                "title": "评测、可观测性与发布",
                "target": 12,
                "points": [
                    "黄金集构建与防污染",
                    "检索指标 Recall、MRR 与引用准确率",
                    "LLM-as-judge 偏差与校准",
                    "Trace 采样、脱敏与存储成本",
                    "证据包与资产版本绑定",
                    "Token 成本归因与预算",
                    "门禁分层与硬门禁",
                    "灰度、影子流量与回滚",
                    "线上答错归因流程",
                    "指标与真实体验背离",
                    "模型与 Prompt 变更回归",
                    "SLO、P95 与告警设计",
                ],
            },
            {
                "no": "06",
                "title": "安全、合规与失败治理",
                "target": 8,
                "points": [
                    "Prompt Injection 与工具注入",
                    "PII 识别与脱敏",
                    "越权风险与最小权限",
                    "知识库投毒与来源可信分级",
                    "外部输出安全审核",
                    "模型或依赖不可用时的降级",
                    "审计不可抵赖与留存",
                    "事故复盘转为门禁",
                    "第三方依赖与密钥供应链",
                ],
            },
            {
                "no": "07",
                "title": "项目深挖与真实取舍",
                "target": 15,
                "points": [
                    "P12 三类执行器与段位切换",
                    "P12 证据链、回放与 Token 账",
                    "P12 多 Agent 交叉评审与方案合并",
                    "P2 多端会话与配置隔离",
                    "P2 ReAct 工具治理与确认写",
                    "P2 目标驱动排程与跨端续时",
                    "P2 本地与外部双通道策略",
                    "P4 Mock 与真实 Provider 回归",
                    "P4 二次确认、幂等与转人工",
                    "P5 图与 Wiki 候选复核",
                    "P5 权限变更后的缓存与索引失效",
                    "P1 规则计算与模型解释分工",
                    "P7 统一协议、门禁与证据包",
                    "P10 双口径进度与确定性排期",
                    "P02 计划确认门与断点续跑",
                ],
            },
            {
                "no": "08",
                "title": "综合场景、排障与行为面",
                "target": 8,
                "points": [
                    "端到端设计：企业知识库客服 Agent",
                    "线上 Token 成本突然翻倍排查",
                    "供应商锁定与可移植架构",
                    "长上下文与延迟、成本权衡",
                    "个人项目如何讲到生产口径",
                    "跨团队推进 Agent 落地",
                    "评测覆盖不足时的发布决策",
                    "开放架构：多租户 Agent 平台",
                ],
            },
        ],
    },
    {
        "id": "full-agent-fde",
        "prefix": "FULL-FDE",
        "label": "常规 Agent FDE",
        "role": "AI Agent FDE（Forward Deployed Engineer，前沿部署工程师）",
        "focus": (
            "面向常规 Agent FDE 岗位：需求发现、方案与范围、现场部署集成、排障与客户沟通、"
            "安全私有化、采用率与 ROI，以及结合候选人 P12/P12M/P5/P10/P7/P2 项目的真实交付追问。"
        ),
        "modules": [
            {
                "no": "01",
                "title": "FDE 角色、需求发现与干系人",
                "target": 10,
                "points": [
                    "模糊需求拆成可验收范围",
                    "干系人地图与决策链",
                    "业务口径与数据口径对齐",
                    "成功标准与采用率早期挂钩",
                    "需求蔓延与范围控制",
                    "现场调研与访谈提纲",
                    "需求文档与验收标准写法",
                    "优先级取舍与砍需求话术",
                    "售前可行性与风险预判",
                    "P12 闸门用于需求确认",
                ],
            },
            {
                "no": "02",
                "title": "方案设计、PoC 与成本",
                "target": 12,
                "points": [
                    "Agent 与确定性规则边界",
                    "RAG、微调与工作流选型",
                    "系统边界与多系统集成",
                    "PoC 到生产的门禁",
                    "成本门禁与预算打穿",
                    "私有化约束下的方案设计",
                    "SLA、容量与可用性目标",
                    "数据流与单向同步架构",
                    "云、边、内网部署形态选择",
                    "方案风险清单与退出条件",
                    "P12 段位映射到方案设计",
                    "价值假设与验证指标",
                ],
            },
            {
                "no": "03",
                "title": "交付物、部署与集成",
                "target": 12,
                "points": [
                    "离线交付包结构",
                    "镜像 digest 与版本漂移",
                    "配置分层与密钥注入",
                    "备份、恢复与回滚脚本",
                    "接口集成与幂等键",
                    "ERP 接口限流与增量对账",
                    "冒烟脚本与上线门禁",
                    "客户 IT 交接与运维文档",
                    "升级迁移与兼容性",
                    "现场监控与告警接入",
                    "集成测试与接口契约",
                    "交付清单与验收证据包",
                ],
            },
            {
                "no": "04",
                "title": "现场排障与稳定性",
                "target": 12,
                "points": [
                    "30 分钟定位四类故障",
                    "模型端点挂了如何降级",
                    "召回为空的逐层排查",
                    "权限变更后缓存与索引失效",
                    "依赖与配置漂移排查",
                    "超时与队列积压排查",
                    "数据同步延迟排查",
                    "客户沟通：坏消息同步",
                    "先止损还是先找根因",
                    "复盘如何变成下批门禁",
                    "远程排障与现场配合脚本",
                    "客户现场无法复现的排查",
                ],
            },
            {
                "no": "05",
                "title": "安全、合规与私有化",
                "target": 10,
                "points": [
                    "数据不出厂与外发边界",
                    "PII 与敏感字段治理",
                    "审计日志粒度与留存",
                    "密钥管理与镜像安全",
                    "内网单向同步安全边界",
                    "服务账号与身份委托边界",
                    "等保与合规证据准备",
                    "客户要外部大模型的折中",
                    "权限回收与人员变更",
                    "镜像签名与供应链",
                ],
            },
            {
                "no": "06",
                "title": "采用率、变更管理与 ROI",
                "target": 10,
                "points": [
                    "采用率指标定义与防刷",
                    "业务抵触与两周见效动作",
                    "按角色裁剪培训",
                    "变更管理：让主管改流程",
                    "ROI 测算与财务质询",
                    "向老板十分钟汇报",
                    "业务指标与模型指标绑定",
                    "试点到推广的复制条件",
                    "客户成功与持续运营",
                    "交付复盘与价值证明",
                ],
            },
            {
                "no": "07",
                "title": "项目深挖与综合案例",
                "target": 14,
                "points": [
                    "P12 段位、闸门与交接单",
                    "P12 证据包支撑客户审计",
                    "P12 执行器与自动半自动边界",
                    "P12M 六视角讲制造交付闭环",
                    "P12M 集成边界的诚实表达",
                    "P5 PII 四级链路与防误报",
                    "P5 ACL 与缓存租户隔离",
                    "P10 双口径进度与 AI 排期",
                    "P10 Redis 降级与 MCP 读仓库",
                    "P7 门禁四层与证据包",
                    "P2 离线、排障与双通道",
                    "综合：客户 IT 团队接手二次开发",
                    "综合：客户预算砍半保交付",
                    "综合：验收会客户说不够智能",
                ],
            },
        ],
    },
    {
        "id": "full-manufacturing-fde",
        "prefix": "FULL-MFG",
        "label": "制造业 FDE",
        "role": "制造业 AI Agent FDE（面向工厂与制造企业现场交付）",
        "focus": (
            "面向制造业 FDE 岗位：MES/QMS/ERP/PLM/WMS/SCADA 业务版图、工业协议与边缘数据、"
            "质检异常排产设备工艺等工业 Agent、制造业 RAG、内网私有化部署与安全、试点推广与 ROI，"
            "以及结合候选人 P12M/P12/P5/P10/P7 项目的真实案例。"
        ),
        "modules": [
            {
                "no": "01",
                "title": "制造业业务域与系统版图",
                "target": 12,
                "points": [
                    "ERP 与 MES 的工单边界",
                    "QMS 与 MES 的质量数据分工",
                    "批次追溯链路与断链",
                    "物料主数据多编码治理",
                    "BOM、工艺路线与 ECN 变更",
                    "WMS、线边库与物料齐套",
                    "SCADA、设备层与 IT 层分工",
                    "报工与工时数据链路",
                    "来料、过程、成品与客诉数据边界",
                    "供应商质量与来料追溯",
                    "多工厂、多车间口径差异",
                    "工厂数据字典与指标口径",
                ],
            },
            {
                "no": "02",
                "title": "现场数据、工业协议与边缘",
                "target": 12,
                "points": [
                    "OPC UA 与 Modbus 选型",
                    "PLC 与串口老设备接入",
                    "时序库与采样、降采样",
                    "边缘计算放什么不放什么",
                    "OPC UA 订阅与轮询取舍",
                    "采集数据清洗与质量门禁",
                    "时间戳漂移与时钟同步",
                    "采集延迟与 Agent 回答时点",
                    "边缘与中心结果不一致",
                    "生产数据权限与脱敏",
                    "断网补传与幂等去重",
                    "数据保留策略与存储成本",
                ],
            },
            {
                "no": "03",
                "title": "工业 AI 与 Agent 场景",
                "target": 16,
                "points": [
                    "质检报告 Agent 的签字边界",
                    "不合格品处置建议与放行",
                    "异常分析根因排序与因果区分",
                    "排产 Agent 与确定性调度器分工",
                    "设备预测性维护误报与漏报",
                    "工艺参数建议下发与回滚",
                    "上料防错与扫码校验",
                    "8D 报告辅助生成",
                    "设备维修知识助手",
                    "SPC 异常与控制图解读",
                    "能耗优化建议边界",
                    "班组长早安会摘要 Agent",
                    "换线配方与工艺版本防呆",
                    "采购交期风险分析",
                    "现场报工与点检语音录入",
                    "工业 Copilot 评测与人工兜底",
                ],
            },
            {
                "no": "04",
                "title": "制造业 RAG 与知识工程",
                "target": 12,
                "points": [
                    "图纸、扫描件、Excel 与 PDF 解析边界",
                    "SOP 多版本与生效状态检索",
                    "工艺参数表结构化与引用",
                    "行业术语、缩写与同义词",
                    "标准规范引用与条款定位",
                    "多工厂知识权限隔离",
                    "知识冲突、时效与失效",
                    "图纸检索与多模态",
                    "结构化数据与文档联合问答",
                    "制造业检索评测指标",
                    "幻觉风险与人工复核",
                    "知识增量更新与版本回滚",
                ],
            },
            {
                "no": "05",
                "title": "部署、安全与运维",
                "target": 10,
                "points": [
                    "工厂完全断网的离线部署",
                    "等保下的身份、权限与审计",
                    "数据不出厂与外发日志",
                    "模型服务健康巡检",
                    "监控告警静音治理",
                    "远程排障与电话指导",
                    "共享终端与操作人绑定",
                    "备份回滚与灾难恢复",
                    "密钥、账号与镜像治理",
                    "内网升级与灰度发布",
                ],
            },
            {
                "no": "06",
                "title": "项目交付、试点推广与 ROI",
                "target": 12,
                "points": [
                    "第一次进厂六周试点怎么切",
                    "从试点到五车间推广",
                    "验收标准与客户说不够智能",
                    "ROI 测算与财务审核",
                    "十分钟给老板讲清价值",
                    "采用率上不去怎么诊断",
                    "车间主任抵触与责任归属",
                    "需求蔓延与范围控制",
                    "按角色培训与 SOP 固化",
                    "事故责任边界与合同条款",
                    "客户内部支持者与反对者",
                    "项目复盘与交付资产沉淀",
                ],
            },
            {
                "no": "07",
                "title": "P12M 与项目深挖综合案例",
                "target": 12,
                "points": [
                    "P12M 六视角组织逻辑",
                    "P12M 的 PLM/MES/QMS/ERP 边界",
                    "P12M 内网单向同步表达",
                    "P12M 原型与真实验证的边界",
                    "P12 证据链支撑现场审计",
                    "P5 PII 与 ACL 用于工厂数据",
                    "P10 排期与双口径进度",
                    "P7 门禁用于现场升级",
                    "综合：两小时客诉追溯断链",
                    "综合：老板报表与 Agent 良率对不上",
                    "综合：MES 报工延迟到 ERP",
                    "综合：排产插单争议证据链复盘",
                ],
            },
        ],
    },
    {
        "id": "full-local-llm",
        "prefix": "FULL-LLM",
        "label": "本地大模型与端侧部署",
        "role": "本地大模型与端侧应用工程师 / AI Agent FDE（私有化与边缘方向）",
        "focus": (
            "面向本地大模型、端侧模型与私有化交付场景：开源模型全景与选型、量化与显存/内存分层、"
            "本地推理性能与服务化、RAG 组件与端侧小模型、硬件与部署栈、微调/安全/评测，"
            "以及把本地模型从 PoC 做成可验收、可维护的 FDE 交付。"
        ),
        "extraRules": [
            "第一题必须是开放题，直接问「你接触过哪些常用的开源大模型？它们分别适合怎么用、大致需要什么硬件？」这类问题，让候选人自己展开模型谱系、用途和硬件门槛；该题不强求 60–80 字场景题干。后续题顺着模型→量化→推理→RAG/端侧→硬件→微调→FDE 交付逐层递进。",
            "硬件题考选型维度、容量/带宽/生态与交付取舍，不考具体显卡 SKU 的显存、缓存或跑分背诵；不要要求候选人背 R9700、9070 XT 等型号参数。可以自然提到 NVIDIA PRO 系列、DGX Spark 这类产品概念，但核心是让候选人讲清用途、边界和为什么选它。",
            "需要覆盖 NVIDIA 生态的两个基本认知：CUDA/工具链让其常用于微调与推理服务；DGX Spark 这类统一内存盒子适合本地开发、原型和中小规模实验，不等同于数据中心吞吐。",
            "不要把题写成纯名词解释或参数表复述；每题落到真实决策、排障、评测、成本或客户沟通动作，让候选人能理解原理并知道用在什么地方。",
        ],
        "modules": [
            {
                "no": "01",
                "title": "开源模型全景与任务选型",
                "target": 6,
                "points": [
                    "常用开源模型谱系与典型用途",
                    "Dense 与 MoE 的总参数、激活参数和成本",
                    "Base、Instruct、Reasoning 与思考模式",
                    "模型卡、上下文、多模态与许可边界",
                    "本地运行工具与接口形态",
                    "按任务、预算和合规澄清本地模型需求",
                    "模型能力、上下文和许可的现场取舍",
                    "开源模型版本升级与回归验证",
                ],
            },
            {
                "no": "02",
                "title": "量化、显存与内存分层",
                "target": 6,
                "points": [
                    "权重显存估算与余量",
                    "GGUF、AWQ/GPTQ 与量化格式边界",
                    "Q 与 IQ、动态量化后缀读法",
                    "MoE 的显存、内存、SSD 分层与 offload",
                    "KV 缓存随上下文和并发增长",
                    "top-1/KL 与业务黄金集评测",
                    "量化后的能力退化与安全对齐",
                    "低精度量化、abliterated 版本风险",
                ],
            },
            {
                "no": "03",
                "title": "本地推理性能与服务化",
                "target": 6,
                "points": [
                    "prefill/decode 与 TTFT、TPOT",
                    "prefix cache 复用与租户隔离",
                    "batching、并发与延迟吞吐取舍",
                    "容量压测与 SLO 验收",
                    "OpenAI 兼容接口与网关抽象",
                    "本地端口暴露、鉴权与审计",
                    "本地/云端双通道与故障降级",
                    "监控、超时、队列与可观测性",
                ],
            },
            {
                "no": "04",
                "title": "本地 RAG 与端侧小模型",
                "target": 5,
                "points": [
                    "本地 embedding 与 reranker 的分工",
                    "检索黄金集、Recall 与模型迁移",
                    "0.5–4B 与 8–15B 端侧模型选型",
                    "结构化抽取、JSON 校验与确定性兜底",
                    "端云混合、断网与更新策略",
                    "工厂报工、异常收集与人工复核",
                ],
            },
            {
                "no": "05",
                "title": "硬件生态与部署栈",
                "target": 5,
                "points": [
                    "NVIDIA CUDA 生态与微调工具链",
                    "DGX Spark 与统一内存的用途边界",
                    "显存、系统内存与内存带宽的差别",
                    "多卡并行、通信瓶颈与扩展收益",
                    "AMD/CPU/NPU 与操作系统栈取舍",
                    "容器化、驱动版本与离线交付包",
                    "硬件 TCO、功耗、噪音与运维",
                ],
            },
            {
                "no": "06",
                "title": "微调、安全与评测",
                "target": 4,
                "points": [
                    "RAG、微调、Prompt 与换模型的判断顺序",
                    "LoRA/QLoRA 显存、数据与回归",
                    "NVIDIA 微调链路与 MoE 注意事项",
                    "本地部署安全、数据外发与许可",
                    "黄金集、验收指标与持续回归",
                    "PII、审计、断网与供应链风险",
                ],
            },
            {
                "no": "07",
                "title": "FDE 全链路交付与场景",
                "target": 4,
                "points": [
                    "窄场景 PoC 与价值证明",
                    "部署—微调—应用—维护的全链路职责",
                    "客户 IT 交接、升级与运维",
                    "向老板和客户解释硬件与成本边界",
                    "现场故障排查、降级与复盘",
                    "本地模型方案的风险清单与退出条件",
                ],
            },
        ],
    },
]


def _category_total(category: dict[str, Any]) -> int:
    return sum(int(module["target"]) for module in category["modules"])


def _format_prior(questions: list[dict[str, Any]]) -> str:
    if not questions:
        return "（尚无）"
    lines: list[str] = []
    for idx, item in enumerate(questions, start=1):
        meta = item.get("_meta") or {}
        lines.append(
            f"{idx}. [{item.get('chapter')}｜{item.get('difficulty')}｜{item.get('type')}] "
            f"{item.get('title')}：{item.get('question')}（考点：{meta.get('point') or '—'}）"
        )
    return "\n".join(lines)


def build_prompt(
    category: dict[str, Any],
    resume: str,
    module_index: int,
    module: dict[str, Any],
    prior: list[dict[str, Any]],
    done_in_module: int,
    batch_size: int,
    attempt_note: str = "",
    probe: bool = False,
) -> str:
    target = int(module["target"])
    remaining = max(0, target - done_in_module)
    points = module["points"]
    point_lines = "\n".join(f"- {name}" for name in points)
    covered = {
        str((item.get("_meta") or {}).get("point") or "").strip()
        for item in prior
        if (item.get("_meta") or {}).get("moduleIndex") == module_index
    }
    covered.discard("")
    remaining_points = [name for name in points if name not in covered]
    if covered:
        covered_line = "、".join([p for p in points if p in covered]) or "（由本批考点字段记录）"
        pending_line = "、".join(remaining_points) if remaining_points else "（优先点均已覆盖，继续沿本模块主线向边界、失败路径、指标验证和取舍层深挖，禁止重复）"
    else:
        covered_line = "（本模块刚开始，尚无）"
        pending_line = "、".join(remaining_points)
    roadmap_lines: list[str] = []
    for idx, item in enumerate(category["modules"]):
        marker = " ← 当前模块" if idx == module_index else ""
        roadmap_lines.append(
            f"{item['no']}. {item['title']}（计划 {item['target']} 题，覆盖 {len(item['points'])} 个考点）{marker}"
        )
    roadmap = "\n".join(roadmap_lines)
    probe_note = "" if not probe else "\n（本次为探针批次：只生成当前模块的一小批题，用于校验题风、结构与输出预算。）\n"
    extra_rules = "".join(
        f"{idx}. {rule}\n"
        for idx, rule in enumerate(category.get("extraRules") or [], start=10)
    )
    return f"""你是一名严格、务实的 AI Agent 技术面试官兼学习导师。你要为候选人生成「超全学习版」静态学习题库中的一批高质量面试题；这些题用于长期复习，而不是一次限时模拟面试。
{probe_note}
<岗位方向>
{category['label']}：{category['role']}
{category['focus']}
</岗位方向>

<候选人简历摘要>
{resume}
</候选人简历摘要>

<整套题库学习路线（已按「考察模块 → 难度由浅入深 → 逻辑依赖」排好序，各模块题量固定）>
{roadmap}
</整套题库学习路线>

<当前模块>
第 {module['no']} 模块：{module['title']}
本模块范围：{category['focus']} 中与「{module['title']}」直接相关的能力，只考本模块，不要越界去考后面的模块。
本模块计划总题量：{target} 道；已生成：{done_in_module} 道；本批需要生成：{batch_size} 道。
本模块优先考察点（按由浅入深顺序推进）：
{point_lines}
已覆盖考察点：{covered_line}
尚未覆盖或需继续深挖的考察点：{pending_line}
</当前模块>

<已生成题目（本类别全量，必须严格避开；序号用于 why 里写承接关系）>
{_format_prior(prior)}
</已生成题目>

<出题规则（必须逐条执行）>
1. 顺序与递进：按「考察模块 → 难度（基础 → 中档 → 高级 → 压轴）→ 逻辑依赖」排序。本批从本模块尚未覆盖的考察点开始由浅入深推进，后一题要承接前一题再深挖一层，或在完成前置点后进入依赖它的下一点；不要难易无序跳题。为什么问这题要写在 why 里（所属模块、考察点、承接/加深哪一层），20–45 字。
2. 同层不重复、跨层可加深：同一「主考点 + 核心答题框架」整个类别只出一道题；即使换公司名、换项目名、换案例、换措辞也算重复。若沿同一主线继续，必须从「概念/原理 → 实现细节 → 权衡取舍 → 指标验证 → 失败排障 → 复盘迁移」提升到新层次，并在 why 写明承接与加深层次。不得把已生成题目改头换面重出。
3. 只出本模块的题：不要提前出后面模块的题；不要出重复的「采用率/离线交付/排障」等同义题。
4. 题干控制：question 是主问，60–80 个汉字（硬上限 90 字），一句话说清「真实场景 + 一个核心问题」；严禁把「是什么、怎么做、为什么、怎么验证、失败怎么办」多个小问串进题干，严禁「请讲清 A、B、C、D」式搬运 JD。
5. 多小问拆成追问：followUps 按题目深度出 2–6 条——概念题 2–3 条，项目/场景/系统/排障/架构题 4–6 条；每条只问一个独立追问、不超过 26 字，沿「澄清边界/原理 → 实现细节与取舍 → 指标/验证 → 失败/降级 → 复盘迁移」层层加深，后一条承接前一条回答，不重复主问，不机械固定 2 条也不为凑数硬加。
6. 题风：像真实面试官会问的开放题，优先真实工程决策、取舍和排查，不要选择题、填空或背诵八股；题型可在 concept / scenario / system / project / troubleshoot / compare / behavioral / debug 中自然变化，别连续多题同一问法。
7. 项目深挖题只能引用简历里真实出现的项目名和事实（如 P12 的研究中台、P12M 六视角原型、P2 三路召回、P5 三级解析、P1 规则加模型、P7 门禁、P10 双口径、P02 计划确认门）；不得编造规模、指标或「生产已验证」；没有证据的细节要写诚实口径与如何补证据，并提醒面试时不要把原型说成生产。
8. 学习材料答案：answer 写 320–560 字，用 **结论**、**展开**、**面试口径** 三个 Markdown 小段（必要时加 **失败路径**），讲清机制、边界、取舍、失败场景和验证方式；不灌水、不堆术语，能直接当复习答案。
9. 结构完整：题目难度要与模块阶段匹配，本批内尽量覆盖不同难度；title 8–18 字直接点明考点；oralAnswer 60–120 字可在面试现场直接口述；rubric 4–5 条、每条 8–20 字；tags 4–6 个。
{extra_rules}{attempt_note}</出题规则>

只输出严格 JSON 对象，不要 Markdown 代码围栏，不要解释，不要尾随逗号；JSON 字符串内部引用内容用中文引号“”，不要用未转义的英文双引号。结构：
{{"coveredPoints":["本批实际覆盖的优先考察点名称"],"nextPoints":["本模块尚未覆盖或需继续深挖的点"],"questions":[{{"title":"标题","point":"对应考察点名称","question":"60–80字单主问","type":"concept|scenario|system|project|troubleshoot|compare|behavioral|debug","difficulty":"基础|中档|高级|压轴","minutes":6,"why":"20–45字：模块/考点/承接","answer":"320–560字参考答案","oralAnswer":"60–120字口述版","followUps":["2–6条渐进追问"],"rubric":["4–5条评分点"],"tags":["4–6个标签"]}}]}}
本批必须输出恰好 {batch_size} 道题，全部属于当前模块。"""


def _repair_inner_quotes(blob: str) -> str:
    """把 JSON 字符串值内部未转义的英文双引号转义，避免答案里的强调词把 JSON 截断。

    判定规则：字符串内的引号后面跳过空白若紧跟 , } ] : 或文本结束，视为闭合引号；
    否则视为正文里的引用号并转义为 \\"。这是对模型偶发「中文回答里夹英文引号」的兜底。
    """
    out: list[str] = []
    in_string = False
    escape = False
    length = len(blob)
    for idx, char in enumerate(blob):
        if in_string:
            if escape:
                out.append(char)
                escape = False
                continue
            if char == "\\":
                out.append(char)
                escape = True
                continue
            if char == '"':
                j = idx + 1
                while j < length and blob[j] in " \t\r\n":
                    j += 1
                nxt = blob[j] if j < length else ""
                if nxt in "" or nxt in ",}]:":
                    in_string = False
                    out.append(char)
                else:
                    out.append('\\"')
                continue
            out.append(char)
            continue
        if char == '"':
            in_string = True
        out.append(char)
    return "".join(out)


def _extract_json_object(content: str) -> dict[str, Any]:
    text = content.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("模型输出没有 JSON 对象")
    blob = text[start : end + 1]
    blob = re.sub(r",\s*([}\]])", r"\1", blob)  # 容忍尾随逗号
    for candidate in (blob, _repair_inner_quotes(blob)):
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            try:
                data = json.loads(candidate, strict=False)  # 容忍字符串里的裸换行
            except json.JSONDecodeError:
                continue
        if isinstance(data, dict):
            return data
    raise ValueError("JSON 解析失败（已尝试转义正文内双引号与容错换行）")


def call_llm(prompt: str, *, max_tokens: int) -> dict[str, Any]:
    body = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.35,
        "max_tokens": max_tokens,
        "thinking": {"type": "disabled"},
    }
    request = urllib.request.Request(
        f"{BASE_URL}/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_S) as response:
        payload = json.loads(response.read().decode("utf-8"))
    choice = payload["choices"][0]
    finish_reason = str(choice.get("finish_reason") or "")
    content = choice.get("message", {}).get("content") or ""
    if finish_reason == "length":
        raise ValueError("输出达到 max_tokens 被截断")
    if not content.strip():
        raise ValueError("模型返回空内容")
    data = _extract_json_object(content)
    data["_usage"] = payload.get("usage") or {}
    data["_finishReason"] = finish_reason
    return data


def _clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _clean_list(value: Any, limit: int, max_chars: int) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for raw in value:
        text = _clean_text(raw)[:max_chars]
        if text and text not in result:
            result.append(text)
        if len(result) >= limit:
            break
    return result


def _split_multi_question_stem(text: str, follow_ups: list[str]) -> tuple[str, list[str]]:
    """与线上规则一致：题干过长且有多个问号时，把后续小问移入 followUps。"""
    if len(text) <= 90:
        return text, follow_ups
    parts = [part.strip() for part in re.split(r"(?<=[？?])", text) if part.strip()]
    if len(parts) < 2:
        return text, follow_ups
    main = parts[0]
    extras = [part for part in parts[1:] if len(part) >= 2]
    if len(main) < 12 or not extras:
        return text, follow_ups
    merged: list[str] = []
    for item in [*extras, *follow_ups]:
        cleaned = _clean_text(item)[:140]
        if cleaned and cleaned not in merged:
            merged.append(cleaned)
        if len(merged) >= MAX_FOLLOW_UPS:
            break
    return main, merged


def normalize_question(
    raw: dict[str, Any],
    category: dict[str, Any],
    module_index: int,
    module: dict[str, Any],
) -> dict[str, Any] | None:
    question = _clean_text(raw.get("question"))
    answer = str(raw.get("answer") or "").strip()
    if len(question) < 12 or len(answer) < 80:
        return None
    qtype = _clean_text(raw.get("type")).lower()
    if qtype not in {"concept", "scenario", "system", "project", "troubleshoot", "compare", "behavioral", "debug"}:
        qtype = "concept"
    difficulty = _clean_text(raw.get("difficulty"))
    if difficulty not in {"基础", "中档", "高级", "压轴"}:
        difficulty = "中档"
    follow_ups = _clean_list(raw.get("followUps"), MAX_FOLLOW_UPS, 140)
    question, follow_ups = _split_multi_question_stem(question[:500], follow_ups)
    title = _clean_text(raw.get("title")) or question[:18]
    why = _clean_text(raw.get("why"))[:120]
    minutes_raw = raw.get("minutes")
    try:
        minutes = max(3, min(20, int(minutes_raw or 6)))
    except (TypeError, ValueError):
        minutes = 6
    point = _clean_text(raw.get("point"))[:60]
    return {
        "id": "",
        "categoryId": category["id"],
        "sectionNo": module["no"],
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
        "chapter": module["title"],
        "title": title[:60],
        "question": question[:400],
        "answer": answer[:MAX_ANSWER_CHARS],
        "oralAnswer": _clean_text(raw.get("oralAnswer"))[:400],
        "contextNote": why[:300],
        "followUps": follow_ups,
        "rubric": _clean_list(raw.get("rubric"), 6, 60),
        "tags": _clean_list(raw.get("tags"), 8, 24),
        "zone": "main",
        "_meta": {
            "generatedBy": MODEL,
            "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
            "moduleIndex": module_index,
            "moduleNo": module["no"],
            "moduleTitle": module["title"],
            "point": point,
            "minutes": minutes,
        },
    }


def reindex_questions(category: dict[str, Any], questions: list[dict[str, Any]]) -> None:
    """按最终学习顺序重新编号：FULL-AD-1001、FULL-AD-1002……"""
    for idx, item in enumerate(questions, start=1):
        item["id"] = f"{category['prefix']}-{1000 + idx}"


def _save_progress(progress: dict[str, Any], lock: threading.Lock) -> None:
    with lock:
        PROGRESS_PATH.parent.mkdir(parents=True, exist_ok=True)
        progress["updatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
        tmp = PROGRESS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(progress, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(PROGRESS_PATH)


def _log(message: str) -> None:
    print(message, flush=True)


def generate_batch_with_retry(
    category: dict[str, Any],
    resume: str,
    module_index: int,
    module: dict[str, Any],
    prior: list[dict[str, Any]],
    batch_size: int,
    *,
    probe: bool = False,
) -> list[dict[str, Any]]:
    """调用模型并解析；遇到截断/JSON 错误时自动减半题数重试当前批。"""
    attempt_size = max(2, batch_size)
    last_error: Exception | None = None
    attempt_note = ""
    for attempt in range(4):
        prompt = build_prompt(
            category,
            resume,
            module_index,
            module,
            prior,
            done_in_module=len([q for q in prior if (q.get("_meta") or {}).get("moduleIndex") == module_index]),
            batch_size=attempt_size,
            attempt_note=attempt_note,
            probe=probe,
        )
        max_tokens = min(9000, 1600 + attempt_size * 1200)
        try:
            parsed = call_llm(prompt, max_tokens=max_tokens)
            raw_questions = parsed.get("questions")
            if not isinstance(raw_questions, list) or not raw_questions:
                raise ValueError("输出缺少 questions 列表")
            normalized: list[dict[str, Any]] = []
            for raw in raw_questions:
                if not isinstance(raw, dict):
                    continue
                item = normalize_question(raw, category, module_index, module)
                if item is not None:
                    normalized.append(item)
            if not normalized:
                raise ValueError("没有解析出有效题目")
            usage = parsed.get("_usage") or {}
            _log(
                f"[{category['label']}] {module['title']} 第 {len(prior)} 题后："
                f"请求 {attempt_size} 题，得到 {len(normalized)} 题，"
                f"finish={parsed.get('_finishReason') or '?'}，"
                f"tokens={usage.get('completion_tokens', '?')}"
            )
            return normalized
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            _log(f"[{category['label']}] {module['title']} 第 {attempt + 1} 次失败：{exc}")
            if attempt_size <= 2:
                break
            attempt_size = max(2, attempt_size // 2)
            attempt_note = "\n注意：上一次输出因截断或 JSON 不合法失败，本批题量已减半；务必输出完整可解析 JSON，answer 控制在 320–500 字。\n"
            time.sleep(2 + attempt * 2)
    raise RuntimeError(f"{category['label']} / {module['title']} 生成失败：{last_error}")


def generate_category(
    category: dict[str, Any],
    resume: str,
    progress: dict[str, Any],
    lock: threading.Lock,
    *,
    probe: bool = False,
) -> list[dict[str, Any]]:
    cid = category["id"]
    with lock:
        questions: list[dict[str, Any]] = list(
            ((progress.get("categories") or {}).get(cid) or {}).get("questions") or []
        )
    modules = category["modules"]
    if probe:
        modules = modules[:1]
    for module_index, module in enumerate(modules):
        done_in_module = len(
            [q for q in questions if int((q.get("_meta") or {}).get("moduleIndex", -1)) == module_index]
        )
        target = min(int(module["target"]), 4) if probe else int(module["target"])
        while done_in_module < target:
            batch_size = min(BATCH_SIZE, target - done_in_module)
            new_items = generate_batch_with_retry(
                category,
                resume,
                module_index,
                module,
                questions,
                batch_size,
                probe=probe,
            )
            remaining = target - done_in_module
            new_items = new_items[:remaining]
            with lock:
                questions.extend(new_items)
                done_in_module += len(new_items)
                progress.setdefault("categories", {})[cid] = {
                    "label": category["label"],
                    "questions": questions,
                    "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
                }
            if not probe:
                _save_progress(progress, lock)
            if probe:
                break
    reindex_questions(category, questions)
    return questions


def load_progress(fresh: bool) -> dict[str, Any]:
    if fresh or not PROGRESS_PATH.exists():
        return {
            "model": MODEL,
            "startedAt": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
            "categories": {},
        }
    try:
        data = json.loads(PROGRESS_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("categories", {})
            return data
    except Exception:  # noqa: BLE001
        pass
    return {
        "model": MODEL,
        "startedAt": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "categories": {},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="生成三类超全学习版静态题库")
    parser.add_argument("--category", action="append", default=[], help="只生成指定分类 id，可重复")
    parser.add_argument("--probe", action="store_true", help="只生成第一类首个模块的一小批，输出校验")
    parser.add_argument("--fresh", action="store_true", help="忽略已有进度从零开始")
    args = parser.parse_args()

    if not API_KEY:
        raise SystemExit("缺少 EXTERNAL_LLM_API_KEY（请检查仓库根目录 .env）")
    selected = [item for item in CATEGORIES if not args.category or item["id"] in set(args.category)]
    if not selected:
        raise SystemExit(f"未匹配分类：{args.category}")
    if args.probe:
        selected = selected[:1]
    resume = load_resume()
    progress = load_progress(args.fresh)
    lock = threading.Lock()

    if args.probe:
        category = selected[0]
        items = generate_category(category, resume, progress, lock, probe=True)
        PROBE_PATH.write_text(
            json.dumps(
                {"generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), "model": MODEL, "questions": items},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        _log(f"探针完成：{PROBE_PATH}，{len(items)} 题")
        return

    started = time.time()
    if len(selected) == 1:
        results = {selected[0]["id"]: generate_category(selected[0], resume, progress, lock)}
    else:
        results: dict[str, list[dict[str, Any]]] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(selected)) as pool:
            futures = {
                pool.submit(generate_category, category, resume, progress, lock): category
                for category in selected
            }
            for future in concurrent.futures.as_completed(futures):
                category = futures[future]
                results[category["id"]] = future.result()

    all_questions: list[dict[str, Any]] = []
    for category in CATEGORIES:
        items = results.get(category["id"])
        if items is None:
            # 只生成部分分类时，合并进度里已有的其他分类，避免覆盖原始题库
            items = ((progress.get("categories") or {}).get(category["id"]) or {}).get("questions") or []
        reindex_questions(category, items)
        if items:
            _log(f"完成 {category['label']}：{len(items)} 题")
        all_questions.extend(items)

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(
            {
                "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
                "model": MODEL,
                "questions": all_questions,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    _log(f"已写入 {OUTPUT_PATH}，共 {len(all_questions)} 题，耗时 {round(time.time() - started, 1)} 秒")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print(f"生成中断：{exc}", file=sys.stderr)
        raise SystemExit(1)