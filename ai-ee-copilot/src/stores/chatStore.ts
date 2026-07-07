import { create } from 'zustand'
import type { Message, MessageContent, AgentType, FileAttachment } from '@/types'

interface ChatState {
  // Current session messages
  messages: Message[]
  isLoading: boolean
  streamingContent: string
  streamingAgentType: AgentType | null
  thinkingText: string
  error: string | null

  // File uploads in current session
  pendingFiles: FileAttachment[]

  // Actions
  setMessages: (messages: Message[]) => void
  addMessage: (message: Message) => void
  updateMessage: (messageId: string, updates: Partial<Message>) => void
  removeMessage: (messageId: string) => void
  clearMessages: () => void

  setLoading: (loading: boolean) => void
  setStreamingContent: (content: string) => void
  appendStreamingContent: (chunk: string) => void
  setStreamingAgentType: (agentType: AgentType | null) => void
  setThinkingText: (text: string) => void
  setError: (error: string | null) => void

  addPendingFile: (file: FileAttachment) => void
  removePendingFile: (fileId: string) => void
  clearPendingFiles: () => void

  // Helper to build user message
  createUserMessage: (
    sessionId: string,
    text: string,
    files: FileAttachment[]
  ) => Message
}

let messageCounter = 0
function generateId(): string {
  messageCounter++
  return `msg_${Date.now()}_${messageCounter}`
}

export const useChatStore = create<ChatState>()((set, get) => ({
  messages: [],
  isLoading: false,
  streamingContent: '',
  streamingAgentType: null,
  thinkingText: '',
  error: null,
  pendingFiles: [],

  setMessages: (messages) => set({ messages }),

  addMessage: (message) =>
    set((state) => ({ messages: [...state.messages, message] })),

  updateMessage: (messageId, updates) =>
    set((state) => ({
      messages: state.messages.map((m) =>
        m.id === messageId ? { ...m, ...updates } : m
      ),
    })),

  removeMessage: (messageId) =>
    set((state) => ({
      messages: state.messages.filter((m) => m.id !== messageId),
    })),

  clearMessages: () =>
    set({ messages: [], streamingContent: '', streamingAgentType: null, thinkingText: '', error: null }),

  setLoading: (loading) => set({ isLoading: loading }),
  setStreamingContent: (content) => set({ streamingContent: content }),
  appendStreamingContent: (chunk) =>
    set((state) => ({ streamingContent: state.streamingContent + chunk })),
  setStreamingAgentType: (agentType) => set({ streamingAgentType: agentType }),
  setThinkingText: (text) => set({ thinkingText: text }),
  setError: (error) => set({ error }),

  addPendingFile: (file) =>
    set((state) => ({ pendingFiles: [...state.pendingFiles, file] })),

  removePendingFile: (fileId) =>
    set((state) => ({
      pendingFiles: state.pendingFiles.filter((f) => f.id !== fileId),
    })),

  clearPendingFiles: () => set({ pendingFiles: [] }),

  createUserMessage: (sessionId, text, files) => {
    const contents: MessageContent[] = []

    if (text.trim()) {
      contents.push({ type: 'text', text: text.trim() })
    }

    for (const file of files) {
      contents.push({
        type: 'file-attachment',
        file,
        text: `[上传文件: ${file.filename}]`,
      })
    }

    return {
      id: generateId(),
      sessionId,
      role: 'user',
      content: contents,
      createdAt: new Date().toISOString(),
    }
  },
}))
