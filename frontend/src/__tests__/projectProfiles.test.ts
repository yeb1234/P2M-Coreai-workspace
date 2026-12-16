import { describe, expect, it } from 'vitest';
import { PROJECT_PROFILES, profileForQuestion } from '../data/interview/projectProfiles';

function profile(id: string) {
  return PROJECT_PROFILES.find((item) => item.id === id);
}

describe('项目档案以 147 看板最新口径为准', () => {
  it('P12 使用 2026-12-15 的 Harness 研发中台口径', () => {
    const p12 = profile('P12');
    expect(p12?.name).toContain('P12 企业 Harness 研发中台');
    expect(p12?.stack).toContain('DeepSeek Harness');
    expect(p12?.stack).toContain('MinIO/S3');
    expect(p12?.proofs.join('\n')).toContain('S1–S8');
    expect(p12?.proofs.join('\n')).toContain('多 Agent 交叉');
    expect(p12?.proofs.join('\n')).toContain('对象存储');
    expect(p12?.proofs.join('\n')).toContain('P12M');
  });

  it('P1 / P7 / P8 已更新为 147 当前项目，而不是旧名', () => {
    expect(profile('P1')?.name).toBe('P1 SlimTrack');
    expect(profile('P7')?.name).toBe('P7 企业 Harness 资源管理');
    expect(profile('P8')?.name).toBe('P8 PROOF 全栈评审台');
    expect(profile('P1')?.name).not.toContain('SimTrack');
    expect(profile('P7')?.name).not.toContain('HarnessAuto');
    expect(profile('P8')?.name).not.toContain('抽卡');
  });

  it('P2 / P5 使用 147 最新技术栈与能力描述', () => {
    expect(profile('P2')?.name).toBe('P2 灵境 CoreAI 学习助手');
    expect(profile('P2')?.proofs.join('\n')).toContain('Windows 桌面端 exe');
    expect(profile('P5')?.stack).toContain('Neo4j');
    expect(profile('P5')?.proofs.join('\n')).toContain('Wiki');
  });

  it('旧项目题仍映射到隔离的旧档案，不误用新项目背景', () => {
    expect(profileForQuestion({ id: 'X-PROJ-05', type: 'project' })).toMatchObject({ id: 'P8_LEGACY' });
    expect(profileForQuestion({ id: 'X-PROJ-06', type: 'project' })).toMatchObject({ id: 'P7_LEGACY' });
    expect(profileForQuestion({ id: 'X-PROJ-07', type: 'project' })).toMatchObject({ id: 'P1_LEGACY' });
    expect(profileForQuestion({ id: 'X-PROJ-10', type: 'project' })).toMatchObject({ id: 'P7_LEGACY' });
  });
});