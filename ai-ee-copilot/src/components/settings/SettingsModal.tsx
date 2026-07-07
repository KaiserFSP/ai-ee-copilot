import { useState } from 'react'
import { useSettingsStore } from '@/stores/settingsStore'
import { X, Key, Globe, Palette, Cpu, Save, RotateCcw, Eye, EyeOff, Database, Server, Wifi } from 'lucide-react'
import type { LLMSettings, EmbeddingSettings, AppearanceSettings } from '@/types'
import { KnowledgeManager } from './KnowledgeManager'

interface SettingsModalProps {
  open: boolean
  onClose: () => void
}

type SettingsTab = 'llm' | 'embedding' | 'appearance' | 'knowledge' | 'advanced'

export function SettingsModal({ open, onClose }: SettingsModalProps) {
  const [activeTab, setActiveTab] = useState<SettingsTab>('llm')
  const settings = useSettingsStore((s) => s.settings)
  const updateLLMSettings = useSettingsStore((s) => s.updateLLMSettings)
  const updateEmbeddingSettings = useSettingsStore((s) => s.updateEmbeddingSettings)
  const updateAppearanceSettings = useSettingsStore((s) => s.updateAppearanceSettings)
  const resetToDefaults = useSettingsStore((s) => s.resetToDefaults)

  if (!open) return null

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      {/* Backdrop */}
      <div
        className="absolute inset-0 bg-black/50 backdrop-blur-sm"
        onClick={onClose}
      />

      {/* Modal */}
      <div className="relative w-[780px] max-h-[85vh] bg-card border border-border rounded-2xl shadow-2xl flex flex-col overflow-hidden animate-fade-in">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-border">
          <h2 className="text-lg font-semibold flex items-center gap-2">
            <Cpu className="w-5 h-5 text-primary" />
            设置
          </h2>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-muted transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Tabs */}
        <div className="flex border-b border-border px-6">
          {TABS.map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`px-4 py-2.5 text-sm font-medium border-b-2 transition-colors ${
                activeTab === tab.id
                  ? 'border-primary text-primary'
                  : 'border-transparent text-muted-foreground hover:text-foreground'
              }`}
            >
              <span className="flex items-center gap-1.5">
                {tab.icon}
                {tab.label}
              </span>
            </button>
          ))}
        </div>

        {/* Content */}
        <div className="flex-1 overflow-y-auto p-6">
          {activeTab === 'llm' && (
            <LLMSettingsTab
              settings={settings.llm}
              onChange={updateLLMSettings}
            />
          )}
          {activeTab === 'embedding' && (
            <EmbeddingSettingsTab
              settings={settings.embedding}
              onChange={updateEmbeddingSettings}
            />
          )}
          {activeTab === 'appearance' && (
            <AppearanceSettingsTab
              settings={settings.appearance}
              onChange={updateAppearanceSettings}
            />
          )}
          {activeTab === 'knowledge' && (
            <KnowledgeManager />
          )}
          {activeTab === 'advanced' && (
            <AdvancedSettingsTab settings={settings.advanced} />
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between px-6 py-4 border-t border-border bg-muted/30">
          <button
            onClick={resetToDefaults}
            className="flex items-center gap-1.5 px-3 py-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            恢复默认
          </button>
          <button
            onClick={onClose}
            className="flex items-center gap-1.5 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:bg-primary/90 transition-colors"
          >
            <Save className="w-3.5 h-3.5" />
            保存设置
          </button>
        </div>
      </div>
    </div>
  )
}

// ---- Tab definitions ----
const TABS: { id: SettingsTab; label: string; icon: JSX.Element }[] = [
  { id: 'llm', label: '大模型', icon: <Cpu className="w-4 h-4" /> },
  { id: 'embedding', label: '嵌入模型', icon: <Key className="w-4 h-4" /> },
  { id: 'knowledge', label: '知识库', icon: <Database className="w-4 h-4" /> },
  { id: 'appearance', label: '外观', icon: <Palette className="w-4 h-4" /> },
  { id: 'advanced', label: '高级', icon: <Globe className="w-4 h-4" /> },
]

