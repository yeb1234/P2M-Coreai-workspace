import { IS_LITE } from './appProfile';

// 版本号只有一个事实源：frontend/package.json 的 version，由 vite.config.ts 注入 __APP_VERSION__。
// 每次具体制作（新功能 / 修复 / 调整）按约定 bump package.json，页面左上角与标题自动跟着变。
export const APP_VERSION = __APP_VERSION__;
export const APP_BUILD =
  typeof __APP_BUILD_STAMP__ === 'string' && __APP_BUILD_STAMP__.trim()
    ? __APP_BUILD_STAMP__.trim()
    : 'dev';
export const APP_VERSION_LABEL = `v${APP_VERSION}`;
export const APP_BRAND = 'P2';
export const APP_EDITION = IS_LITE ? 'Lite' : 'Media';
export const APP_TITLE = `${APP_BRAND} ${APP_VERSION} ${APP_EDITION} · 灵境工作台`;

export function pageTitle(label?: string): string {
  return label ? `${label} · ${APP_BRAND} ${APP_VERSION} ${APP_EDITION}` : APP_TITLE;
}