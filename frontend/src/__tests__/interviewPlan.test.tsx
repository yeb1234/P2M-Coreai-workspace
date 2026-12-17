import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { InterviewPlanTab } from '../components/interview/InterviewPlanTab';
import {
  buildInterviewPlanHtml,
  buildInterviewPlanMarkdown,
  buildPlanFilename,
  estimatePlanQuestionCount,
  normalizePlanStyles,
  resolveInterviewPlanExportPalette,
} from '../lib/interviewPlanExport';
import type { InterviewPlan } from '../data/interview/types';
import {
  DEFAULT_CANDIDATE_RESUME,
  DEFAULT_RESUME_VERSION_LABEL,
  LEGACY_DEFAULT_CANDIDATE_RESUME,
  PREVIOUS_DEFAULT_CANDIDATE_RESUME,
  V2_DEFAULT_CANDIDATE_RESUME,
  isLegacyDefaultResume,
} from '../data/interview/planDefaults';

const samplePlan: InterviewPlan = {
  title: '示例公司 · AI Agent 开发工程师 模拟面试计划',
  generatedAt: '2026-12-16T10:20:30+08:00',
  company: '示例<公司>',
  role: 'AI Agent 开发工程师',
  salary: '10-20K',
  durationMinutes: 45,
  targetQuestionCount: 2,
  styleLabels: ['场景题', '项目追问'],
  candidateSummary: '候选人画像',
  jobSummary: '岗位画像',
  strategy: '面试策略说明',
  competencyWeights: [
    { name: '工程能力', weight: 60, reason: '核心' },
    { name: '表达', weight: 40, reason: '沟通' },
  ],
  timeline: [
    { phase: '开场', minutes: 5, goal: '破冰', questionCount: 1 },
    { phase: '核心追问', minutes: 40, goal: '项目与场景', questionCount: 1 },
  ],
  questions: [
    {
      order: 1,
      type: 'project',
      typeLabel: '项目追问',
      difficulty: '高级',
      minutes: 8,
      question: '讲讲你在 P2 里怎么做 MCP 工具治理？',
      why: '简历里写了 MCP',
      assess: ['工具白名单', '权限边界'],
      followUps: ['工具描述被篡改怎么办？'],
      answerOutline: ['注册表', '超时与审计'],
      referenceAnswer: '先按租户注册工具白名单，调用前做 scope 校验；失败时结构化回灌并记录审计日志。',
      bankQuestionId: 'P2-01',
    },
    {
      order: 2,
      type: 'scenario',
      typeLabel: '场景题',
      difficulty: '中档',
      minutes: 6,
      question: '设计一个带权限过滤的 RAG 检索方案',
      why: 'JD 要求 RAG',
      assess: ['检索前置过滤'],
      followUps: [],
      answerOutline: ['权限前置', '引用溯源'],
    },
  ],
  resumeRisks: ['指标不够量化'],
  tips: ['准备项目数据'],
  closingQuestions: ['团队技术栈是什么？'],
  sources: [
    {
      title: 'Agent JD <script>alert(1)</script>',
      url: 'https://example.com/job',
      hostname: 'example.com',
      snippet: '岗位职责',
    },
    {
      title: '恶意链接',
      url: 'javascript:alert(1)',
      hostname: 'evil.example',
      snippet: '',
    },
  ],
  webSearch: {
    used: true,
    provider: '阿里云百炼 WebSearch MCP',
    queries: ['AI Agent 开发工程师 招聘'],
    sourceCount: 2,
    error: '',
  },
  bankReferences: [
    {
      id: 'P2-01',
      title: 'P2 MCP 工具治理',
      question: 'P2 里 MCP 工具怎么做权限治理？',
      track: 'project',
      trackLabel: '我的项目追问',
      type: 'project',
      typeLabel: '项目深挖',
      difficulty: '高级',
      projectId: 'P2',
      tags: ['MCP'],
    },
  ],
  bankCitedCount: 1,
  bankTotal: 1,
  provider: 'local',
  model: 'qwen4-35b',
  latencyMs: 12345,
};

