import type {
  InterviewPlan,
  InterviewPlanStyle,
  InterviewPlanSource,
} from '../data/interview/types';

/** 与后端 interview_plan.py 保持一致的风格与时长估算。 */
export const PLAN_STYLE_OPTIONS: Array<{
  key: InterviewPlanStyle;
  label: string;
  hint: string;
  minutes: number;
}> = [
  { key: 'scenario', label: '场景题', hint: '真实业务约束、取舍与降级', minutes: 7 },
  { key: 'project', label: '围绕项目', hint: '深挖简历项目的实现与指标', minutes: 6 },
  { key: 'advanced', label: '高级进阶', hint: '架构、排障、成本与安全', minutes: 6 },
  { key: 'basic', label: '基础概念', hint: '定义、机制与底层原理', minutes: 4 },
  { key: 'handwrite', label: '手写题', hint: '函数 / 算法 / 伪代码实现', minutes: 10 },
];

export const DEFAULT_PLAN_STYLES: InterviewPlanStyle[] = ['scenario', 'project', 'advanced'];

const STYLE_MINUTES: Record<InterviewPlanStyle, number> = {
  basic: 4,
  scenario: 7,
  project: 6,
  advanced: 6,
  handwrite: 10,
};

export function normalizePlanStyles(styles: InterviewPlanStyle[]): InterviewPlanStyle[] {
  const valid = new Set(PLAN_STYLE_OPTIONS.map((item) => item.key));
  const out: InterviewPlanStyle[] = [];
  for (const key of styles) {
    if (valid.has(key) && !out.includes(key)) out.push(key);
  }
  return out.length ? out : [...DEFAULT_PLAN_STYLES];
}

/** 题数 = 面试时长 / 风格平均单题分钟（含追问），限制 3–20 题；与后端一致。 */
export function estimatePlanQuestionCount(
  durationMinutes: number,
  styles: InterviewPlanStyle[],
): number {
  const duration = Math.max(15, Math.min(240, Math.round(Number(durationMinutes) || 60)));
  const keys = normalizePlanStyles(styles);
  const avg = keys.reduce((sum, key) => sum + STYLE_MINUTES[key], 0) / keys.length;
  return Math.max(3, Math.min(20, Math.round(duration / avg)));
}

function styledTitle(plan: InterviewPlan): string {
  return plan.title || `${plan.company || '目标公司'} · ${plan.role} 模拟面试计划`;
}

function metaLine(plan: InterviewPlan): string {
  const parts = [
    plan.company || '未指定公司',
    plan.role || '未指定岗位',
    plan.salary || '薪资未指定',
    `${plan.durationMinutes} 分钟`,
    `${plan.questions.length} 道题`,
    ...(plan.styleLabels || []),
  ];
  return parts.join(' · ');
}

