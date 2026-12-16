import { useCallback, useEffect, useState } from 'react';
import { RefreshCw, Save, Trash2, Plus, Pencil, X, RotateCcw, Radar, Check } from 'lucide-react';
import { useAIStore } from '../../stores';
import {
  buildAIRequestSystemPrompt,
  DEFAULT_PROMPT_TEMPLATES,
  LITE_PROMPT_TEMPLATES,
} from '../../lib/aiPromptDefaults';
import { IS_LITE } from '../../config/appProfile';
import {
  ApiError,
  MASKED_SECRET,
  applyAssistantPreset,
  createAssistantPreset,
  deleteAssistantPreset,
  fetchAssistantLlmHealth,
  fetchAssistantModels,
  fetchAssistantPresets,
  fetchAssistantRuntimeSettings,
  probeAssistantLocalServices,
  saveAssistantRuntimeSettings,
  testAssistantConnection,
  type AssistantLlmHealth,
  type AssistantLocalProbeItem,
  type AssistantPresetDto,
  type AssistantPresetScope,
  type AssistantRuntimeSettingsDto,
  type LlmUsagePolicy,
} from '../../lib/videoApi';
import { playInteractionSound } from '../../lib/sounds';

const ACTIVE_PROMPT_TEMPLATES = IS_LITE ? LITE_PROMPT_TEMPLATES : DEFAULT_PROMPT_TEMPLATES;

const POLICY_OPTIONS: Array<{ value: LlmUsagePolicy; label: string }> = [
  { value: 'local_first', label: '先本地，失败后外部' },
  { value: 'external_first', label: '先外部，失败后本地' },
  { value: 'local_only', label: '只用本地' },
  { value: 'external_only', label: '只用外部' },
];

const POLICY_HINTS: Record<LlmUsagePolicy, string> = {
  local_first: '本地 Qwen4 为主，本地超时/报错后自动切 DeepSeek；离线优先。',
  external_first: 'DeepSeek 为主，外部失败后切本地 Qwen4；质量和速度优先。',
  local_only: '外部完全关闭，只走本地；适合断网演示。',
  external_only: '只走 DeepSeek，本地不参与；适合云端或本地未加载时。',
};

const PRESET_SCOPE_LABELS: Record<AssistantPresetScope, string> = {
  local: '本地通道',
  external: '外部通道',
  all: '两条通道',
};

/** 版本卡片第二行：运行模式 + 该版本覆盖到的模型，够判断要不要应用。 */
function presetSummary(preset: AssistantPresetDto): string {
  const values = preset.values;
  const policy = values.llm_usage_policy
    ? POLICY_OPTIONS.find((item) => item.value === values.llm_usage_policy)?.label ?? values.llm_usage_policy
    : '运行模式不变';
  const parts = [`运行模式：${policy}`];
  if (preset.scope !== 'external' && values.local_model) parts.push(`本地 ${values.local_model}`);
  if (preset.scope !== 'local' && values.external_model) parts.push(`外部 ${values.external_model}`);
  return parts.join(' · ');
}

const EXTERNAL_QUICK_MODELS = [
  { id: 'deepseek-v4.1-flash-1017', label: 'DeepSeek V4.1 Flash' },
  { id: 'qwen3.8-27b', label: 'Qwen3.8 27B' },
  { id: 'Sage-S2.1-Flash', label: 'Sage-S2.1 Flash' },
  { id: 'glm-5.3', label: 'GLM-5.3' },
  { id: 'kimi-k3.1-pro', label: 'Kimi K3.1 Pro' },
];

function formatPresetTime(value: string): string {
  return (value || '').replace('T', ' ').slice(0, 16);
}

function emptySettings(): AssistantRuntimeSettingsDto {
  return {
    local_base_url: '',
    local_api_key: '',
    local_model: '',
    external_base_url: '',
    external_api_key: '',
    external_model: '',
    llm_usage_policy: 'local_first',
    local_timeout_s: 600,
    external_timeout_s: 120,
    local_max_attempts: 2,
    external_max_attempts: 3,
    local_retry_base_delay_s: 1,
    external_retry_base_delay_s: 1,
    local_retry_max_delay_s: 8,
    external_retry_max_delay_s: 8,
    local_no_reasoning: true,
    external_no_reasoning: true,
    local_prompt_suffix: '',
    external_prompt_suffix: '',
    local_error_hint: '',
    external_error_hint: '',
    local_degraded_notice: '',
    external_degraded_notice: '',
  };
}

/** 把异常拆成「主文案 + request_id」，request_id 只放小字，不占主位。 */
function describeError(err: unknown, fallback: string): { text: string; requestId?: string } {
  if (err instanceof ApiError) return { text: err.message, requestId: err.requestId };
  if (err instanceof Error) return { text: err.message };
  return { text: fallback };
}

function modelListUrl(baseUrl: string) {
  const trimmed = baseUrl.trim().replace(/\/+$/, '');
  if (!trimmed) return '';
  if (trimmed.endsWith('/v1/chat/completions')) return trimmed.replace(/\/chat\/completions$/, '/models');
  if (trimmed.endsWith('/chat/completions')) return trimmed.replace(/\/chat\/completions$/, '/models');
  if (trimmed.endsWith('/v1')) return `${trimmed}/models`;
  return `${trimmed}/v1/models`;
}

/** 后端跑在容器里：localhost 指的是容器自己，写它必然连不上。 */
function localHostWarning(baseUrl: string): string {
  const trimmed = baseUrl.trim();
  if (!trimmed) return '';
  try {
    const host = new URL(trimmed.includes('://') ? trimmed : `http://${trimmed}`).hostname;
    if (host === 'localhost' || host === '127.0.0.1' || host === '0.0.0.0') {
      return '后端在容器里，容器内的 localhost 是容器自己而不是你的电脑。本地模型请改成 host.docker.internal 加端口（例如 http://host.docker.internal:47832/v1）。';
    }
  } catch {
    return '';
  }
  return '';
}

