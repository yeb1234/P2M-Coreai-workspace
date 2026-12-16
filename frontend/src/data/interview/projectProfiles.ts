import projectProfileData from './projectProfiles.json';
import type { InterviewQuestion } from './types';

/**
 * 项目档案是「我自己的项目」模式的唯一事实源。
 *
 * 这里只放能拿去面试里讲、且当前项目真实存在的约束与证据，不写愿景。
 * 2026-12-16 起以 147 看板线上 projects.json（updated 2026-12-15）为准；
 * 旧题里还保留的 SimTrack / HarnessAuto / 全栈抽卡 用 *_LEGACY 单独隔离，
 * 避免新项目档案被旧题误用。
 *
 * 数据实际存放在同目录的 `projectProfiles.json`，前端与后端助手工具共用，
 * 避免项目状态出现两份口径。
 */
export interface ProjectProfile {
  id: string;
  short: string;
  name: string;
  role: string;
  summary: string;
  stack: string[];
  proofs: string[];
  focus: string[];
  boundaries: string[];
}

export const PROJECT_PROFILES: ProjectProfile[] = projectProfileData.profiles as ProjectProfile[];

const PROFILE_MAP = new Map(PROJECT_PROFILES.map((profile) => [profile.id, profile]));

/** 项目题到项目档案的显式映射；不靠关键词猜。 */
export const PROFILE_BY_QUESTION: Record<string, string> = projectProfileData.profileByQuestion;

export function profileForQuestion(
  question: Pick<InterviewQuestion, 'id' | 'type'> & { projectId?: string | null },
): ProjectProfile | null {
  if (question.type !== 'project') return null;
  const id = question.projectId || PROFILE_BY_QUESTION[question.id];
  return id ? PROFILE_MAP.get(id) ?? null : null;
}

export function projectProfilePrompt(profile: ProjectProfile): string {
  return [
    `项目：${profile.name}（${profile.short}）`,
    `定位：${profile.role}`,
    `一句话：${profile.summary}`,
    `技术栈：${profile.stack.join('、')}`,
    '真实证据：',
    ...profile.proofs.map((item) => `- ${item}`),
    `面试官会追：${profile.focus.join('、')}`,
    '已知边界：',
    ...profile.boundaries.map((item) => `- ${item}`),
  ].join('\n');
}