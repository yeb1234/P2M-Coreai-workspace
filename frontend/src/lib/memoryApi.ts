import { API_BASE, resolveApiPath } from './apiBase';
import { apiFetch } from './videoApi';

export type MemoryStatus = 'pending' | 'confirmed' | 'rejected';
export type MemoryKind = 'fact' | 'preference' | 'goal' | 'constraint' | 'ability';

export interface MemoryItem {
  id: string;
  kind: MemoryKind | string;
  content: string;
  source: string;
  importance: number;
  pinned: boolean;
  confidence: number;
  hit_count: number;
  status: MemoryStatus;
  expires_at: string | null;
  source_session_id: string | null;
  source_message_id: string | null;
  reviewed_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  superseded: boolean;
  conflict_ids: string[];
  conflict_count: number;
}

export interface MemoryConflict {
  id: string;
  content: string;
  kind: string;
  status: MemoryStatus;
  source: string;
  confidence: number;
  similarity: number;
  reason: string;
}

export interface MemoryProfile {
  nickname: string;
  occupation: string;
  goal: string;
  learning_habits: string;
  timezone: string;
  weekly_hours: number;
  language: string;
}

export interface MemoryPersona {
  tone: string;
  proactivity: string;
  cite_sources: boolean;
  freeform: string;
}

export interface MemoryProfileResponse {
  profile: MemoryProfile;
  persona: MemoryPersona;
}

export interface MemoryItemPatch {
  content?: string;
  kind?: string;
  importance?: number;
  pinned?: boolean;
  status?: MemoryStatus;
  ttl_days?: number;
}

export interface MemoryImportPreviewItem {
  index: number;
  action: 'create' | 'update';
  id: string | null;
  content: string;
  kind: string;
  status: string;
  conflict_ids: string[];
}

export interface MemoryImportResult {
  ok: boolean;
  dry_run: boolean;
  summary: {
    created: number;
    updated: number;
    deleted: number;
    conflicts: number;
  };
  items?: MemoryImportPreviewItem[];
  profile_changed?: boolean;
  persona_changed?: boolean;
  conflict_count?: number;
}

export function fetchMemoryProfile(): Promise<MemoryProfileResponse> {
  return apiFetch<MemoryProfileResponse>('/api/memory/profile');
}

export function saveMemoryProfile(
  profile: MemoryProfile,
  persona: MemoryPersona,
): Promise<{ ok: boolean }> {
  return apiFetch<{ ok: boolean }>('/api/memory/profile', {
    method: 'PUT',
    body: JSON.stringify({ profile, persona }),
  });
}

export function fetchMemoryItems(params?: {
  kind?: string;
  status?: MemoryStatus;
  includeSuperseded?: boolean;
}): Promise<MemoryItem[]> {
  const query = new URLSearchParams();
  if (params?.kind) query.set('kind', params.kind);
  if (params?.status) query.set('status', params.status);
  if (params?.includeSuperseded) query.set('include_superseded', 'true');
  const suffix = query.toString() ? `?${query.toString()}` : '';
  return apiFetch<MemoryItem[]>(`/api/memory/items${suffix}`);
}

export function createMemoryItem(payload: {
  content: string;
  kind: string;
  importance?: number;
}): Promise<MemoryItem> {
  return apiFetch<MemoryItem>('/api/memory/items', {
    method: 'POST',
    body: JSON.stringify({ importance: 3, ...payload }),
  });
}

export function updateMemoryItem(id: string, patch: MemoryItemPatch): Promise<MemoryItem> {
  return apiFetch<MemoryItem>(`/api/memory/items/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  });
}

export function deleteMemoryItem(id: string): Promise<{ ok: boolean; id: string }> {
  return apiFetch(`/api/memory/items/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

export function fetchMemoryConflicts(id: string): Promise<MemoryConflict[]> {
  return apiFetch<MemoryConflict[]>(`/api/memory/items/${encodeURIComponent(id)}/conflicts`);
}

export async function exportMemoryFile(): Promise<Blob> {
  const response = await fetch(resolveApiPath('/api/memory/export'), {
    method: 'GET',
    credentials: API_BASE ? 'include' : 'same-origin',
    headers: { Accept: 'application/json' },
  });
  if (!response.ok) {
    const text = await response.text().catch(() => '');
    throw new Error(text ? `导出失败：${text.slice(0, 160)}` : `导出失败（HTTP ${response.status}）`);
  }
  return response.blob();
}

export function importMemory(payload: Record<string, unknown>): Promise<MemoryImportResult> {
  return apiFetch<MemoryImportResult>('/api/memory/import', {
    method: 'POST',
    body: JSON.stringify(payload),
    timeoutMs: 60000,
  });
}
