import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { APP_BUILD, APP_TITLE, APP_VERSION, APP_VERSION_LABEL, pageTitle } from '../config/appMeta';

const pkg = JSON.parse(
  readFileSync(resolve(process.cwd(), 'package.json'), 'utf8'),
) as { version: string };

describe('app meta', () => {
  it('derives the product version from package.json', () => {
    expect(APP_VERSION).toBe(pkg.version);
    expect(APP_VERSION_LABEL).toBe(`v${pkg.version}`);
    expect(APP_TITLE).toBe(`P2 ${pkg.version} Media · 灵境工作台`);
    expect(APP_BUILD.length).toBeGreaterThan(0);
  });

  it('prefixes page titles without losing the release version', () => {
    expect(pageTitle('笔记')).toBe(`笔记 · P2 ${pkg.version} Media`);
    expect(pageTitle()).toBe(APP_TITLE);
  });

  it('keeps index.html on template placeholders filled at build time', () => {
    const html = readFileSync(resolve(process.cwd(), 'index.html'), 'utf8');

    expect(html).toContain('<title>P2 __APP_VERSION__ Media · 灵境工作台</title>');
    expect(html).toContain('lang="zh-CN"');
  });
});