describe('面试计划题数估算与后端保持一致', () => {
  it('按面试时长和风格估算题数', () => {
    expect(estimatePlanQuestionCount(60, ['scenario', 'project', 'advanced'])).toBe(9);
    expect(estimatePlanQuestionCount(60, ['basic'])).toBe(15);
    expect(estimatePlanQuestionCount(60, ['handwrite'])).toBe(6);
    expect(estimatePlanQuestionCount(30, ['handwrite'])).toBe(3);
    expect(estimatePlanQuestionCount(90, ['scenario'])).toBe(13);
  });

  it('未知或空风格回落默认风格', () => {
    expect(normalizePlanStyles([])).toEqual(['scenario', 'project', 'advanced']);
    expect(normalizePlanStyles(['handwrite', 'unknown' as never, 'project', 'handwrite'])).toEqual([
      'handwrite',
      'project',
    ]);
  });

  it('组件默认载入 60 分钟 / 9 题，切换时长后题数更新', () => {
    const { container } = render(<InterviewPlanTab />);
    expect(screen.getByText('AI MOCK INTERVIEW PLANNER')).toBeTruthy();
    expect(screen.getByText('预计题数')).toBeTruthy();
    // 三个输入框把地址、多岗位融合/改写、薪资多种写法提前讲清楚。
    expect(screen.getByText('目标公司 / 团队 / 地址')).toBeTruthy();
    expect(screen.getByText('岗位名称 / 融合方向')).toBeTruthy();
    expect(screen.getByText('薪资范围 / 写法不限')).toBeTruthy();
    expect(screen.getByText(/支持多岗位融合/)).toBeTruthy();
    expect(screen.getByPlaceholderText(/2\.3-5万\/月/)).toBeTruthy();
    expect(screen.getAllByText('9').length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: '90 分钟' }));
    expect(screen.getAllByText('14').length).toBeGreaterThan(0);

    // 简历区应同时提供文件上传与恢复默认模板，上传入口接受 MD / Word / PDF。
    expect(screen.getByRole('button', { name: /上传简历文件/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /恢复默认简历模板/ })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /载入我的简历/ })).toBeNull();
    const fileInput = container.querySelector('input[type="file"]');
    expect(fileInput).toBeTruthy();
    expect(fileInput?.getAttribute('accept')).toContain('.md');
    expect(fileInput?.getAttribute('accept')).toContain('.docx');
    expect(fileInput?.getAttribute('accept')).toContain('.pdf');
  });

  it('超全学习版不限制题数，展示四类完整版备选并能打开内置题库', () => {
    localStorage.clear();
    const onOpenFullBank = vi.fn();
    render(<InterviewPlanTab onOpenFullBank={onOpenFullBank} />);

    expect(screen.getByText('出题版本')).toBeTruthy();
    fireEvent.click(screen.getByRole('radio', { name: /超全学习版/ }));
    expect(screen.getAllByText(/LLM 决定题数/).length).toBeGreaterThan(0);
    expect(screen.getByText('完整版备选')).toBeTruthy();
    expect(screen.getByText('常规 Agent 开发')).toBeTruthy();
    expect(screen.getByText('常规 Agent FDE')).toBeTruthy();
    expect(screen.getByText('制造业 FDE')).toBeTruthy();
    expect(screen.getByText('本地大模型与端侧部署')).toBeTruthy();
    expect(screen.getByText('自定义 JD')).toBeTruthy();
    // 超全版下时长按钮被禁用，不按分钟估算题数
    expect((screen.getByRole('button', { name: '120 分钟' }) as HTMLButtonElement).disabled).toBe(true);

    const openButtons = screen.getAllByRole('button', { name: '打开内置题库' });
    expect(openButtons).toHaveLength(4);
    fireEvent.click(openButtons[0]);
    expect(onOpenFullBank).toHaveBeenCalledWith('full-agent-dev');
    fireEvent.click(openButtons[3]);
    expect(onOpenFullBank).toHaveBeenCalledWith('full-local-llm');
    fireEvent.click(screen.getByRole('button', { name: /自定义 JD/ }));
    expect(screen.getByText(/系统会先出第 1 批框架与题目/)).toBeTruthy();
    localStorage.clear();
  });

  it('默认简历以 147 看板口径写 P12 与核心项目证据', () => {
    // 标题带版本标记，页面上能一眼确认不是旧缓存模板。
    expect(DEFAULT_CANDIDATE_RESUME.split('\n')[0]).toContain('2026-12-16 更新');
    expect(DEFAULT_CANDIDATE_RESUME.split('\n')[0]).toContain('P12');
    expect(DEFAULT_CANDIDATE_RESUME).toContain('### P12 企业 Harness 研发中台');
    expect(DEFAULT_CANDIDATE_RESUME).toContain('DeepSeek Harness');
    expect(DEFAULT_CANDIDATE_RESUME).toContain('S1–S8');
    expect(DEFAULT_CANDIDATE_RESUME).toContain('多 Agent 交叉');
    expect(DEFAULT_CANDIDATE_RESUME).toContain('Token 账');
    expect(DEFAULT_CANDIDATE_RESUME).toContain('MinIO / S3');
    expect(DEFAULT_CANDIDATE_RESUME).toContain('P12M');
    expect(DEFAULT_CANDIDATE_RESUME).toContain('### P2 灵境 CoreAI 学习助手');
    expect(DEFAULT_CANDIDATE_RESUME).toContain('Windows 桌面端 exe');
    expect(DEFAULT_CANDIDATE_RESUME).toContain('### P4 Agent 商城');
    expect(DEFAULT_CANDIDATE_RESUME).toContain('### P5 企业级知识库底座');
    expect(DEFAULT_CANDIDATE_RESUME).toContain('Neo4j');
    expect(DEFAULT_CANDIDATE_RESUME).toContain('### P1 SlimTrack');
    expect(DEFAULT_CANDIDATE_RESUME).toContain('### P7 企业 Harness');
  });

  it('旧默认模板会平滑迁移，自定义简历不被覆盖', () => {
    expect(isLegacyDefaultResume(LEGACY_DEFAULT_CANDIDATE_RESUME)).toBe(true);
    expect(isLegacyDefaultResume(PREVIOUS_DEFAULT_CANDIDATE_RESUME)).toBe(true);
    expect(isLegacyDefaultResume(V2_DEFAULT_CANDIDATE_RESUME)).toBe(true);
    expect(isLegacyDefaultResume(DEFAULT_CANDIDATE_RESUME)).toBe(false);
    expect(isLegacyDefaultResume('我自己的简历内容')).toBe(false);
    expect(DEFAULT_RESUME_VERSION_LABEL).toContain('P12');

    localStorage.clear();
    localStorage.setItem(
      'p2.interview.plan.v1',
      JSON.stringify({ resume: LEGACY_DEFAULT_CANDIDATE_RESUME }),
    );
    const { container } = render(<InterviewPlanTab />);
    const resumeBox = container.querySelector('textarea.ip-textarea-resume') as HTMLTextAreaElement;
    expect(resumeBox.value).toContain('### P12 企业 Harness 研发中台');

    localStorage.clear();
    localStorage.setItem(
      'p2.interview.plan.v1',
      JSON.stringify({ resume: PREVIOUS_DEFAULT_CANDIDATE_RESUME }),
    );
    const { container: container2 } = render(<InterviewPlanTab />);
    const resumeBox2 = container2.querySelector('textarea.ip-textarea-resume') as HTMLTextAreaElement;
    expect(resumeBox2.value).toContain('### P12 企业 Harness 研发中台');

    // 上一版（3795 字、标题不带版本标记）也要迁移到当前默认模板，避免看起来“没刷新”。
    localStorage.clear();
    localStorage.setItem(
      'p2.interview.plan.v1',
      JSON.stringify({ resume: V2_DEFAULT_CANDIDATE_RESUME }),
    );
    const { container: container3 } = render(<InterviewPlanTab />);
    const resumeBox3 = container3.querySelector('textarea.ip-textarea-resume') as HTMLTextAreaElement;
    expect(resumeBox3.value).toBe(DEFAULT_CANDIDATE_RESUME);
    expect(screen.getAllByText(DEFAULT_RESUME_VERSION_LABEL).length).toBeGreaterThan(0);

    // 用户自定义内容必须原样保留，不能被默认模板覆盖。
    localStorage.clear();
    localStorage.setItem(
      'p2.interview.plan.v1',
      JSON.stringify({ resume: '我自己的简历内容，不能被覆盖' }),
    );
    const { container: container4 } = render(<InterviewPlanTab />);
    const resumeBox4 = container4.querySelector('textarea.ip-textarea-resume') as HTMLTextAreaElement;
    expect(resumeBox4.value).toBe('我自己的简历内容，不能被覆盖');
    localStorage.clear();
  });
});

