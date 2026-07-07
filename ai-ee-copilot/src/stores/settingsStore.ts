import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import type { AppSettings, LLMSettings, EmbeddingSettings, AppearanceSettings } from '@/types'

interface SettingsState {
  settings: AppSettings

  // Actions
  updateLLMSettings: (llm: Partial<LLMSettings>) => void
  updateEmbeddingSettings: (embedding: Partial<EmbeddingSettings>) => void
  updateAppearanceSettings: (appearance: Partial<AppearanceSettings>) => void
  setApiKey: (provider: string, key: string) => void
  resetToDefaults: () => void
}

const defaultSettings: AppSettings = {
  llm: {
    provider: 'anthropic',
    apiKey: '',
    model: 'claude-sonnet-5',
    baseUrl: null,
    maxTokens: 8192,
    temperature: 0.3,
    mode: 'normal',
    proxyPort: 15721,
  },
  embedding: {
    provider: 'openai',
    model: 'text-embedding-3-small',
    apiKey: '',
    baseUrl: null,
  },
  appearance: {
    theme: 'system',
    language: 'zh-CN',
    fontSize: 'medium',
  },
  advanced: {
    pythonBackendUrl: 'http://localhost:8777',
    autoStartBackend: true,
    maxHistoryMessages: 50,
    enableWebSearch: false,
    debugMode: false,
  },
}

export const useSettingsStore = create<SettingsState>()(
  persist(
    (set) => ({
      settings: defaultSettings,

      updateLLMSettings: (llm) =>
        set((state) => ({
          settings: {
            ...state.settings,
            llm: { ...state.settings.llm, ...llm },
          },
        })),

      updateEmbeddingSettings: (embedding) =>
        set((state) => ({
          settings: {
            ...state.settings,
            embedding: { ...state.settings.embedding, ...embedding },
          },
        })),

      updateAppearanceSettings: (appearance) =>
        set((state) => ({
          settings: {
            ...state.settings,
            appearance: { ...state.settings.appearance, ...appearance },
          },
        })),

      setApiKey: (provider, key) =>
        set((state) => {
          if (provider === 'anthropic' || provider === 'openai') {
            return {
              settings: {
                ...state.settings,
                llm: {
                  ...state.settings.llm,
                  provider: provider as 'anthropic' | 'openai',
                  apiKey: key,
                },
              },
            }
          }
          return state
        }),

      resetToDefaults: () => set({ settings: defaultSettings }),
    }),
    {
      name: 'ai-ee-copilot-settings',
      partialize: (state) => ({
        settings: {
          ...state.settings,
          llm: { ...state.settings.llm, apiKey: '' }, // Don't persist API key to disk for security
        },
      }),
    }
  )
)