// ---- LLM Settings Tab ----
function LLMSettingsTab({
  settings,
  onChange,
}: {
  settings: LLMSettings
  onChange: (s: Partial<LLMSettings>) => void
}) {
  const [showKey, setShowKey] = useState(false)
  const isProxy = settings.mode === 'cc-switch'

  return (
    <div className="space-y-5">
      {/* ================================================ */}
      {/* MODE TOGGLE — 泾渭分明的两种模式                  */}
      {/* ================================================ */}
      <div>
        <label className="block text-sm font-medium mb-3">运行模式</label>
        <div className="grid grid-cols-2 gap-3">
          {/* Normal mode card */}
          <button
            onClick={() => onChange({ mode: 'normal' })}
            className={`p-4 rounded-xl border-2 text-left transition-all ${
              !isProxy
                ? 'border-primary bg-primary/5 shadow-sm'
                : 'border-border hover:border-primary/30 bg-card'
            }`}
          >
            <div className="flex items-center gap-2 mb-1">
              <Globe className={`w-4 h-4 ${!isProxy ? 'text-primary' : 'text-muted-foreground'}`} />
              <span className={`text-sm font-semibold ${!isProxy ? 'text-primary' : ''}`}>
                标准模式
              </span>
            </div>
            <p className="text-xs text-muted-foreground">
              请求发往所选 Provider 的 API 端点
            </p>
          </button>

          {/* cc-switch proxy mode card */}
          <button
            onClick={() => onChange({ mode: 'cc-switch' })}
            className={`p-4 rounded-xl border-2 text-left transition-all ${
              isProxy
                ? 'border-primary bg-primary/5 shadow-sm'
                : 'border-border hover:border-primary/30 bg-card'
            }`}
          >
            <div className="flex items-center gap-2 mb-1">
              <Server className={`w-4 h-4 ${isProxy ? 'text-primary' : 'text-muted-foreground'}`} />
              <span className={`text-sm font-semibold ${isProxy ? 'text-primary' : ''}`}>
                cc-switch 代理
              </span>
            </div>
            <p className="text-xs text-muted-foreground">
              请求以 Anthropic 格式发往本地代理
            </p>
          </button>
        </div>
        {/* Visual mode indicator */}
        <div className={`mt-2 flex items-center gap-2 px-3 py-2 rounded-lg text-xs font-medium ${
          isProxy
            ? 'bg-amber-50 dark:bg-amber-950/30 text-amber-700 dark:text-amber-400 border border-amber-200 dark:border-amber-800'
            : 'bg-emerald-50 dark:bg-emerald-950/30 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-800'
        }`}>
          {isProxy ? (
            <>
              <Wifi className="w-3.5 h-3.5" />
              <span>
                当前: cc-switch 代理 — 请求 → 127.0.0.1:{settings.proxyPort}
                &nbsp;· 模型: {settings.model}
              </span>
            </>
          ) : (
            <>
              <Globe className="w-3.5 h-3.5" />
              <span>
                当前: 标准模式 — Provider: {PROVIDER_LABELS[settings.provider] || settings.provider}
                &nbsp;· 模型: {settings.model}
              </span>
            </>
          )}
        </div>
      </div>

      {/* ================================================ */}
      {/* cc-switch 模式专属配置                                 */}
      {/* ================================================ */}
      {isProxy && (
        <>
          {/* Proxy Port */}
          <div>
            <label className="block text-sm font-medium mb-2">
              代理端口
              <span className="text-xs text-muted-foreground ml-1">
                (cc switch 监听端口)
              </span>
            </label>
            <div className="flex items-center gap-2">
              <span className="text-sm text-muted-foreground shrink-0">127.0.0.1:</span>
              <input
                type="number"
                value={settings.proxyPort}
                onChange={(e) => {
                  const v = parseInt(e.target.value, 10)
                  if (v >= 1 && v <= 65535) onChange({ proxyPort: v })
                }}
                className="w-28 px-3 py-2 rounded-lg border border-border bg-background text-sm outline-none focus:ring-1 focus:ring-primary font-mono"
              />
            </div>
            <p className="text-xs text-muted-foreground mt-1">
              cc switch 代理的本地监听端口，默认 15721。请求将以 Anthropic Messages API 格式发往此端口。
            </p>
          </div>

          {/* Model (cc-switch: proxy handles translation) */}
          <div>
            <label className="block text-sm font-medium mb-2">
              模型
              <span className="text-xs text-muted-foreground ml-1">
                (代理负责映射到实际后端)
              </span>
            </label>
            <select
              value={settings.model}
              onChange={(e) => onChange({ model: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-border bg-background text-sm outline-none focus:ring-1 focus:ring-primary"
            >
              <option value="claude-opus-4-8">Claude Opus 4.8 (最强)</option>
              <option value="claude-sonnet-5">Claude Sonnet 5 (推荐)</option>
              <option value="claude-haiku-4-5">Claude Haiku 4.5 (快速)</option>
            </select>
            <p className="text-xs text-muted-foreground mt-1">
              你选择的模型名会发送给代理 — 代理内部负责翻译为实际后端模型。API Key 由代理管理，无需在此填写。
            </p>
          </div>

          {/* Token / Temp sliders still usable in proxy mode */}
          <div>
            <label className="block text-sm font-medium mb-2">
              最大Token数: {settings.maxTokens}
            </label>
            <input
              type="range"
              min={1024}
              max={32768}
              step={1024}
              value={settings.maxTokens}
              onChange={(e) => onChange({ maxTokens: Number(e.target.value) })}
              className="w-full"
            />
          </div>

          <div>
            <label className="block text-sm font-medium mb-2">
              温度: {settings.temperature.toFixed(1)}
            </label>
            <input
              type="range"
              min={0}
              max={1}
              step={0.1}
              value={settings.temperature}
              onChange={(e) => onChange({ temperature: Number(e.target.value) })}
              className="w-full"
            />
            <div className="flex justify-between text-xs text-muted-foreground mt-1">
              <span>精确 (0.0)</span>
              <span>创造性 (1.0)</span>
            </div>
          </div>
        </>
      )}

      {/* ================================================ */}
      {/* 标准模式配置 (provider / key / model / base_url)    */}
      {/* ================================================ */}
      {!isProxy && (
        <>
          {/* Provider */}
          <div>
            <label className="block text-sm font-medium mb-2">Provider</label>
            <div className="grid grid-cols-3 gap-2">
              {(['anthropic', 'openai', 'custom'] as const).map((p) => (
                <button
                  key={p}
                  onClick={() => onChange({ provider: p })}
                  className={`px-3 py-2 rounded-lg text-sm font-medium border transition-colors ${
                    settings.provider === p
                      ? 'border-primary bg-primary/10 text-primary'
                      : 'border-border hover:border-primary/50'
                  }`}
                >
                  {PROVIDER_LABELS[p]}
                </button>
              ))}
            </div>
          </div>

          {/* API Key */}
          <div>
            <label className="block text-sm font-medium mb-2">API Key</label>
            <div className="relative">
              <input
                type={showKey ? 'text' : 'password'}
                value={settings.apiKey}
                onChange={(e) => onChange({ apiKey: e.target.value })}
                placeholder="sk-..."
                className="w-full pl-3 pr-10 py-2 rounded-lg border border-border bg-background text-sm outline-none focus:ring-1 focus:ring-primary"
              />
              <button
                onClick={() => setShowKey(!showKey)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 p-0.5 text-muted-foreground hover:text-foreground"
              >
                {showKey ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
              </button>
            </div>
            <p className="text-xs text-muted-foreground mt-1">
              API Key仅存储在本机，不会上传到任何第三方服务器
            </p>
          </div>

          {/* Model */}
          <div>
            <label className="block text-sm font-medium mb-2">模型</label>
            <select
              value={settings.model}
              onChange={(e) => onChange({ model: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-border bg-background text-sm outline-none focus:ring-1 focus:ring-primary"
            >
              {settings.provider === 'anthropic' && (
                <>
                  <option value="claude-opus-4-8">Claude Opus 4.8 (最强)</option>
                  <option value="claude-sonnet-5">Claude Sonnet 5 (推荐)</option>
                  <option value="claude-haiku-4-5">Claude Haiku 4.5 (快速)</option>
                </>
              )}
              {settings.provider === 'openai' && (
                <>
                  <option value="gpt-4o">GPT-4o (推荐)</option>
                  <option value="gpt-4o-mini">GPT-4o Mini (快速)</option>
                </>
              )}
              {settings.provider === 'custom' && (
                <option value={settings.model}>{settings.model || '自定义模型'}</option>
              )}
            </select>
            {settings.provider === 'custom' && (
              <input
                type="text"
                value={settings.model}
                onChange={(e) => onChange({ model: e.target.value })}
                placeholder="输入模型名称..."
                className="w-full mt-2 px-3 py-2 rounded-lg border border-border bg-background text-sm outline-none focus:ring-1 focus:ring-primary"
              />
            )}
          </div>

          {/* Base URL */}
          {(settings.provider === 'custom' || settings.provider === 'anthropic') && (
            <div>
              <label className="block text-sm font-medium mb-2">
                API Base URL
                <span className="text-xs text-muted-foreground ml-1">
                  (自定义端点 / 代理地址)
                </span>
              </label>
              <input
                type="text"
                value={settings.baseUrl || ''}
                onChange={(e) => onChange({ baseUrl: e.target.value || null })}
                placeholder={
                  settings.provider === 'anthropic'
                    ? 'https://api.anthropic.com (留空使用默认)'
                    : 'https://api.example.com/v1'
                }
                className="w-full px-3 py-2 rounded-lg border border-border bg-background text-sm outline-none focus:ring-1 focus:ring-primary"
              />
            </div>
          )}

          {/* Max Tokens */}
          <div>
            <label className="block text-sm font-medium mb-2">
              最大Token数: {settings.maxTokens}
            </label>
            <input
              type="range"
              min={1024}
              max={32768}
              step={1024}
              value={settings.maxTokens}
              onChange={(e) => onChange({ maxTokens: Number(e.target.value) })}
              className="w-full"
            />
          </div>

          {/* Temperature */}
          <div>
            <label className="block text-sm font-medium mb-2">
              温度: {settings.temperature.toFixed(1)}
            </label>
            <input
              type="range"
              min={0}
              max={1}
              step={0.1}
              value={settings.temperature}
              onChange={(e) => onChange({ temperature: Number(e.target.value) })}
              className="w-full"
            />
            <div className="flex justify-between text-xs text-muted-foreground mt-1">
              <span>精确 (0.0)</span>
              <span>创造性 (1.0)</span>
            </div>
          </div>
        </>
      )}
    </div>
  )
}

// ---- Embedding Settings Tab ----
function EmbeddingSettingsTab({
  settings,
  onChange,
}: {
  settings: EmbeddingSettings
  onChange: (s: Partial<EmbeddingSettings>) => void
}) {
  return (
    <div className="space-y-5">
      <div>
        <label className="block text-sm font-medium mb-2">嵌入模型Provider</label>
        <div className="grid grid-cols-2 gap-2">
          {(['openai', 'local'] as const).map((p) => (
            <button
              key={p}
              onClick={() => onChange({ provider: p })}
              className={`px-3 py-2 rounded-lg text-sm font-medium border transition-colors ${
                settings.provider === p
                  ? 'border-primary bg-primary/10 text-primary'
                  : 'border-border hover:border-primary/50'
              }`}
            >
              {p === 'openai' ? 'OpenAI' : '本地模型'}
            </button>
          ))}
        </div>
      </div>

      <div>
        <label className="block text-sm font-medium mb-2">模型</label>
        <input
          type="text"
          value={settings.model}
          onChange={(e) => onChange({ model: e.target.value })}
          className="w-full px-3 py-2 rounded-lg border border-border bg-background text-sm outline-none focus:ring-1 focus:ring-primary"
        />
      </div>

      <p className="text-xs text-muted-foreground p-3 rounded-lg bg-muted/30">
        嵌入模型用于知识库的语义搜索。推荐使用 text-embedding-3-small (OpenAI)
        或 bge-large-zh-v1.5 (本地)。
      </p>
    </div>
  )
}

// ---- Appearance Settings Tab ----
function AppearanceSettingsTab({
  settings,
  onChange,
}: {
  settings: AppearanceSettings
  onChange: (s: Partial<AppearanceSettings>) => void
}) {
  return (
    <div className="space-y-5">
      <div>
        <label className="block text-sm font-medium mb-2">主题</label>
        <div className="grid grid-cols-3 gap-2">
          {([
            { id: 'light' as const, label: '☀️ 浅色' },
            { id: 'dark' as const, label: '🌙 深色' },
            { id: 'system' as const, label: '💻 跟随系统' },
          ]).map((theme) => (
            <button
              key={theme.id}
              onClick={() => onChange({ theme: theme.id })}
              className={`px-3 py-2 rounded-lg text-sm font-medium border transition-colors ${
                settings.theme === theme.id
                  ? 'border-primary bg-primary/10 text-primary'
                  : 'border-border hover:border-primary/50'
              }`}
            >
              {theme.label}
            </button>
          ))}
        </div>
      </div>

      <div>
        <label className="block text-sm font-medium mb-2">字体大小</label>
        <div className="grid grid-cols-3 gap-2">
          {([
            { id: 'small' as const, label: '小' },
            { id: 'medium' as const, label: '中' },
            { id: 'large' as const, label: '大' },
          ]).map((size) => (
            <button
              key={size.id}
              onClick={() => onChange({ fontSize: size.id })}
              className={`px-3 py-2 rounded-lg text-sm font-medium border transition-colors ${
                settings.fontSize === size.id
                  ? 'border-primary bg-primary/10 text-primary'
                  : 'border-border hover:border-primary/50'
              }`}
            >
              {size.label}
            </button>
          ))}
        </div>
      </div>

      <div>
        <label className="block text-sm font-medium mb-2">语言</label>
        <div className="grid grid-cols-2 gap-2">
          {([
            { id: 'zh-CN' as const, label: '🇨🇳 简体中文' },
            { id: 'en-US' as const, label: '🇺🇸 English' },
          ]).map((lang) => (
            <button
              key={lang.id}
              onClick={() => onChange({ language: lang.id })}
              className={`px-3 py-2 rounded-lg text-sm font-medium border transition-colors ${
                settings.language === lang.id
                  ? 'border-primary bg-primary/10 text-primary'
                  : 'border-border hover:border-primary/50'
              }`}
            >
              {lang.label}
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}

// ---- Advanced Settings Tab ----
function AdvancedSettingsTab({
  settings,
}: {
  settings: { pythonBackendUrl: string; autoStartBackend: boolean; maxHistoryMessages: number; enableWebSearch: boolean; debugMode: boolean }
}) {
  return (
    <div className="space-y-5">
      <div>
        <label className="block text-sm font-medium mb-2">后端服务地址</label>
        <input
          type="text"
          value={settings.pythonBackendUrl}
          readOnly
          className="w-full px-3 py-2 rounded-lg border border-border bg-muted text-sm"
        />
      </div>

      <div className="p-3 rounded-lg bg-muted/30 text-sm space-y-2">
        <div className="flex items-center justify-between">
          <span>最大历史消息数</span>
          <span className="font-mono">{settings.maxHistoryMessages}</span>
        </div>
        <div className="flex items-center justify-between">
          <span>启用联网搜索</span>
          <span className={settings.enableWebSearch ? 'text-success' : 'text-muted-foreground'}>
            {settings.enableWebSearch ? '已开启' : '已关闭'}
          </span>
        </div>
        <div className="flex items-center justify-between">
          <span>调试模式</span>
          <span className={settings.debugMode ? 'text-warning' : 'text-muted-foreground'}>
            {settings.debugMode ? '已开启' : '已关闭'}
          </span>
        </div>
      </div>
    </div>
  )
}

const PROVIDER_LABELS: Record<string, string> = {
  anthropic: 'Anthropic',
  openai: 'OpenAI',
  custom: '自定义',
}
