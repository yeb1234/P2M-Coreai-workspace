import type { ActiveView } from '../stores/uiStore';
import { isPageEnabled } from './appProfile';

/**
 * 页面 id 到 URL 的轻量映射。
 *
 * 刻意不放在 pageRegistry.tsx：那个文件会 import 全部页面组件和 30+ 个图标，
 * 登录页只为了应用主题读一下 uiStore，不应该把整张页面表拖进首屏。
 */
const ALL_VIEW_PATHS: Record<ActiveView, string> = {
  dashboard: '',
  todo: 'todo',
  calendar: 'calendar',
  calendar2: 'calendar2',
  notes: 'notes',
  mdnotes: 'mdnotes',
  pomodoro: 'pomodoro',
  timecenter: 'timecenter',
  video: 'video',
  videopreview: 'video-preview',
  media: 'media',
  transcribe: 'transcribe',
  learning: 'learning',
  memory: 'memory',
  journey: 'journey',
  health: 'health',
  compare: 'compare',
  shop: 'shop',
  esports: 'esports',
  stats: 'stats',
  reader: 'reader',
  snippets: 'snippets',
  habits: 'habits',
  flashcards: 'flashcards',
  bookmarks: 'bookmarks',
  tokens: 'tokens',
  leetcode: 'leetcode',
  interview: 'interview',
  codenav: 'codenav',
  aiagent: 'aiagent',
  openclaw: 'openclaw',
  hermes: 'hermes',
  settings: 'settings',
};

export const VIEW_PATH: Record<ActiveView, string> = Object.fromEntries(
  (Object.entries(ALL_VIEW_PATHS) as Array<[ActiveView, string]>).filter(([id]) => isPageEnabled(id)),
) as Record<ActiveView, string>;
