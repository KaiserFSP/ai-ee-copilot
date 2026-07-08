import type { Message, FileAttachment } from '@/types'

// Backend URL - use Electron IPC or direct HTTP
let backendUrl = 'http://localhost:8777'

// Initialize from Electron
async function initBackendUrl() {
  if (window.electronAPI) {
    try {
      backendUrl = await window.electronAPI.getPythonUrl()
    } catch {
      // Use default
    }
  }
}

// Initialize immediately
initBackendUrl()

// ============================================================
// API Service
// ============================================================
export const apiService = {
  // --- Health Check ---
  async healthCheck(): Promise<boolean> {
    try {
      const res = await fetch(`${backendUrl}/health`, { method: 'GET' })
      return res.ok
    } catch {
      return false
    }
  },

  // --- File Upload ---
  async uploadFile(file: File): Promise<{ filePath: string }> {
    const formData = new FormData()
    formData.append('file', file)

    const res = await fetch(`${backendUrl}/api/files/upload`, {
      method: 'POST',
      body: formData,
    })

    if (!res.ok) {
      const detail = await _extractErrorDetail(res)
      throw new Error(detail)
    }
    return res.json()
  },

  // --- Chat / Agent Execution (SSE Streaming) ---
  async sendMessage(
    sessionId: string,
    message: Message,
    onChunk: (chunk: string, agentType?: string) => void,
    onComplete: (fullContent: string, agentType?: string) => void,
    onError: (error: string) => void,
    onThinking?: (text: string, agentType?: string) => void
  ): Promise<void> {
    // Extract text from all content blocks (including file-attachment hints)
    const textParts: string[] = []
    const fileIds: string[] = []
    const fileMetas: Array<{ id: string; filename: string; fileType: string; filePath: string }> = []

    for (const c of message.content) {
      if (c.type === 'text' && c.text) {
        textParts.push(c.text)
      }
      if (c.type === 'file-attachment' && c.file) {
        fileIds.push(c.file.id)
        fileMetas.push({
          id: c.file.id,
          filename: c.file.filename,
          fileType: c.file.fileType,
          filePath: c.file.filePath,
        })
        // Include file hint in the text so the backend knows about it even without fileIds processing
        textParts.push(`[已上传文件: ${c.file.filename} (${c.file.fileType})]`)
      }
    }

    const textContent = textParts.join('\n')

    const body = JSON.stringify({
      sessionId,
      message: textContent,
      fileIds,
      fileMetas,  // NEW: pass file metadata alongside IDs
      context: {
        projectName: undefined,
        projectPhase: undefined,
      },
    })

    const res = await fetch(`${backendUrl}/api/chat/send`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body,
    })

    if (!res.ok) {
      throw new Error(`请求失败: ${res.status} ${res.statusText}`)
    }

    // Read SSE stream
    const reader = res.body?.getReader()
    if (!reader) {
      throw new Error('无法读取响应流')
    }

    const decoder = new TextDecoder()
    let fullContent = ''
    let agentType: string | undefined

    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      const text = decoder.decode(value, { stream: true })
      const lines = text.split('\n')

      for (const line of lines) {
        if (line.startsWith('data: ')) {
          const data = line.slice(6).trim()

          if (data === '[DONE]') {
            onComplete(fullContent, agentType)
            return
          }

          try {
            const parsed = JSON.parse(data)

            if (parsed.event === 'error') {
              onError(parsed.data?.message || '未知错误')
              return
            }

            if (parsed.event === 'thinking') {
              onThinking?.(parsed.data?.content || parsed.content || '', parsed.agentType)
            }

            if (parsed.event === 'message') {
              const chunk = parsed.data?.content || ''
              fullContent += chunk
              agentType = parsed.agentType || agentType
              onChunk(chunk, parsed.agentType)
            }

            if (parsed.event === 'card') {
              // Card data - will be handled by specialized card renderers
              agentType = parsed.agentType || agentType
              onChunk('\n', parsed.agentType)
            }

            if (parsed.event === 'done') {
              onComplete(fullContent, agentType)
              return
            }
          } catch (e: any) {
            // Log parse errors but don't crash the stream
            console.warn('[SSE] Failed to parse line:', line.slice(0, 80), e?.message || e)
          }
        }
      }
    }

    onComplete(fullContent, agentType)
  },

  // --- Projects ---
  async getProjects() {
    const res = await fetch(`${backendUrl}/api/projects`)
    if (!res.ok) throw new Error('获取项目列表失败')
    return res.json()
  },

  async createProject(data: { name: string; description?: string; phase?: string }) {
    const res = await fetch(`${backendUrl}/api/projects`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    })
    if (!res.ok) throw new Error('创建项目失败')
    return res.json()
  },

  // --- Sessions ---
  async getSessions(projectId?: string) {
    const params = projectId ? `?projectId=${projectId}` : ''
    const res = await fetch(`${backendUrl}/api/sessions${params}`)
    if (!res.ok) throw new Error('获取会话列表失败')
    return res.json()
  },

  async createSession(data: { projectId?: string; title?: string }) {
    const res = await fetch(`${backendUrl}/api/sessions`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    })
    if (!res.ok) throw new Error('创建会话失败')
    return res.json()
  },

  // --- Settings ---
  async getSettings() {
    const res = await fetch(`${backendUrl}/api/settings`)
    if (!res.ok) throw new Error('获取设置失败')
    return res.json()
  },

  async updateSettings(settings: Record<string, any>) {
    const res = await fetch(`${backendUrl}/api/settings`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(settings),
    })
    if (!res.ok) throw new Error('更新设置失败')
    return res.json()
  },

  // --- Knowledge Base ---
  async getKnowledgeStats() {
    const res = await fetch(`${backendUrl}/api/knowledge/stats`)
    if (!res.ok) throw new Error('获取知识库统计失败')
    const data = await res.json()
    return data.stats || {}
  },

  async searchKnowledge(params: { query: string; category?: string; topK?: number }) {
    const res = await fetch(`${backendUrl}/api/knowledge/search`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(params),
    })
    if (!res.ok) throw new Error('知识库搜索失败')
    const data = await res.json()
    return data.results || []
  },

  async seedKnowledge() {
    const res = await fetch(`${backendUrl}/api/knowledge/seed`, { method: 'POST' })
    if (!res.ok) throw new Error('导入预置数据失败')
    return res.json()
  },

  async uploadKnowledgeDocument(file: File, category: string = 'user_docs') {
    const formData = new FormData()
    formData.append('file', file)
    const res = await fetch(`${backendUrl}/api/knowledge/upload?category=${category}`, {
      method: 'POST',
      body: formData,
    })
    if (!res.ok) {
      const detail = await _extractErrorDetail(res)
      throw new Error(detail)
    }
    return res.json()
  },

  async deleteKnowledge(id: string, collection: string = 'cases') {
    const res = await fetch(`${backendUrl}/api/knowledge/${collection}/${id}`, {
      method: 'DELETE',
    })
    if (!res.ok) throw new Error('删除知识条目失败')
    return res.json()
  },

  // --- Report Export ---
  async exportReport(data: { format: string; content: any }) {
    const res = await fetch(`${backendUrl}/api/report/export`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    })
    if (!res.ok) throw new Error('导出报告失败')
    return res.json()
  },

  // --- Messages ---
  async getMessages(sessionId: string): Promise<Message[]> {
    const res = await fetch(`${backendUrl}/api/sessions/${sessionId}/messages`)
    if (!res.ok) throw new Error('获取消息列表失败')
    return res.json()
  },

  // --- Delete Session ---
  async deleteSession(sessionId: string): Promise<void> {
    const res = await fetch(`${backendUrl}/api/sessions/${sessionId}`, {
      method: 'DELETE',
    })
    if (!res.ok) throw new Error('删除会话失败')
  },
}

// ============================================================
// Helpers
// ============================================================

async function _extractErrorDetail(res: Response): Promise<string> {
  try {
    const body = await res.json()
    // FastAPI returns {"detail": "..."} for HTTPException
    if (body.detail) return body.detail
    // Our own error returns {"error": "..."}
    if (body.error) return body.error
    return `${res.status} ${res.statusText}`
  } catch {
    return `${res.status} ${res.statusText}`
  }
}