/** localhost / 127.0.0.1 → host.docker.internal，端口和路径原样保留。 */
function toDockerHostUrl(baseUrl: string): string {
  try {
    const withScheme = baseUrl.trim().includes('://') ? baseUrl.trim() : `http://${baseUrl.trim()}`;
    const parsed = new URL(withScheme);
    parsed.hostname = 'host.docker.internal';
    return parsed.toString().replace(/\/$/, '');
  } catch {
    return baseUrl;
  }
}

type Target = 'local' | 'external';

export function AISettings() {
  const systemPrompt = useAIStore((s) => s.systemPrompt);
  const promptTemplates = useAIStore((s) => s.promptTemplates);
  const activeTemplateId = useAIStore((s) => s.activeTemplateId);
  const updateTemplate = useAIStore((s) => s.updateTemplate);
  const addTemplate = useAIStore((s) => s.addTemplate);
  const removeTemplate = useAIStore((s) => s.removeTemplate);
  const setActiveTemplateId = useAIStore((s) => s.setActiveTemplateId);
  const setEndpoint = useAIStore((s) => s.setEndpoint);
  const setModel = useAIStore((s) => s.setModel);
  const setSystemPrompt = useAIStore((s) => s.setSystemPrompt);
  const [form, setForm] = useState<AssistantRuntimeSettingsDto>(emptySettings);
  const [draftSystemPrompt, setDraftSystemPrompt] = useState(systemPrompt);
  const [saved, setSaved] = useState(false);
  const [status, setStatus] = useState('');
  const [statusRequestId, setStatusRequestId] = useState('');
  const [loading, setLoading] = useState(false);
  const [testInput, setTestInput] = useState('你好，简单回复一句，说明你已经连接成功。');
  const [testTarget, setTestTarget] = useState<Target>('local');
  const [testReply, setTestReply] = useState('');
  const [testError, setTestError] = useState('');
  const [testErrorRequestId, setTestErrorRequestId] = useState('');
  const [testing, setTesting] = useState(false);
  const [modelOptions, setModelOptions] = useState<Record<Target, string[]>>({ local: [], external: [] });
  const [modelLoading, setModelLoading] = useState<Target | null>(null);
  const [modelError, setModelError] = useState<Record<Target, string>>({ local: '', external: '' });
  const [modelErrorRequestId, setModelErrorRequestId] = useState<Record<Target, string>>({ local: '', external: '' });
  const [modelHint, setModelHint] = useState<Record<Target, string>>({ local: '', external: '' });
  // 本地服务探测：省掉「哪个端口对外」这种内部知识
  const [probeLoading, setProbeLoading] = useState(false);
  const [probeItems, setProbeItems] = useState<AssistantLocalProbeItem[]>([]);
  // 参数版本：按通道存快照，应用时只覆盖对应通道，避免改本地顺手动到外部
  const [presets, setPresets] = useState<AssistantPresetDto[]>([]);
  const [presetName, setPresetName] = useState('');
  const [presetScope, setPresetScope] = useState<AssistantPresetScope>('local');
  const [presetBusy, setPresetBusy] = useState(false);
  const [presetMessage, setPresetMessage] = useState('');
  // 后端 GET 返回的是掩码占位而不是明文。输入框留空 + placeholder 提示「已保存」，
  // 保存时把占位原样回传表示「不修改」；用户重新输入才覆盖。
  const [storedKeys, setStoredKeys] = useState<Record<Target, boolean>>({ local: false, external: false });
  const [keyTouched, setKeyTouched] = useState<Record<Target, boolean>>({ local: false, external: false });
  const [activeConfig, setActiveConfig] = useState<AssistantLlmHealth | null>(null);
  const [advancedOpen, setAdvancedOpen] = useState<Record<Target, boolean>>({ local: false, external: false });
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState('');
  const [editContent, setEditContent] = useState('');
  const activeTemplate = promptTemplates.find((template) => template.id === activeTemplateId) ?? promptTemplates[0];

  const updateForm = (updates: Partial<AssistantRuntimeSettingsDto>) => {
    setForm((current) => ({ ...current, ...updates }));
    setStatus('有未保存的灵境小助手设置。');
  };

  const refreshActiveConfig = useCallback(async () => {
    try {
      setActiveConfig(await fetchAssistantLlmHealth());
    } catch {
      // 自检失败不影响主流程，页面上少一行信息而已
      setActiveConfig(null);
    }
  }, []);

  const loadSettings = useCallback(async () => {
    setLoading(true);
    setStatus('');
    setStatusRequestId('');
    try {
      const data = await fetchAssistantRuntimeSettings();
      const localKeyStored = Boolean(data.local_api_key);
      const externalKeyStored = Boolean(data.external_api_key);
      setStoredKeys({ local: localKeyStored, external: externalKeyStored });
      setKeyTouched({ local: false, external: false });
      // 掩码占位不进输入框：密码框里显示一串 "__MASKED__" 只会让人以为 key 就是这个
      setForm({
        ...data,
        local_api_key: data.local_api_key === MASKED_SECRET ? '' : data.local_api_key,
        external_api_key: data.external_api_key === MASKED_SECRET ? '' : data.external_api_key,
      });
      setEndpoint(data.local_base_url);
      setModel(data.local_model);
      setModelOptions({ local: [], external: [] });
      setModelError({ local: '', external: '' });
      setModelErrorRequestId({ local: '', external: '' });
      setModelHint({ local: '', external: '' });
      setProbeItems([]);
      // 顺手读一次「实际生效」配置，让用户能确认保存有没有被吃到
      void refreshActiveConfig();
    } catch (err) {
      const info = describeError(err, '读取后端灵境小助手设置失败。');
      setStatus(`读取后端灵境小助手设置失败：${info.text}`);
      setStatusRequestId(info.requestId ?? '');
    } finally {
      setLoading(false);
    }
  }, [setEndpoint, setModel, refreshActiveConfig]);

  useEffect(() => {
    setDraftSystemPrompt(systemPrompt);
  }, [systemPrompt]);

  useEffect(() => {
    void loadSettings();
  }, [loadSettings]);

  const loadPresets = useCallback(async () => {
    try {
      setPresets(await fetchAssistantPresets());
    } catch {
      // 版本列表读失败不影响主表单，页面上少一块而已
    }
  }, []);

  useEffect(() => {
    void loadPresets();
  }, [loadPresets]);

  const handleCreatePreset = async () => {
    const name = presetName.trim();
    if (!name || presetBusy) return;
    setPresetBusy(true);
    setPresetMessage('');
    try {
      const created = await createAssistantPreset({ name, scope: presetScope });
      setPresetName('');
      await loadPresets();
      setPresetMessage(`已保存「${created.name}」。版本记录的是已保存的参数，页面上还没保存的修改不会进这一版。`);
    } catch (err) {
      const info = describeError(err, '保存参数版本失败。');
      setPresetMessage(`保存失败：${info.text}`);
    } finally {
      setPresetBusy(false);
    }
  };

  const handleApplyPreset = async (preset: AssistantPresetDto) => {
    if (presetBusy) return;
    setPresetBusy(true);
    setPresetMessage('');
    try {
      await applyAssistantPreset(preset.id);
      await loadSettings();
      setPresetMessage(
        `已应用「${preset.name}」。${preset.scope === 'local' ? '外部通道地址与密钥没有改动。' : preset.scope === 'external' ? '本地通道没有改动。' : '两条通道都按版本覆盖。'}`,
      );
    } catch (err) {
      const info = describeError(err, '应用参数版本失败。');
      setPresetMessage(`应用失败：${info.text}`);
    } finally {
      setPresetBusy(false);
    }
  };

  const handleDeletePreset = async (preset: AssistantPresetDto) => {
    if (presetBusy) return;
    setPresetBusy(true);
    setPresetMessage('');
    try {
      await deleteAssistantPreset(preset.id);
      await loadPresets();
      setPresetMessage(`已删除「${preset.name}」。`);
    } catch (err) {
      const info = describeError(err, '删除参数版本失败。');
      setPresetMessage(`删除失败：${info.text}`);
    } finally {
      setPresetBusy(false);
    }
  };

  const probeLocal = async () => {
    if (probeLoading) return;
    setProbeLoading(true);
    setProbeItems([]);
    setModelError((current) => ({ ...current, local: '' }));
    setModelErrorRequestId((current) => ({ ...current, local: '' }));
    setModelHint((current) => ({ ...current, local: '' }));
    try {
      const result = await probeAssistantLocalServices(form.local_base_url);
      setProbeItems(result.items);
      if (result.best_base_url) {
        const best = result.items.find((item) => item.base_url === result.best_base_url);
        updateForm({
          local_base_url: result.best_base_url,
          ...(result.best_model ? { local_model: result.best_model } : {}),
        });
        if (best) setModelOptions((current) => ({ ...current, local: best.models }));
        setModelHint((current) => ({
          ...current,
          local: `已填入可用地址 ${result.best_base_url}${result.best_model ? `，模型 ${result.best_model}` : ''}。确认后点保存。`,
        }));
      } else {
        setModelError((current) => ({
          ...current,
          local: '没扫到能用的本地服务。先确认 Strata / LM Studio 已启动并加载模型，再手动填地址。',
        }));
      }
    } catch (err) {
      const info = describeError(err, '自动探测失败。');
      setModelError((current) => ({ ...current, local: info.text }));
      setModelErrorRequestId((current) => ({ ...current, local: info.requestId ?? '' }));
    } finally {
      setProbeLoading(false);
    }
  };

  const scanModels = async (target: Target) => {
    const baseUrl = target === 'local' ? form.local_base_url : form.external_base_url;
    // 掩码占位不发出去：后端会按地址自动用库里存的 key
    const apiKey = (target === 'local' ? form.local_api_key : form.external_api_key) || '';
    if (modelLoading) return;
    if (!baseUrl.trim()) {
      setModelError((current) => ({ ...current, [target]: '请先填写接口地址，再扫描模型。' }));
      setModelErrorRequestId((current) => ({ ...current, [target]: '' }));
      return;
    }

    setModelLoading(target);
    setModelError((current) => ({ ...current, [target]: '' }));
    setModelErrorRequestId((current) => ({ ...current, [target]: '' }));
    setModelHint((current) => ({ ...current, [target]: '' }));
    const url = modelListUrl(baseUrl);
    try {
      const unique = await fetchAssistantModels(baseUrl, apiKey);
      setModelOptions((current) => ({ ...current, [target]: unique }));
      if (unique.length === 0) {
        setModelError((current) => ({ ...current, [target]: `${url} 能打开，但里面没有模型。本地服务通常是模型还没加载完。` }));
      } else {
        setModelHint((current) => ({ ...current, [target]: `从 ${url} 扫到 ${unique.length} 个模型。` }));
        if (!(target === 'local' ? form.local_model : form.external_model)) {
          updateForm(target === 'local' ? { local_model: unique[0] } : { external_model: unique[0] });
        }
      }
    } catch (err) {
      const info = describeError(err, '扫描模型失败。');
      setModelOptions((current) => ({ ...current, [target]: [] }));
      setModelError((current) => ({ ...current, [target]: info.text }));
      setModelErrorRequestId((current) => ({ ...current, [target]: info.requestId ?? '' }));
    } finally {
      setModelLoading(null);
    }
  };

  const handleSave = async () => {
    setLoading(true);
    setStatusRequestId('');
    // 没动过的 key 回传掩码占位，让后端保留库里那份真值；
    // 只有用户真的编辑过才覆盖（清空也代表清空，是有意的）
    const payload: AssistantRuntimeSettingsDto = {
      ...form,
      local_api_key: keyTouched.local ? form.local_api_key : storedKeys.local ? MASKED_SECRET : form.local_api_key,
      external_api_key: keyTouched.external ? form.external_api_key : storedKeys.external ? MASKED_SECRET : form.external_api_key,
    };
    try {
      const savedSettings = await saveAssistantRuntimeSettings(payload);
      setStoredKeys({
        local: Boolean(savedSettings.local_api_key),
        external: Boolean(savedSettings.external_api_key),
      });
      setKeyTouched({ local: false, external: false });
      setForm({
        ...savedSettings,
        local_api_key: savedSettings.local_api_key === MASKED_SECRET ? '' : savedSettings.local_api_key,
        external_api_key: savedSettings.external_api_key === MASKED_SECRET ? '' : savedSettings.external_api_key,
      });
      setEndpoint(savedSettings.local_base_url);
      setModel(savedSettings.local_model);
      setSystemPrompt(draftSystemPrompt);
      window.dispatchEvent(new Event('p2m:assistant-settings-changed'));
      // 读回「实际生效」的配置：保存成功不等于生效，这里能当场看见
      await refreshActiveConfig();
      playInteractionSound('save');
      setSaved(true);
      setStatus('灵境小助手设置已保存。');
      setTimeout(() => setSaved(false), 1600);
    } catch (err) {
      playInteractionSound('error');
      const info = describeError(err, '保存失败。');
      setStatus(`保存失败：${info.text}`);
      setStatusRequestId(info.requestId ?? '');
    } finally {
      setLoading(false);
    }
  };

  const clearExternal = () => {
    updateForm({ external_base_url: '', external_api_key: '', external_model: '' });
    setKeyTouched((current) => ({ ...current, external: true }));
    setModelOptions((current) => ({ ...current, external: [] }));
    setModelError((current) => ({ ...current, external: '' }));
    setModelErrorRequestId((current) => ({ ...current, external: '' }));
    setModelHint((current) => ({ ...current, external: '' }));
  };

  const handleTestAI = async () => {
    const text = testInput.trim();
    if (!text || testing) return;
    const isExternal = testTarget === 'external';
    const baseUrl = isExternal ? form.external_base_url : form.local_base_url;
    const apiKey = (isExternal ? form.external_api_key : form.local_api_key) || '';
    const model = isExternal ? form.external_model : form.local_model;
    setTesting(true);
    setTestReply('');
    setTestError('');
    setTestErrorRequestId('');
    try {
      const data = await testAssistantConnection({
        baseUrl,
        apiKey,
        model,
        message: text,
        systemPrompt: buildAIRequestSystemPrompt(draftSystemPrompt, activeTemplate?.content ?? ''),
      });
      playInteractionSound('success');
      setTestReply(data.answer?.trim() || '灵境小助手已返回，但没有可显示的文本。');
    } catch (err) {
      playInteractionSound('error');
      const info = describeError(err, '测试请求失败。');
      setTestError(info.text);
      setTestErrorRequestId(info.requestId ?? '');
    } finally {
      setTesting(false);
    }
  };

  const renderEndpointGroup = (target: Target) => {
    const isLocal = target === 'local';
    const prefix = isLocal ? 'local' : 'external';
    const title = isLocal ? '本地 LLM' : '外部 LLM';
    const baseKey = isLocal ? 'local_base_url' : 'external_base_url';
    const apiKey = isLocal ? 'local_api_key' : 'external_api_key';
    const modelKey = isLocal ? 'local_model' : 'external_model';
    const options = modelOptions[target];
    const hostWarning = localHostWarning(form[baseKey]);
    // 探测结果只铺能用的地址；失败的端口收成一行，避免整屏红叉
    const probeOk = probeItems.filter((item) => item.ok);
    const probeFailed = probeItems.length - probeOk.length;

    return (
      <div className="rounded-xl border border-[var(--border-light)] bg-[var(--bg-elevated)] p-3">
        <div className="mb-3 flex items-center justify-between gap-2">
          <div>
            <p className="text-sm font-semibold text-[var(--text-primary)]">{title}</p>
            <p className="mt-0.5 text-xs text-[var(--text-secondary)]">{isLocal ? '本地 OpenAI 兼容服务（Strata / LM Studio / Ollama）。' : '网络 OpenAI 兼容服务，用于兜底或优先处理。'}</p>
          </div>
          {!isLocal && (
            <button type="button" onClick={clearExternal} aria-label="清空外部 LLM 设置" className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-[var(--danger)] hover:bg-[var(--danger-bg)]" title="清空外部 LLM 设置">
              <Trash2 size={14} />
            </button>
          )}
        </div>
        <div className="grid gap-3">
          <div>
            <label htmlFor={`ai-${target}-base`} className="mb-1.5 block text-xs font-medium text-[var(--text-secondary)]">接口地址</label>
            <input id={`ai-${target}-base`}
              value={form[baseKey]}
              onChange={(e) => updateForm({ [baseKey]: e.target.value } as Partial<AssistantRuntimeSettingsDto>)}
              className="w-full rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-3 py-2 text-sm"
              placeholder={isLocal ? 'http://host.docker.internal:47832/v1' : 'https://example.com/v1'}
            />
            {hostWarning && (
              <div className="mt-1 space-y-1">
                <p className="text-xs text-[var(--warn)]">{hostWarning}</p>
                <button
                  type="button"
                  onClick={() => updateForm({ [baseKey]: toDockerHostUrl(form[baseKey]) } as Partial<AssistantRuntimeSettingsDto>)}
                  className="text-xs text-[var(--accent)] hover:underline"
                >
                  一键改成 {toDockerHostUrl(form[baseKey])}
                </button>
              </div>
            )}
          </div>
          <div>
            <label htmlFor={`ai-${target}-key`} className="mb-1.5 block text-xs font-medium text-[var(--text-secondary)]">API Key</label>
            <input id={`ai-${target}-key`}
              type="password"
              value={form[apiKey]}
              onChange={(e) => {
                setKeyTouched((current) => ({ ...current, [target]: true }));
                updateForm({ [apiKey]: e.target.value } as Partial<AssistantRuntimeSettingsDto>);
              }}
              className="w-full rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-3 py-2 text-sm"
              placeholder={storedKeys[target] ? '已保存，留空表示不修改' : isLocal ? '本地服务通常不校验，可留空' : '外部服务 API Key'}
            />
            {storedKeys[target] && !keyTouched[target] && (
              <p className="mt-1 text-xs text-[var(--text-muted)]">已保存密钥（出于安全不回显），要替换请直接输入新的。</p>
            )}
          </div>
          <div>
            <div className="mb-1.5 flex items-center justify-between gap-2">
              <label className="block text-xs font-medium text-[var(--text-secondary)]">模型名</label>
              <div className="flex items-center gap-3">
                {isLocal && (
                  <button
                    type="button"
                    onClick={() => void probeLocal()}
                    disabled={probeLoading || modelLoading !== null}
                    className="inline-flex items-center gap-1 text-xs text-[var(--text-secondary)] hover:text-[var(--accent)] disabled:opacity-50"
                    title="扫一遍本机常见端口，自动填入容器能连上的地址和已加载模型"
                  >
                    <Radar size={12} className={probeLoading ? 'animate-pulse' : ''} />
                    {probeLoading ? '探测中…' : '自动探测'}
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => void scanModels(target)}
                  disabled={modelLoading !== null || !form[baseKey].trim()}
                  className="inline-flex items-center gap-1 text-xs text-[var(--text-secondary)] hover:text-[var(--accent)] disabled:opacity-50"
                  title={modelListUrl(form[baseKey]) || '先填接口地址'}
                >
                  <RefreshCw size={12} className={modelLoading === target ? 'animate-spin' : ''} />
                  {modelLoading === target ? '扫描中…' : '扫描模型'}
                </button>
              </div>
            </div>
            <select
              value={form[modelKey]}
              onChange={(e) => updateForm({ [modelKey]: e.target.value } as Partial<AssistantRuntimeSettingsDto>)}
              className="w-full rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-3 py-2 text-sm"
            >
              {form[modelKey] && !options.includes(form[modelKey]) && <option value={form[modelKey]}>{form[modelKey]}</option>}
              {!form[modelKey] && <option value="">请选择模型</option>}
              {options.map((name) => <option key={name} value={name}>{name}</option>)}
            </select>
            {!isLocal && (
              <div className="mt-2 flex flex-wrap gap-1.5" aria-label="常用外部模型快捷选择">
                {EXTERNAL_QUICK_MODELS.map((item) => {
                  const active = form.external_model === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => updateForm({ external_model: item.id })}
                      aria-pressed={active}
                      className={`rounded-full border px-2.5 py-1 text-[11px] transition-colors ${
                        active
                          ? 'border-[var(--accent)] bg-[var(--accent-bg)] text-[var(--accent)]'
                          : 'border-[var(--border-light)] text-[var(--text-secondary)] hover:border-[var(--accent)] hover:text-[var(--text-primary)]'
                      }`}
                    >
                      {item.label}
                    </button>
                  );
                })}
              </div>
            )}
            {modelListUrl(form[baseKey]) && <p className="mt-1 text-xs text-[var(--text-muted)]">模型列表：<code>{modelListUrl(form[baseKey])}</code></p>}
            {options.length > 0 && form[modelKey] && !options.includes(form[modelKey]) && (
              <p className="mt-1 text-xs leading-5 text-[var(--warn)]">
                现在填的模型不在列表里，服务加载的是 {options[0]}。
                <button
                  type="button"
                  onClick={() => updateForm({ [modelKey]: options[0] } as Partial<AssistantRuntimeSettingsDto>)}
                  className="ml-1 text-[var(--accent)] hover:underline"
                >
                  改用 {options[0]}
                </button>
              </p>
            )}
            {modelHint[target] && <p className="mt-1 text-xs text-[var(--success)]">{modelHint[target]}</p>}
            {modelError[target] && <p className="mt-1 text-xs leading-5 text-[var(--danger)]">{modelError[target]}</p>}
            {isLocal && probeItems.length > 0 && (
              <div className="mt-2 space-y-1 rounded-lg border border-[var(--border-light)] bg-[var(--bg-base)] p-2">
                <p className="text-[10px] font-medium uppercase tracking-wide text-[var(--text-muted)]">探测结果</p>
                {probeOk.length === 0 && (
                  <p className="text-xs text-[var(--text-muted)]">这轮没扫到可用地址。</p>
                )}
                {probeOk.map((item) => (
                  <div key={item.base_url} className="flex items-start gap-2 text-xs leading-5">
                    <Check size={12} className="mt-1 shrink-0 text-[var(--success)]" />
                    <span className="min-w-0 flex-1">
                      <span className="text-[var(--text-primary)]">{item.base_url}</span>
                      <span className="text-[var(--text-secondary)]"> · {item.models.join('、')}</span>
                    </span>
                    {item.base_url !== form[baseKey] && (
                      <button
                        type="button"
                        onClick={() => updateForm({
                          [baseKey]: item.base_url,
                          ...(item.models[0] ? { [modelKey]: item.models[0] } : {}),
                        } as Partial<AssistantRuntimeSettingsDto>)}
                        className="shrink-0 text-[var(--accent)] hover:underline"
                      >
                        用这个
                      </button>
                    )}
                  </div>
                ))}
                {probeFailed > 0 && (
                  <p className="text-[11px] leading-4 text-[var(--text-muted)]">
                    其余 {probeFailed} 个端口不可用（只监听本机或没开）。
                  </p>
                )}
              </div>
            )}
            {modelErrorRequestId[target] && (
              <p className="mt-0.5 text-[10px] text-[var(--text-muted)]" title="反馈问题时附上这个 ID，可在后端日志里查到完整堆栈">
                请求 ID：{modelErrorRequestId[target]}
              </p>
            )}
          </div>
        </div>
        <div className="mt-3 border-t border-[var(--border-light)] pt-2">
          <button
            type="button"
            onClick={() => setAdvancedOpen((current) => ({ ...current, [target]: !current[target] }))}
            className="flex w-full items-center justify-between text-left text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--accent)]"
          >
            <span>高级运行参数（{isLocal ? '本地' : '外部'}独立）</span>
            <span>{advancedOpen[target] ? '收起' : '展开'}</span>
          </button>
          {advancedOpen[target] && (
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              <label className="text-xs text-[var(--text-secondary)]">
                超时（秒）
                <input
                  type="number"
                  min={isLocal ? 30 : 10}
                  max={isLocal ? 1800 : 900}
                  value={form[`${prefix}_timeout_s` as keyof AssistantRuntimeSettingsDto] as number}
                  onChange={(e) => updateForm({ [`${prefix}_timeout_s`]: Number(e.target.value) } as Partial<AssistantRuntimeSettingsDto>)}
                  className="mt-1 w-full rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-2 py-1.5 text-sm"
                />
              </label>
              <label className="text-xs text-[var(--text-secondary)]">
                最大尝试次数
                <input
                  type="number"
                  min={1}
                  max={5}
                  value={form[`${prefix}_max_attempts` as keyof AssistantRuntimeSettingsDto] as number}
                  onChange={(e) => updateForm({ [`${prefix}_max_attempts`]: Number(e.target.value) } as Partial<AssistantRuntimeSettingsDto>)}
                  className="mt-1 w-full rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-2 py-1.5 text-sm"
                />
              </label>
              <label className="text-xs text-[var(--text-secondary)]">
                首次退避（秒）
                <input
                  type="number"
                  min={0.2}
                  max={30}
                  step={0.1}
                  value={form[`${prefix}_retry_base_delay_s` as keyof AssistantRuntimeSettingsDto] as number}
                  onChange={(e) => updateForm({ [`${prefix}_retry_base_delay_s`]: Number(e.target.value) } as Partial<AssistantRuntimeSettingsDto>)}
                  className="mt-1 w-full rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-2 py-1.5 text-sm"
                />
              </label>
              <label className="text-xs text-[var(--text-secondary)]">
                退避上限（秒）
                <input
                  type="number"
                  min={1}
                  max={120}
                  step={0.5}
                  value={form[`${prefix}_retry_max_delay_s` as keyof AssistantRuntimeSettingsDto] as number}
                  onChange={(e) => updateForm({ [`${prefix}_retry_max_delay_s`]: Number(e.target.value) } as Partial<AssistantRuntimeSettingsDto>)}
                  className="mt-1 w-full rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-2 py-1.5 text-sm"
                />
              </label>
              <label className="flex items-center gap-2 text-xs text-[var(--text-secondary)] sm:col-span-2">
                <input
                  type="checkbox"
                  checked={Boolean(form[`${prefix}_no_reasoning` as keyof AssistantRuntimeSettingsDto])}
                  onChange={(e) => updateForm({ [`${prefix}_no_reasoning`]: e.target.checked } as Partial<AssistantRuntimeSettingsDto>)}
                />
                默认关闭思考链（no reasoning；本地/外部独立）
              </label>
              <label className="text-xs text-[var(--text-secondary)] sm:col-span-2">
                系统提示追加（只对这条通道生效）
                <textarea
                  value={form[`${prefix}_prompt_suffix` as keyof AssistantRuntimeSettingsDto] as string}
                  onChange={(e) => updateForm({ [`${prefix}_prompt_suffix`]: e.target.value } as Partial<AssistantRuntimeSettingsDto>)}
                  className="mt-1 min-h-16 w-full resize-y rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-2 py-1.5 text-sm"
                  placeholder={isLocal ? '例如：回答控制在 200 字内，先给结论。' : '例如：引用要完整，允许展开长答案。'}
                />
              </label>
              <label className="text-xs text-[var(--text-secondary)] sm:col-span-2">
                报错追加提示
                <input
                  value={form[`${prefix}_error_hint` as keyof AssistantRuntimeSettingsDto] as string}
                  onChange={(e) => updateForm({ [`${prefix}_error_hint`]: e.target.value } as Partial<AssistantRuntimeSettingsDto>)}
                  className="mt-1 w-full rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-2 py-1.5 text-sm"
                  placeholder={isLocal ? '例如：先确认本地推理服务已加载模型。' : '例如：检查 DeepSeek 余额与 API Key。'}
                />
              </label>
              <label className="text-xs text-[var(--text-secondary)] sm:col-span-2">
                降级提示（支持 {'{from}'} / {'{to}'}）
                <input
                  value={form[`${prefix}_degraded_notice` as keyof AssistantRuntimeSettingsDto] as string}
                  onChange={(e) => updateForm({ [`${prefix}_degraded_notice`]: e.target.value } as Partial<AssistantRuntimeSettingsDto>)}
                  className="mt-1 w-full rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-2 py-1.5 text-sm"
                  placeholder={isLocal ? '例如：已切到本机 Qwen4，回答会慢一些。' : '例如：外部通道不可用，已切到备用模型。'}
                />
              </label>
            </div>
          )}
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-[var(--border-light)] bg-[var(--bg-base)] p-3 text-xs leading-5 text-[var(--text-secondary)]">
        <p className="font-medium text-[var(--text-primary)]">双 LLM 网络</p>
        <p className="mt-1">
          当前生效：<strong>{POLICY_OPTIONS.find((item) => item.value === (activeConfig?.policy ?? form.llm_usage_policy))?.label ?? '读取中'}</strong>
          {' '}。本地和外部各自保存地址、Key、模型、超时、重试与提示；切换方案不会覆盖另一条通道的配置。
        </p>
      </div>
      <div className="auto-grid-wide">
        {renderEndpointGroup('local')}
        {renderEndpointGroup('external')}
      </div>

      <div className="rounded-xl border border-[var(--border-light)] bg-[var(--bg-elevated)] p-3">
        <label htmlFor="f-76ae17" className="mb-1.5 block text-xs font-medium text-[var(--text-secondary)]">运行模式 / 兜底方案</label>
        <select id="f-76ae17"
          value={form.llm_usage_policy}
          onChange={(e) => updateForm({ llm_usage_policy: e.target.value as LlmUsagePolicy })}
          className="w-full rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-3 py-2 text-sm"
        >
          {POLICY_OPTIONS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
        </select>
        <p className="mt-1 text-xs text-[var(--text-muted)]">
          {POLICY_HINTS[form.llm_usage_policy]}
          {IS_LITE ? ' 影响灵境小助手对话与面试题讲解。' : ' 影响灵境小助手对话、视频总结和字幕校对。'}
          保存后新请求生效。
        </p>
      </div>

      <div className="rounded-xl border border-[var(--border-light)] bg-[var(--bg-elevated)] p-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <p className="text-sm font-medium text-[var(--text-primary)]">参数版本</p>
          <p className="text-[11px] text-[var(--text-muted)]">存的是已保存的参数，页面未保存的修改不会进版本</p>
        </div>
        <p className="mt-1 text-xs leading-5 text-[var(--text-muted)]">
          本地版本只记录本地通道和运行模式，应用时不会覆盖外部通道的地址、模型和密钥；外部版本同理。密钥不进版本。
        </p>
        <div className="mt-2.5 flex flex-wrap items-center gap-2">
          <input
            value={presetName}
            onChange={(e) => setPresetName(e.target.value)}
            placeholder="版本名，例如 本地 Strata 全量测试"
            maxLength={40}
            className="min-w-[200px] flex-1 rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-3 py-2 text-sm"
          />
          <select
            value={presetScope}
            onChange={(e) => setPresetScope(e.target.value as AssistantPresetScope)}
            className="rounded-lg border border-[var(--border-light)] bg-[var(--bg-card)] px-3 py-2 text-sm"
          >
            <option value="local">只存本地通道</option>
            <option value="external">只存外部通道</option>
            <option value="all">两条通道都存</option>
          </select>
          <button
            type="button"
            onClick={() => void handleCreatePreset()}
            disabled={presetBusy || !presetName.trim()}
            className="rounded-lg border border-[var(--border-light)] px-3 py-2 text-sm font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--accent)] hover:text-[var(--accent)] disabled:opacity-50"
          >
            存为版本
          </button>
        </div>
        {presetMessage && <p className="mt-2 text-xs text-[var(--accent)]">{presetMessage}</p>}
        {presets.length > 0 && (
          <ul className="mt-2 divide-y divide-[var(--border-light)]">
            {presets.map((preset) => (
              <li key={preset.id} className="flex flex-wrap items-center justify-between gap-2 py-2 pr-12">
                <div className="min-w-0">
                  <p className="flex flex-wrap items-center gap-1.5 text-sm text-[var(--text-primary)]">
                    <span className="font-medium">{preset.name}</span>
                    <span className="rounded bg-[var(--bg-base)] px-1.5 py-0.5 text-[10px] text-[var(--text-secondary)]">
                      {PRESET_SCOPE_LABELS[preset.scope]}
                    </span>
                  </p>
                  <p className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                    {formatPresetTime(preset.created_at)} · {presetSummary(preset)}
                  </p>
                </div>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => void handleApplyPreset(preset)}
                    disabled={presetBusy}
                    className="rounded-lg border border-[var(--border-light)] px-2.5 py-1 text-xs font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--accent)] hover:text-[var(--accent)] disabled:opacity-50"
                  >
                    应用
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDeletePreset(preset)}
                    disabled={presetBusy}
                    className="rounded-lg px-2 py-1 text-xs text-[var(--danger)] transition-colors hover:bg-[var(--danger-bg)] disabled:opacity-50"
                  >
                    删除
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <label htmlFor="f-cbdb6b" className="mb-1.5 block text-xs font-medium text-[var(--text-secondary)]">系统提示词</label>
        <textarea id="f-cbdb6b" value={draftSystemPrompt} onChange={(e) => setDraftSystemPrompt(e.target.value)} className="min-h-24 w-full resize-y rounded-lg border border-[var(--border-light)] bg-[var(--bg-elevated)] px-3 py-2 text-sm" />
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <button onClick={() => void handleSave()} disabled={loading} className="flex items-center gap-1.5 rounded-lg bg-[var(--accent)] px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-[#b06d24] disabled:opacity-50">
          <Save size={14} /> 保存小助手设置
        </button>
        <button onClick={() => void loadSettings()} disabled={loading} className="flex items-center gap-1.5 rounded-lg border border-[var(--border-light)] px-4 py-2 text-sm font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--accent)] hover:text-[var(--accent)] disabled:opacity-50">
          <RefreshCw size={14} className={loading ? 'animate-spin' : ''} /> 重新读取
        </button>
        {saved && <span className="text-xs text-[var(--success)]">已保存</span>}
        {status && <span className="text-xs text-[var(--accent)]">{status}</span>}
        {statusRequestId && (
          <span className="text-[10px] text-[var(--text-muted)]" title="反馈问题时附上这个 ID">请求 ID：{statusRequestId}</span>
        )}
      </div>

      {activeConfig && (
        <div className="rounded-xl border border-[var(--border-light)] bg-[var(--bg-base)] p-3 text-xs leading-5 text-[var(--text-secondary)]">
          <p className="mb-1 font-medium text-[var(--text-primary)]">当前实际生效（保存后以此为准）</p>
          <p>
            兜底方案：
            {POLICY_OPTIONS.find((item) => item.value === activeConfig.policy)?.label ?? activeConfig.policy}
          </p>
          <p>
            外部：{activeConfig.external.base_url || '未填写'} / {activeConfig.external.model || '未选模型'}
            {activeConfig.external.configured ? '' : '（配置不完整）'}
          </p>
          <p>
            本地：{activeConfig.local.base_url || '未填写'} / {activeConfig.local.model || '未选模型'}
            {activeConfig.local.configured ? '' : '（配置不完整）'}
          </p>
          <p className="mt-1 text-[var(--text-muted)]">
            本地：超时 {activeConfig.local.timeout_s ?? '-'}s / 最多 {activeConfig.local.max_attempts ?? '-'} 次 / 退避 {activeConfig.local.retry_base_delay_s ?? '-'}–{activeConfig.local.retry_max_delay_s ?? '-'}s
            {' · '}
            外部：超时 {activeConfig.external.timeout_s ?? '-'}s / 最多 {activeConfig.external.max_attempts ?? '-'} 次 / 退避 {activeConfig.external.retry_base_delay_s ?? '-'}–{activeConfig.external.retry_max_delay_s ?? '-'}s
          </p>
          <button
            type="button"
            onClick={() => void refreshActiveConfig()}
            className="mt-1 text-[var(--accent)] hover:underline"
          >
            刷新
          </button>
        </div>
      )}

      <div className="border-t border-[var(--border-light)] pt-4">
        <div className="mb-3 flex items-center justify-between">
          <h4 className="text-sm font-medium text-[var(--text-primary)]">提示词模板</h4>
          <button
            type="button"
            onClick={addTemplate}
            className="inline-flex items-center gap-1 rounded-lg bg-[var(--success)] px-2.5 py-1 text-xs font-medium text-white shadow-sm transition-colors hover:bg-[#15803d]"
          >
            <Plus className="h-3.5 w-3.5" />
            新建模板
          </button>
        </div>

        <div className="space-y-2">
          {promptTemplates.map((template) => {
            const isActive = activeTemplateId === template.id;
            const isEditing = editingId === template.id;
            return (
              <div
                key={template.id}
                className={`rounded-lg border p-3 transition-colors ${
                  isActive
                    ? 'border-[#16a34a] bg-[var(--success-bg)]'
                    : 'border-[var(--border-medium)] bg-[var(--bg-card)]'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  {isEditing ? (
                    <input
                      type="text"
                      value={editName}
                      onChange={(e) => setEditName(e.target.value)}
                      className="flex-1 rounded-lg border border-[var(--border-medium)] px-2 py-1 text-sm outline-none focus:border-[#16a34a]"
                    />
                  ) : (
                    <button
                      type="button"
                      onClick={() => setActiveTemplateId(template.id)}
                      className="flex-1 text-left text-sm font-medium text-[#292524] hover:text-[var(--success)]"
                    >
                      {template.name}
                      {isActive && (
                        <span className="ml-2 text-xs text-[var(--success)]">(当前)</span>
                      )}
                    </button>
                  )}

                  <div className="flex items-center gap-1">
                    {isEditing ? (
                      <>
                        <button
                          type="button"
                          onClick={() => {
                            updateTemplate(template.id, { name: editName, content: editContent });
                            setEditingId(null);
                          }}
                          className="rounded-lg p-1 text-[var(--success)] hover:bg-[#dcfce7]"
                          title="保存"
                        >
                          <Save className="h-4 w-4" />
                        </button>
                        <button
                          type="button"
                          onClick={() => setEditingId(null)}
                          className="rounded-lg p-1 text-[var(--text-secondary)] hover:bg-[var(--bg-base)]"
                          title="取消"
                        >
                          <X className="h-4 w-4" />
                        </button>
                      </>
                    ) : (
                      <>
                        <button
                          type="button"
                          onClick={() => {
                            setEditingId(template.id);
                            setEditName(template.name);
                            setEditContent(template.content);
                          }}
                          className="rounded-lg p-1 text-[var(--text-secondary)] hover:bg-[var(--bg-base)]"
                          title="编辑"
                        >
                          <Pencil className="h-4 w-4" />
                        </button>
                        {promptTemplates.length > 1 && (
                          <button
                            type="button"
                            onClick={() => removeTemplate(template.id)}
                            className="rounded-lg p-1 text-[#dc2626] hover:bg-red-50"
                            title="删除"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        )}
                      </>
                    )}
                  </div>
                </div>

                {isEditing && (
                  <textarea
                    value={editContent}
                    onChange={(e) => setEditContent(e.target.value)}
                    rows={6}
                    className="mt-2 w-full rounded-lg border border-[var(--border-medium)] bg-[var(--bg-card)] px-2.5 py-2 text-xs leading-relaxed outline-none focus:border-[#16a34a]"
                    placeholder="在这里写提示词模板内容..."
                  />
                )}

                {!isEditing && (
                  <div className="mt-1 text-xs text-[var(--text-secondary)] line-clamp-2">
                    {template.content}
                  </div>
                )}
              </div>
            );
          })}
        </div>

        <button
          type="button"
          onClick={() => {
            const confirmed = window.confirm('确定重置为默认提示词模板吗？所有自定义模板将被清除。');
            if (!confirmed) return;
            const defaultIds = new Set(ACTIVE_PROMPT_TEMPLATES.map((t) => t.id));
            promptTemplates.forEach((t) => {
              if (!defaultIds.has(t.id)) removeTemplate(t.id);
            });
            ACTIVE_PROMPT_TEMPLATES.forEach((t) => {
              updateTemplate(t.id, { name: t.name, content: t.content });
            });
            if (!defaultIds.has(activeTemplateId) && ACTIVE_PROMPT_TEMPLATES.length > 0) {
              setActiveTemplateId(ACTIVE_PROMPT_TEMPLATES[0].id);
            }
          }}
          className="mt-3 flex items-center gap-1.5 rounded-lg bg-[var(--bg-base)] px-3 py-2 text-sm text-[var(--text-secondary)] transition-colors hover:bg-[#e7e5e4]"
        >
          <RotateCcw className="h-4 w-4" />
          重置为默认模板
        </button>
      </div>

      <div className="space-y-3 border-t border-[var(--border-light)] pt-4">
        <div>
          <h4 className="mb-1 text-sm font-medium text-[var(--text-primary)]">连接测试</h4>
          <p className="text-xs text-[var(--text-muted)]">这里不会保存对话，只用来确认所选接口是否能正常回复。</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select value={testTarget} onChange={(e) => setTestTarget(e.target.value as Target)} className="rounded-lg border border-[var(--border-light)] bg-[var(--bg-elevated)] px-3 py-2 text-sm">
            <option value="local">测试本地 LLM</option>
            <option value="external">测试外部 LLM</option>
          </select>
        </div>
        <textarea
          value={testInput}
          onChange={(e) => setTestInput(e.target.value)}
          className="min-h-20 w-full resize-y rounded-lg border border-[var(--border-light)] bg-[var(--bg-elevated)] px-3 py-2 text-sm"
          placeholder="输入一句测试消息"
        />
        <div className="flex items-center gap-3">
          <button
            onClick={() => void handleTestAI()}
            disabled={testing || !testInput.trim()}
            className="rounded-lg bg-[var(--accent)] px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-[#b06d24] disabled:opacity-50"
          >
            {testing ? '测试中...' : '发送测试'}
          </button>
          {testError && <span className="text-xs text-[var(--danger)]">{testError}</span>}
        </div>
        {testErrorRequestId && (
          <p className="text-[10px] text-[var(--text-muted)]" title="反馈问题时附上这个 ID">请求 ID：{testErrorRequestId}</p>
        )}
        {testReply && (
          <div className="whitespace-pre-wrap rounded-lg border border-[var(--border-light)] bg-[var(--bg-elevated)] p-3 text-sm leading-6 text-[var(--text-primary)]">
            {testReply}
          </div>
        )}
      </div>
    </div>
  );
}
