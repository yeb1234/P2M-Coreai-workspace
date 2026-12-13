import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { useThemeScheduler } from '../hooks/useThemeScheduler';
import { useUIStore } from '../stores/uiStore';
import { applyTheme, THEME_PRESETS, type ThemeScheduleRule } from '../lib/themes';

const alwaysNight: ThemeScheduleRule = {
  id: 'test-always-night',
  name: '测试常驻夜间',
  weekdays: [0, 1, 2, 3, 4, 5, 6],
  startTime: '00:00',
  endTime: '23:59',
  themeId: 'jade-scroll-night',
  enabled: true,
};

const jade = THEME_PRESETS.find((theme) => theme.id === 'jade-scroll')!;
const mist = THEME_PRESETS.find((theme) => theme.id === 'mist-office')!;

beforeEach(() => {
  applyTheme(jade.id, jade.vars);
  useUIStore.setState({
    themeId: 'jade-scroll',
    customTheme: null,
    themeScheduleEnabled: true,
    themeScheduleRules: [alwaysNight],
  });
});

afterEach(() => {
  useUIStore.setState({
    themeId: 'jade-scroll',
    themeScheduleEnabled: false,
    themeScheduleRules: [],
  });
  document.documentElement.removeAttribute('data-theme');
});

describe('useThemeScheduler', () => {
  it('applies the active rule only while auto schedule is enabled', () => {
    const hook = renderHook(() => useThemeScheduler(true));

    expect(document.documentElement.getAttribute('data-theme')).toBe('jade-scroll-night');

    act(() => {
      useUIStore.getState().setThemeScheduleEnabled(false);
    });

    expect(document.documentElement.getAttribute('data-theme')).toBe('jade-scroll');
    hook.unmount();
  });

  it('keeps the manual theme when auto schedule starts disabled', () => {
    applyTheme(mist.id, mist.vars);
    useUIStore.setState({
      themeId: 'mist-office',
      themeScheduleEnabled: false,
    });

    const hook = renderHook(() => useThemeScheduler(true));

    expect(document.documentElement.getAttribute('data-theme')).toBe('mist-office');
    hook.unmount();
  });
});
