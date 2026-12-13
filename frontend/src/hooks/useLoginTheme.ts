import { useEffect } from 'react';
import { LAST_THEME_STORAGE_KEY, THEME_PRESETS, applyTheme } from '../lib/themes';
import { IS_LITE } from '../config/appProfile';

/**
 * 登录页的主题兜底。
 *
 * uiStore 是按用户分区持久化的，登出后拿不到上一个账号的 themeId；
 * 这里只读取一个不含业务数据的「最后一次主题」标记，让登录门厅保持
 * 用户刚离开时的样子。登录进入工作台后，仍以 uiStore 恢复出的主题为准。
 *
 * Lite 是独立的轻量产品入口，登录页固定用「公司简约」的淡蓝企业风，
 * 不和 Media 的青玉案/深色主题混在一起；进工作台后仍按用户自己的主题。
 */
export function useLoginTheme(enabled: boolean, active: boolean) {
  useEffect(() => {
    if (!enabled || !active) return;

    try {
      const stored = window.localStorage.getItem(LAST_THEME_STORAGE_KEY);
      const targetId = IS_LITE ? 'corporate' : stored;
      const preset = THEME_PRESETS.find((theme) => theme.id === targetId);
      if (preset) applyTheme(preset.id, preset.vars);
    } catch {
      /* localStorage 不可用时保持默认主题 */
    }
  }, [enabled, active]);
}
