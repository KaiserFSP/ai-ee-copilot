import { useState, useCallback } from 'react'
import { Sidebar } from './Sidebar'
import { ChatPanel } from '@/components/chat/ChatPanel'
import { ContextPanel } from './ContextPanel'
import { SettingsModal } from '@/components/settings/SettingsModal'
import { useSettingsStore } from '@/stores/settingsStore'
import { useSessionStore } from '@/stores/sessionStore'
import { useChatStore } from '@/stores/chatStore'
import { apiService } from '@/services/api'
import { Menu, Settings, Cpu, PanelRightClose, PanelRight } from 'lucide-react'
import type { Session } from '@/types'

export function AppShell() {
  const [sidebarOpen, setSidebarOpen] = useState(true)
  const [contextPanelOpen, setContextPanelOpen] = useState(true)
  const [settingsOpen, setSettingsOpen] = useState(false)

  const addSession = useSessionStore((s) => s.addSession)

  const handleNewSession = useCallback(async () => {
    try {
      const result = await apiService.createSession({})
      const newSession: Session = {
        id: result.id,
        projectId: result.projectId ?? null,
        title: result.title,
        createdAt: result.createdAt,
        updatedAt: result.updatedAt,
        isPinned: result.isPinned ?? false,
        messageCount: result.messageCount ?? 0,
      }
      addSession(newSession)
      useChatStore.getState().clearMessages()
    } catch (err) {
      console.error('Failed to create session:', err)
      // Fallback: create locally so UI still works
      const newSession: Session = {
        id: `session-${Date.now()}`,
        projectId: null,
        title: `新会话 ${new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })}`,
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
        isPinned: false,
        messageCount: 0,
      }
      addSession(newSession)
    }
  }, [addSession])
  const theme = useSettingsStore((s) => s.settings.appearance.theme)

  return (
    <div className="h-screen flex flex-col bg-background overflow-hidden">
      {/* Title Bar */}
      <header className="h-12 border-b border-border bg-card flex items-center px-3 gap-3 shrink-0 select-none">
        <button
          onClick={() => setSidebarOpen(!sidebarOpen)}
          className="p-1.5 rounded-md hover:bg-muted transition-colors"
          title="切换侧边栏"
        >
          <Menu className="w-4 h-4" />
        </button>

        <div className="flex items-center gap-2 min-w-0">
          <Cpu className="w-5 h-5 text-primary shrink-0" />
          <span className="font-semibold text-sm truncate">
            AI电子工程师副驾驶
          </span>
        </div>

        <div className="flex-1" />

        <button
          onClick={() => setContextPanelOpen(!contextPanelOpen)}
          className="p-1.5 rounded-md hover:bg-muted transition-colors"
          title="切换上下文面板"
        >
          {contextPanelOpen ? (
            <PanelRightClose className="w-4 h-4" />
          ) : (
            <PanelRight className="w-4 h-4" />
          )}
        </button>

        <button
          onClick={() => setSettingsOpen(true)}
          className="p-1.5 rounded-md hover:bg-muted transition-colors"
          title="设置"
        >
          <Settings className="w-4 h-4" />
        </button>
      </header>

      {/* Main Content Area */}
      <div className="flex-1 flex overflow-hidden">
        {/* Left Sidebar */}
        {sidebarOpen && (
          <aside className="w-64 border-r border-border bg-card shrink-0 overflow-hidden">
            <Sidebar onNewSession={handleNewSession} />
          </aside>
        )}

        {/* Center Chat Area */}
        <main className="flex-1 flex flex-col min-w-0 overflow-hidden">
          <ChatPanel />
        </main>

        {/* Right Context Panel */}
        {contextPanelOpen && (
          <aside className="w-72 border-l border-border bg-card shrink-0 overflow-hidden">
            <ContextPanel />
          </aside>
        )}
      </div>

      {/* Settings Modal */}
      <SettingsModal
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
      />
    </div>
  )
}