export function buildInterviewPlanMarkdown(plan: InterviewPlan): string {
  const lines: string[] = [];
  lines.push(`# ${styledTitle(plan)}`);
  lines.push('');
  lines.push(`> ${metaLine(plan)}`);
  lines.push(`> 生成时间：${plan.generatedAt || '—'}`);
  lines.push('');

  if (plan.jobSummary || plan.candidateSummary || plan.strategy) {
    lines.push('## 一、岗位与候选人画像');
    lines.push('');
    if (plan.jobSummary) {
      lines.push('### 岗位画像');
      lines.push('');
      lines.push(plan.jobSummary);
      lines.push('');
    }
    if (plan.candidateSummary) {
      lines.push('### 候选人画像');
      lines.push('');
      lines.push(plan.candidateSummary);
      lines.push('');
    }
    if (plan.strategy) {
      lines.push('### 面试策略');
      lines.push('');
      lines.push(plan.strategy);
      lines.push('');
    }
  }

  if (plan.competencyWeights.length) {
    lines.push('## 二、能力权重');
    lines.push('');
    lines.push('| 能力维度 | 权重 | 说明 |');
    lines.push('| --- | ---: | --- |');
    for (const item of plan.competencyWeights) {
      lines.push(`| ${item.name} | ${item.weight}% | ${item.reason || '—'} |`);
    }
    lines.push('');
  }

  if (plan.timeline.length) {
    lines.push('## 三、面试节奏');
    lines.push('');
    lines.push('| 阶段 | 时长 | 目标 | 题数 |');
    lines.push('| --- | ---: | --- | ---: |');
    for (const item of plan.timeline) {
      lines.push(`| ${item.phase} | ${item.minutes} 分钟 | ${item.goal || '—'} | ${item.questionCount} |`);
    }
    lines.push('');
  }

  lines.push(`## 四、面试题（${plan.questions.length} 道）`);
  lines.push('');
  for (const q of plan.questions) {
    lines.push(`### ${q.order}. ${q.question}`);
    lines.push('');
    lines.push(`**${q.typeLabel} · ${q.difficulty} · 约 ${q.minutes} 分钟${q.bankQuestionId ? ` · 个人题库 ${q.bankQuestionId}` : ''}**`);
    lines.push('');
    if (q.why) {
      lines.push(`- 为什么问：${q.why}`);
    }
    if (q.assess.length) {
      lines.push(`- 考察点：${q.assess.join('；')}`);
    }
    if (q.followUps.length) {
      lines.push(`- 可能追问：${q.followUps.join(' / ')}`);
    }
    if (q.answerOutline.length) {
      lines.push('- 回答要点：');
      for (const point of q.answerOutline) {
        lines.push(`  - ${point}`);
      }
    }
    if (q.referenceAnswer) {
      lines.push('- 参考答案：');
      for (const paragraph of q.referenceAnswer.split(/\n+/).map((item) => item.trim()).filter(Boolean)) {
        lines.push(`  ${paragraph}`);
      }
    }
    lines.push('');
  }

  if (plan.resumeRisks.length) {
    lines.push('## 五、简历风险与待核实点');
    lines.push('');
    for (const item of plan.resumeRisks) lines.push(`- ${item}`);
    lines.push('');
  }
  if (plan.tips.length) {
    lines.push('## 六、准备建议');
    lines.push('');
    for (const item of plan.tips) lines.push(`- ${item}`);
    lines.push('');
  }
  if (plan.closingQuestions.length) {
    lines.push('## 七、建议反问');
    lines.push('');
    for (const item of plan.closingQuestions) lines.push(`- ${item}`);
    lines.push('');
  }

  const bankRefs = plan.bankReferences ?? [];
  lines.push(`## 八、个人题库参考（命中 ${plan.bankCitedCount ?? 0} / 共 ${bankRefs.length} 题）`);
  lines.push('');
  if (bankRefs.length) {
    for (const ref of bankRefs) {
      lines.push(`- [${ref.id}] ${ref.title}（${ref.trackLabel} · ${ref.typeLabel} · ${ref.difficulty || '未分级'}）— ${ref.question}`);
    }
  } else {
    lines.push('- 本次没有命中个人题库，题目由模型按 JD 与简历新生成。');
  }
  lines.push('');

  lines.push('## 九、联网检索来源');
  lines.push('');
  if (plan.webSearch?.used) {
    lines.push(`检索通道：${plan.webSearch.provider || '阿里云百炼 WebSearch MCP'}，共 ${plan.sources.length} 条来源。`);
    lines.push('');
  } else {
    lines.push(`联网检索未返回结果${plan.webSearch?.error ? `（${plan.webSearch.error}）` : ''}，以下为已尝试的检索词。`);
    lines.push('');
  }
  if (plan.webSearch?.queries?.length) {
    lines.push(`检索词：${plan.webSearch.queries.map((q) => `「${q}」`).join(' ')}`);
    lines.push('');
  }
  plan.sources.forEach((source, index) => {
    lines.push(`${index + 1}. [${source.title}](${source.url}) — ${source.hostname}`);
  });

  if (plan.provider || plan.model) {
    lines.push('');
    lines.push('---');
    lines.push(`生成通道：${plan.provider || '—'} / ${plan.model || '—'}${plan.latencyMs ? ` · ${(plan.latencyMs / 1000).toFixed(1)}s` : ''}`);
  }
  return `${lines.join('\n').trim()}\n`;
}

