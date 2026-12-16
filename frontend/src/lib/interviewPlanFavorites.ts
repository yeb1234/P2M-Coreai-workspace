/**
 * 生成面试题的星标收藏存储。
 *
 * 生成题不是静态题库条目，多数没有 bankQuestionId，因此复用题库的
 * InterviewCardState 会污染题库统计。这里按当前登录用户在浏览器本地保存，
 * 以题干归一化文本作为 key：同一道题在不同历史计划 / 刷新后仍能认出来。
 */
import { userScopedStorage } from './userScopedStorage';

export const PLAN_QUESTION_FAVORITES_KEY = 'p2.interview.plan.favorites.v1';

export interface PlanQuestionFavorite {
  /** 题干片段，仅方便排查与后续做收藏列表，不作为匹配依据。 */
  preview: string;
  company?: string;
  role?: string;
  starredAt: string;
}

export type PlanQuestionFavoriteMap = Record<string, PlanQuestionFavorite>;

/** 去掉空白与常见标点、统一小写，避免模型换行或标点变化导致星标丢失。 */
export function normalizePlanQuestionFavoriteKey(question: string): string {
  return String(question || '')
    .replace(/\s+/g, ' ')
    .replace(/[，。？！、；：,.?!;:'"“”‘’（）()【】[\]《》<>—\-_/\\]/g, '')
    .trim()
    .toLowerCase()
    .slice(0, 300);
}

function isFavoriteRecord(value: unknown): value is PlanQuestionFavorite {
  if (!value || typeof value !== 'object') return false;
  const record = value as Partial<PlanQuestionFavorite>;
  return typeof record.starredAt === 'string' && typeof record.preview === 'string';
}

export function readPlanQuestionFavorites(): PlanQuestionFavoriteMap {
  try {
    const raw = userScopedStorage.getItem(PLAN_QUESTION_FAVORITES_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as unknown;
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    const result: PlanQuestionFavoriteMap = {};
    for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
      if (!key || !isFavoriteRecord(value)) continue;
      result[key] = {
        preview: value.preview,
        starredAt: value.starredAt,
        ...(value.company ? { company: value.company } : {}),
        ...(value.role ? { role: value.role } : {}),
      };
    }
    return result;
  } catch {
    return {};
  }
}

export function writePlanQuestionFavorites(map: PlanQuestionFavoriteMap): void {
  try {
    // 最多保留最近 500 条，避免 localStorage 长期膨胀；超出时按收藏时间淘汰最旧的。
    const entries = Object.entries(map);
    if (entries.length > 500) {
      entries.sort((a, b) => b[1].starredAt.localeCompare(a[1].starredAt));
      const trimmed: PlanQuestionFavoriteMap = {};
      for (const [key, value] of entries.slice(0, 500)) trimmed[key] = value;
      userScopedStorage.setItem(PLAN_QUESTION_FAVORITES_KEY, JSON.stringify(trimmed));
      return;
    }
    userScopedStorage.setItem(PLAN_QUESTION_FAVORITES_KEY, JSON.stringify(map));
  } catch {
    /* 隐私模式或配额失败时仅本次会话生效，不阻塞页面 */
  }
}

/** 记录生成题是否已点过「加入题库」，刷新/切换历史后按钮仍显示「已在题库」。 */
export const PLAN_QUESTION_BANK_ADDS_KEY = 'p2.interview.plan.bankAdds.v1';

export interface PlanQuestionBankAdd {
  questionId: string;
  preview: string;
  addedAt: string;
  company?: string;
  role?: string;
}

export type PlanQuestionBankAddMap = Record<string, PlanQuestionBankAdd>;

function isBankAddRecord(value: unknown): value is PlanQuestionBankAdd {
  if (!value || typeof value !== 'object') return false;
  const record = value as Partial<PlanQuestionBankAdd>;
  return (
    typeof record.questionId === 'string' &&
    record.questionId.length > 0 &&
    typeof record.addedAt === 'string' &&
    typeof record.preview === 'string'
  );
}

export function readPlanQuestionBankAdds(): PlanQuestionBankAddMap {
  try {
    const raw = userScopedStorage.getItem(PLAN_QUESTION_BANK_ADDS_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as unknown;
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    const result: PlanQuestionBankAddMap = {};
    for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
      if (!key || !isBankAddRecord(value)) continue;
      result[key] = {
        questionId: value.questionId,
        preview: value.preview,
        addedAt: value.addedAt,
        ...(value.company ? { company: value.company } : {}),
        ...(value.role ? { role: value.role } : {}),
      };
    }
    return result;
  } catch {
    return {};
  }
}

export function writePlanQuestionBankAdds(map: PlanQuestionBankAddMap): void {
  try {
    const entries = Object.entries(map);
    if (entries.length > 500) {
      entries.sort((a, b) => b[1].addedAt.localeCompare(a[1].addedAt));
      const trimmed: PlanQuestionBankAddMap = {};
      for (const [key, value] of entries.slice(0, 500)) trimmed[key] = value;
      userScopedStorage.setItem(PLAN_QUESTION_BANK_ADDS_KEY, JSON.stringify(trimmed));
      return;
    }
    userScopedStorage.setItem(PLAN_QUESTION_BANK_ADDS_KEY, JSON.stringify(map));
  } catch {
    /* 隐私模式或配额失败时仅本次会话生效，不阻塞页面 */
  }
}