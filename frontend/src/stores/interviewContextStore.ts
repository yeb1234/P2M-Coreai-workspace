import { create } from 'zustand';
import type { InterviewQuestion, KnowledgeArticle } from '../data/interview/types';

export interface InterviewProjectGroup {
  label: string;
  count: number;
  mastered: number;
}

export interface InterviewPlanDraftContext {
  company: string;
  role: string;
  salary: string;
  durationMinutes: number;
  styles: string[];
  jdExcerpt: string;
  resumeExcerpt: string;
  hasPlan: boolean;
  updatedAt: number;
}

export interface InterviewBookLocation {
  bookId: string;
  page: number;
  totalPages: number;
  title: string;
  /** 当前页原文开头，供助手回答「这一页讲什么」；不把整本书塞进全局。 */
  text: string;
}

/**
 * 面试页给灵境小助手看的轻量上下文。
 *
 * 不把 350 道题的 JSON 再挂到全局：页面打开题目时只把当前这一道题的
 * 对象放进来，聊天请求按需取；离开页面由面试页清空。
 */
interface InterviewContextState {
  tab: string;
  activeQuestion: InterviewQuestion | null;
  activeArticle: KnowledgeArticle | null;
  bookLocation: InterviewBookLocation | null;
  /** 项目特训当前按简历组聚合的题量；由题库页写入，供助手回答「有几组/每组几题」。 */
  projectGroups: InterviewProjectGroup[] | null;
  /** AI 面试计划页当前表单摘要；只截取前文，避免把整份简历反复塞进全局订阅。 */
  planDraft: InterviewPlanDraftContext | null;
  setTab: (tab: string) => void;
  setActiveQuestion: (question: InterviewQuestion | null) => void;
  setActiveArticle: (article: KnowledgeArticle | null) => void;
  setBookLocation: (location: InterviewBookLocation | null) => void;
  setProjectGroups: (groups: InterviewProjectGroup[] | null) => void;
  setPlanDraft: (draft: InterviewPlanDraftContext | null) => void;
}

export const useInterviewContextStore = create<InterviewContextState>()((set) => ({
  tab: 'all',
  activeQuestion: null,
  activeArticle: null,
  bookLocation: null,
  projectGroups: null,
  planDraft: null,
  setTab: (tab) => set({ tab }),
  setActiveQuestion: (activeQuestion) => set({ activeQuestion }),
  setActiveArticle: (activeArticle) => set({ activeArticle }),
  setBookLocation: (bookLocation) => set({ bookLocation }),
  setProjectGroups: (projectGroups) => set({ projectGroups }),
  setPlanDraft: (planDraft) => set({ planDraft }),
}));