export function escapeHtml(value: unknown): string {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function safeHref(url: string): string {
  try {
    const parsed = new URL(url);
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') return parsed.toString();
  } catch {
    // ignore
  }
  return '';
}

function listHtml(items: string[], className = ''): string {
  if (!items.length) return '';
  const cls = className ? ` class="${className}"` : '';
  return `<ul${cls}>${items.map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul>`;
}

function sourcesHtml(sources: InterviewPlanSource[]): string {
  if (!sources.length) return '';
  return `<ol class="source-list">${sources
    .map((source) => {
      const href = safeHref(source.url);
      const title = escapeHtml(source.title || source.hostname || '来源');
      const host = escapeHtml(source.hostname || '');
      const snippet = source.snippet ? `<p>${escapeHtml(source.snippet)}</p>` : '';
      const link = href
        ? `<a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer">${title}</a>`
        : `<span>${title}</span>`;
      return `<li>${link}${host ? `<span class="host">${host}</span>` : ''}${snippet}</li>`;
    })
    .join('')}</ol>`;
}

/** 生成独立可打开的淡蓝色 HTML 面试计划，可直接打印成 PDF。 */
export function buildInterviewPlanHtml(plan: InterviewPlan): string {
  const title = escapeHtml(styledTitle(plan));
  const bankRefs = plan.bankReferences ?? [];
  const bankList = bankRefs.length
    ? `<ol class="source-list">${bankRefs
        .map(
          (ref) => `<li><strong>${escapeHtml(ref.id)}</strong> · ${escapeHtml(ref.title)}<span class="host">${escapeHtml(ref.trackLabel)} · ${escapeHtml(ref.typeLabel)} · ${escapeHtml(ref.difficulty || '未分级')}</span>${ref.question ? `<p>${escapeHtml(ref.question)}</p>` : ''}</li>`,
        )
        .join('')}</ol>`
    : '<p class="queries">本次没有命中个人题库，题目由模型按 JD 与简历新生成。</p>';

  const qCards = plan.questions
    .map((q) => {
      const assess = q.assess.length
        ? `<div class="q-block"><h4>考察点</h4>${listHtml(q.assess, 'inline-list')}</div>`
        : '';
      const follow = q.followUps.length
        ? `<div class="q-block"><h4>可能追问</h4>${listHtml(q.followUps)}</div>`
        : '';
      const outline = q.answerOutline.length
        ? `<div class="q-block"><h4>回答要点</h4>${listHtml(q.answerOutline, 'outline-list')}</div>`
        : '';
      const reference = q.referenceAnswer
        ? `<div class="reference-answer"><h4>参考答案</h4><p>${escapeHtml(q.referenceAnswer)}</p></div>`
        : '';
      return `<article class="question-card">
        <div class="q-head">
          <span class="q-number">${q.order}</span>
          <div class="q-tags">
            <span class="tag tag-type">${escapeHtml(q.typeLabel)}</span>
            <span class="tag tag-diff">${escapeHtml(q.difficulty)}</span>
            <span class="tag tag-time">约 ${q.minutes} 分钟</span>
            ${q.bankQuestionId ? `<span class="tag tag-bank">个人题库 ${escapeHtml(q.bankQuestionId)}</span>` : ''}
          </div>
        </div>
        <h3>${escapeHtml(q.question)}</h3>
        ${q.why ? `<p class="why"><strong>为什么问：</strong>${escapeHtml(q.why)}</p>` : ''}
        ${reference}${assess}${follow}${outline}
      </article>`;
    })
    .join('\n');

  const weights = plan.competencyWeights
    .map(
      (item) => `<div class="weight-row">
        <div class="weight-top"><strong>${escapeHtml(item.name)}</strong><span>${item.weight}%</span></div>
        <div class="bar"><i style="width:${Math.max(0, Math.min(100, item.weight))}%"></i></div>
        ${item.reason ? `<p>${escapeHtml(item.reason)}</p>` : ''}
      </div>`,
    )
    .join('');

  const timeline = plan.timeline
    .map(
      (item) => `<div class="time-row">
        <span class="time-dot"></span>
        <div><strong>${escapeHtml(item.phase)}</strong><em>${item.minutes} 分钟 · ${item.questionCount} 题</em><p>${escapeHtml(item.goal)}</p></div>
      </div>`,
    )
    .join('');

  const webBadge = plan.webSearch?.used
    ? `<span class="pill pill-ok">联网检索 MCP 已使用 · ${plan.sources.length} 条来源</span>`
    : `<span class="pill pill-warn">联网检索未返回来源</span>`;

  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>${title}</title>
<style>
  :root {
    --blue-900: #0c3b63;
    --blue-800: #0f4c81;
    --blue-700: #1d6fb8;
    --blue-600: #2b84d6;
    --blue-100: #dceeff;
    --blue-50: #f2f9ff;
    --line: #c9e2f8;
    --ink: #17324a;
    --muted: #59748c;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    color: var(--ink);
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif;
    background:
      radial-gradient(900px 360px at 12% -8%, #cfeaff 0%, transparent 70%),
      radial-gradient(760px 320px at 100% 0%, #e1f3ff 0%, transparent 72%),
      #f3f9ff;
    line-height: 1.68;
  }
  .page { max-width: 980px; margin: 0 auto; padding: 32px 20px 56px; }
  .hero {
    padding: 30px 32px;
    border: 1px solid var(--line);
    border-radius: 20px;
    background: linear-gradient(135deg, #e3f2ff 0%, #f7fbff 55%, #e8f5ff 100%);
    box-shadow: 0 18px 48px rgba(33, 111, 184, 0.10);
  }
  .eyebrow { font-size: 12px; letter-spacing: .14em; color: var(--blue-700); font-weight: 700; }
  h1 { margin: 8px 0 12px; font-size: clamp(24px, 3.4vw, 34px); line-height: 1.3; color: var(--blue-900); }
  .meta { display: flex; flex-wrap: wrap; gap: 8px; }
  .pill { display: inline-block; padding: 4px 11px; border-radius: 999px; font-size: 12px; font-weight: 600; background: #fff; border: 1px solid var(--line); color: var(--blue-800); }
  .pill-ok { background: #e4f6ee; border-color: #b8e4d2; color: #146a4b; }
  .pill-warn { background: #fff6e3; border-color: #f3d9a4; color: #8a5a09; }
  section { margin-top: 22px; }
  h2 { margin: 0 0 12px; font-size: 19px; color: var(--blue-900); display: flex; align-items: center; gap: 8px; }
  h2::before { content: ''; width: 4px; height: 18px; border-radius: 2px; background: var(--blue-600); }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 14px; }
  .card { background: #fff; border: 1px solid var(--line); border-radius: 16px; padding: 18px 20px; box-shadow: 0 8px 24px rgba(33, 111, 184, 0.06); }
  .card h3 { margin: 0 0 8px; font-size: 14px; color: var(--blue-700); }
  .card p { margin: 0; white-space: pre-wrap; }
  .weight-row { margin-bottom: 13px; }
  .weight-top { display: flex; justify-content: space-between; gap: 12px; font-size: 14px; }
  .bar { height: 8px; border-radius: 99px; background: #e4f1fc; overflow: hidden; margin: 5px 0; }
  .bar i { display: block; height: 100%; border-radius: 99px; background: linear-gradient(90deg, #4fa3ee, #1d6fb8); }
  .weight-row p { margin: 0; font-size: 12.5px; color: var(--muted); }
  .time-row { display: flex; gap: 12px; padding: 0 0 14px 2px; position: relative; }
  .time-row:not(:last-child)::before { content: ''; position: absolute; left: 6px; top: 14px; bottom: 0; width: 2px; background: var(--blue-100); }
  .time-dot { flex: 0 0 12px; width: 12px; height: 12px; margin-top: 5px; border-radius: 50%; background: var(--blue-600); box-shadow: 0 0 0 4px #dff0ff; }
  .time-row strong { display: block; font-size: 14px; }
  .time-row em { display: inline-block; font-style: normal; font-size: 12px; color: var(--blue-700); font-weight: 600; margin: 2px 0; }
  .time-row p { margin: 0; color: var(--muted); font-size: 13px; }
  .question-card { background: #fff; border: 1px solid var(--line); border-left: 4px solid var(--blue-600); border-radius: 16px; padding: 20px 22px; margin-bottom: 14px; box-shadow: 0 8px 24px rgba(33, 111, 184, 0.06); }
  .q-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }
  .q-number { display: inline-flex; align-items: center; justify-content: center; width: 30px; height: 30px; border-radius: 9px; background: var(--blue-800); color: #fff; font-weight: 700; font-size: 14px; }
  .q-tags { display: flex; flex-wrap: wrap; gap: 6px; }
  .tag { padding: 3px 9px; border-radius: 999px; font-size: 11.5px; font-weight: 600; }
  .tag-type { background: #e1f0ff; color: var(--blue-800); }
  .tag-diff { background: #eef5fb; color: #43627b; }
  .tag-time { background: #f1f8ff; color: var(--blue-700); }
  .tag-bank { background: #e4f6ee; color: #146a4b; }
  .question-card h3 { margin: 6px 0 10px; font-size: 17px; line-height: 1.55; color: #12304a; }
  .why { margin: 0 0 10px; padding: 10px 12px; background: var(--blue-50); border-radius: 10px; font-size: 13.5px; }
  .q-block { margin-top: 9px; }
  .q-block h4 { margin: 0 0 4px; font-size: 12.5px; color: var(--blue-700); letter-spacing: .02em; }
  .q-block ul { margin: 0; padding-left: 20px; font-size: 13.5px; }
  .q-block li { margin: 3px 0; }
  .inline-list { display: flex; flex-wrap: wrap; gap: 6px 18px; padding-left: 18px !important; }
  .outline-list li { color: #274a66; }
  .reference-answer { margin-top: 11px; padding: 11px 13px; border: 1px solid #cfe5fa; border-left: 3px solid var(--blue-600); border-radius: 9px; background: var(--blue-50); }
  .reference-answer h4 { margin: 0 0 4px; font-size: 12.5px; color: var(--blue-700); }
  .reference-answer p { margin: 0; font-size: 13.5px; line-height: 1.8; color: #1c4263; white-space: pre-wrap; }
  .plain-list { margin: 0; padding-left: 20px; font-size: 13.5px; }
  .plain-list li { margin: 5px 0; }
  .source-list { margin: 0; padding-left: 20px; font-size: 13px; }
  .source-list li { margin: 8px 0; }
  .source-list a { color: var(--blue-700); font-weight: 600; text-decoration: none; }
  .source-list .host { margin-left: 8px; color: var(--muted); font-size: 11.5px; }
  .source-list p { margin: 3px 0 0; color: var(--muted); font-size: 12.5px; }
  .queries { margin: 0 0 10px; color: var(--muted); font-size: 12.5px; }
  footer { margin-top: 26px; color: var(--muted); font-size: 12px; text-align: center; }
  @media print {
    body { background: #fff; }
    .page { max-width: none; padding: 0; }
    .hero, .card, .question-card { box-shadow: none; break-inside: avoid; }
    .question-card { break-inside: avoid; }
  }
</style>
</head>
<body>
<main class="page">
  <header class="hero">
    <div class="eyebrow">AI MOCK INTERVIEW PLAN · 面试计划</div>
    <h1>${title}</h1>
    <div class="meta">
      <span class="pill">${escapeHtml(plan.company || '未指定公司')}</span>
      <span class="pill">${escapeHtml(plan.role || '未指定岗位')}</span>
      <span class="pill">${escapeHtml(plan.salary || '薪资未指定')}</span>
      <span class="pill">${plan.durationMinutes} 分钟</span>
      <span class="pill">${plan.questions.length} 道题</span>
      ${plan.styleLabels.map((label) => `<span class="pill">${escapeHtml(label)}</span>`).join('')}
      ${webBadge}
    </div>
  </header>

  <section>
    <h2>岗位与候选人画像</h2>
    <div class="grid">
      <article class="card"><h3>岗位画像</h3><p>${escapeHtml(plan.jobSummary || '—')}</p></article>
      <article class="card"><h3>候选人画像</h3><p>${escapeHtml(plan.candidateSummary || '—')}</p></article>
    </div>
    ${plan.strategy ? `<article class="card" style="margin-top:14px"><h3>面试策略</h3><p>${escapeHtml(plan.strategy)}</p></article>` : ''}
  </section>

  ${weights ? `<section><h2>能力权重</h2><article class="card">${weights}</article></section>` : ''}
  ${timeline ? `<section><h2>面试节奏</h2><article class="card">${timeline}</article></section>` : ''}

  <section>
    <h2>面试题（${plan.questions.length} 道）</h2>
    ${qCards}
  </section>

  ${plan.resumeRisks.length ? `<section><h2>简历风险与待核实点</h2><article class="card">${listHtml(plan.resumeRisks, 'plain-list')}</article></section>` : ''}
  ${plan.tips.length ? `<section><h2>准备建议</h2><article class="card">${listHtml(plan.tips, 'plain-list')}</article></section>` : ''}
  ${plan.closingQuestions.length ? `<section><h2>建议反问</h2><article class="card">${listHtml(plan.closingQuestions, 'plain-list')}</article></section>` : ''}

  <section>
    <h2>个人题库参考（命中 ${plan.bankCitedCount ?? 0} / 共 ${bankRefs.length} 题）</h2>
    <article class="card">${bankList}</article>
  </section>

  <section>
    <h2>联网检索来源</h2>
    <article class="card">
      ${plan.webSearch?.queries?.length ? `<p class="queries">检索词：${plan.webSearch.queries.map((q) => `「${escapeHtml(q)}」`).join(' ')}</p>` : ''}
      ${sourcesHtml(plan.sources) || `<p class="queries">${escapeHtml(plan.webSearch?.error || '本次没有返回可展示的网页来源。')}</p>`}
    </article>
  </section>

  <footer>
    生成时间：${escapeHtml(plan.generatedAt || '—')}${plan.provider ? ` · 通道：${escapeHtml(plan.provider)} / ${escapeHtml(plan.model || '—')}` : ''}${plan.latencyMs ? ` · ${(plan.latencyMs / 1000).toFixed(1)}s` : ''}
  </footer>
</main>
</body>
</html>
`;
}

export function buildPlanFilename(plan: InterviewPlan, ext: 'md' | 'html'): string {
  const stamp = (plan.generatedAt || new Date().toISOString()).replace(/[:.]/g, '-').slice(0, 19);
  const base = `面试计划-${plan.company || '目标公司'}-${plan.role || '岗位'}-${stamp}`
    .replace(/[\\/:*?"<>|\s]+/g, '-')
    .replace(/-+/g, '-')
    .slice(0, 90);
  return `${base}.${ext}`;
}

/** 浏览器端下载文本文件；非浏览器环境直接忽略。 */
export function downloadTextFile(filename: string, content: string, mime: string): void {
  if (typeof document === 'undefined' || typeof URL === 'undefined') return;
  const blob = new Blob([content], { type: `${mime};charset=utf-8` });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1500);
}