describe('面试计划导出', () => {
  it('Markdown 包含岗位、题目、追问、来源与通道信息', () => {
    const md = buildInterviewPlanMarkdown(samplePlan);
    expect(md).toContain('# 示例公司 · AI Agent 开发工程师 模拟面试计划');
    expect(md).toContain('## 四、面试题（2 道）');
    expect(md).toContain('讲讲你在 P2 里怎么做 MCP 工具治理？');
    expect(md).toContain('工具描述被篡改怎么办？');
    expect(md).toContain('https://example.com/job');
    expect(md).toContain('阿里云百炼 WebSearch MCP');
    expect(md).toContain('个人题库 P2-01');
    expect(md).toContain('参考答案：');
    expect(md).toContain('先按租户注册工具白名单');
    expect(md).toContain('## 八、个人题库参考（命中 1 / 共 1 题）');
  });

  it('HTML 自包含、跟随站点主题配色并转义用户内容与危险链接', () => {
    const html = buildInterviewPlanHtml(samplePlan);
    expect(html.startsWith('<!doctype html>')).toBe(true);
    expect(html).toContain('--accent: #1b6a4c');
    expect(html).toContain('--accent-bg: #d3e6d9');
    expect(html).not.toContain('#2b84d6');
    expect(html).not.toContain('#f3f9ff');
    expect(html).toContain('示例&lt;公司&gt;');
    expect(html).toContain('Agent JD &lt;script&gt;alert(1)&lt;/script&gt;');
    expect(html).not.toContain('<script>alert(1)</script>');
    expect(html).not.toContain('href="javascript:alert(1)"');
    expect(html).toContain('href="https://example.com/job"');
    expect(html).toContain('@media print');
    expect(html).toContain('个人题库参考（命中 1 / 共 1 题）');
    expect(html).toContain('P2-01');
    expect(html).toContain('class="reference-answer"');
    expect(html).toContain('先按租户注册工具白名单');
  });

  it('HTML 导出读取当前主题并过滤会逃出样式块的非法值', () => {
    document.documentElement.style.setProperty('--accent', '#a8661f');
    document.documentElement.style.setProperty('--accent-bg', '#fef7ed');
    try {
      const palette = resolveInterviewPlanExportPalette();
      expect(palette.accent).toBe('#a8661f');
      expect(palette.accentBg).toBe('#fef7ed');
      const html = buildInterviewPlanHtml(samplePlan, palette);
      expect(html).toContain('--accent: #a8661f');
      expect(html).toContain('--accent-bg: #fef7ed');

      const unsafe = buildInterviewPlanHtml(samplePlan, {
        ...palette,
        accent: 'red; } body { display:none',
      });
      expect(unsafe).not.toContain('display:none');
      expect(unsafe).toContain('--accent: #1b6a4c');
    } finally {
      document.documentElement.style.removeProperty('--accent');
      document.documentElement.style.removeProperty('--accent-bg');
    }
  });

  it('计划页样式跟随主题变量，主题 Header/Sidebar 规则不劫持内容区 header/aside', () => {
    const planCss = readFileSync(resolve(process.cwd(), 'src/components/interview/InterviewPlanTab.css'), 'utf8');
    expect(planCss).not.toMatch(/--ip-blue-|#2b84d6|#1d6fb8|#f3f9ff/);
    expect(planCss).toContain('var(--accent)');
    expect(planCss).toContain('var(--bg-card)');

    const globalCss = readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf8');
    expect(globalCss).not.toMatch(/\[data-theme="[^"]+"\]\s+header\s*\{/);
    expect(globalCss).not.toMatch(/\[data-theme="[^"]+"\]\s+aside\s*\{/);
    expect(globalCss).toContain('header.app-top-header');
    expect(globalCss).toContain('aside.app-sidebar');
  });

  it('文件名清理非法字符且保留扩展名', () => {
    expect(buildPlanFilename(samplePlan, 'md')).toMatch(/^面试计划-示例-公司-.*\.md$/);
    expect(buildPlanFilename(samplePlan, 'html').endsWith('.html')).toBe(true);
  });
});