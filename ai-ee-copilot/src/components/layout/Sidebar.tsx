import { useSessionStore } from '@/stores/sessionStore'
import { apiService } from '@/services/api'
import { Plus, Pin, Trash2, MessageSquare, Search } from 'lucide-react'
import { useState } from 'react'

interface SidebarProps {
  onNewSession: () => void
}

export function Sidebar({ onNewSession }: SidebarProps) {
  const sessions = useSessionStore((s) => s.sessions)
  const activeSessionId = useSessionStore((s) => s.activeSessionId)
  const setActiveSession = useSessionStore((s) => s.setActiveSession)
  const togglePin = useSessionStore((s) => s.togglePin)
  const removeSession = useSessionStore((s) => s.removeSession)
  const [searchQuery, setSearchQuery] = useState('')

  const handleDeleteSession = async (sessionId: string) => {
    // Optimistic UI: remove from store immediately
    removeSession(sessionId)
    // Delete from backend
    try {
      await apiService.deleteSession(sessionId)
    } catch (err) {
      console.error('Failed to delete session:', err)
    }
  }

  const filtered = searchQuery.trim()
    ? sessions.filter((s) =>
        s.title.toLowerCase().includes(searchQuery.toLowerCase())
      )
    : sessions

  const pinnedSessions = filtered.filter((s) => s.isPinned)
  const unpinnedSessions = filtered.filter((s) => !s.isPinned)

  const formatDate = (dateStr: string) => {
    const date = new Date(dateStr)
    const now = new Date()
    const diff = now.getTime() - date.getTime()
    const days = Math.floor(diff / 86400000)

    if (days === 0) return '今天'
    if (days === 1) return '昨天'
    if (days < 7) return `${days}天前`
    return date.toLocaleDateString('zh-CN', { month: 'short', day: 'numeric' })
  }

  return (
    <div className="h-full flex flex-col">
      {/* Header */}
      <div className="p-3 border-b border-border">
        <button
          onClick={(e) => { e.stopPropagation(); onNewSession() }}
          className="w-full flex items-center justify-center gap-2 px-3 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:bg-primary/90 transition-colors"
        >
          <Plus className="w-4 h-4" />
          新建会话
        </button>
      </div>

      {/* Search */}
      <div className="px-3 py-2">
        <div className="relative">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-muted-foreground" />
          <input
            type="text"
            placeholder="搜索会话..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full pl-8 pr-3 py-1.5 text-sm bg-muted rounded-md border-0 outline-none focus:ring-1 focus:ring-primary placeholder:text-muted-foreground"
          />
        </div>
      </div>

      {/* Session List */}
      <div className="flex-1 overflow-y-auto px-2 py-1">
        {pinnedSessions.length > 0 && (
          <div className="mb-2">
            <div className="px-2 py-1 text-xs font-medium text-muted-foreground">
              置顶
            </div>
            {pinnedSessions.map((session) => (
              <SessionItem
                key={session.id}
                session={session}
                isActive={session.id === activeSessionId}
                onSelect={() => setActiveSession(session.id)}
                onTogglePin={() => togglePin(session.id)}
                onDelete={() => handleDeleteSession(session.id)}
                formatDate={formatDate}
              />
            ))}
          </div>
        )}

        <div>
          {unpinnedSessions.length > 0 && pinnedSessions.length > 0 && (
            <div className="px-2 py-1 text-xs font-medium text-muted-foreground">
              最近
            </div>
          )}
          {unpinnedSessions.map((session) => (
            <SessionItem
              key={session.id}
              session={session}
              isActive={session.id === activeSessionId}
              onSelect={() => setActiveSession(session.id)}
              onTogglePin={() => togglePin(session.id)}
              onDelete={() => handleDeleteSession(session.id)}
              formatDate={formatDate}
            />
          ))}
        </div>

        {filtered.length === 0 && (
          <div className="text-center py-8 text-sm text-muted-foreground">
            {searchQuery ? '无匹配结果' : '暂无会话'}
          </div>
        )}
      </div>
    </div>
  )
}

// Session item sub-component
function SessionItem({
  session,
  isActive,
  onSelect,
  onTogglePin,
  onDelete,
  formatDate,
}: {
  session: { id: string; title: string; isPinned: boolean; messageCount: number; updatedAt: string }
  isActive: boolean
  onSelect: () => void
  onTogglePin: () => void
  onDelete: () => void
  formatDate: (date: string) => string
}) {
  return (
    <div
      onClick={onSelect}
      className={`group flex items-start gap-2 px-2 py-2 rounded-lg cursor-pointer mb-0.5 transition-colors ${
        isActive
          ? 'bg-primary/10 text-primary'
          : 'hover:bg-muted text-foreground'
      }`}
    >
      <MessageSquare className="w-4 h-4 mt-0.5 shrink-0" />
      <div className="flex-1 min-w-0">
        <div className="text-sm truncate">{session.title}</div>
        <div className="text-xs text-muted-foreground mt-0.5">
          {session.messageCount} 条消息 · {formatDate(session.updatedAt)}
        </div>
      </div>
      <div className="hidden group-hover:flex items-center gap-0.5 shrink-0">
        <button
          onClick={(e) => {
            e.stopPropagation()
            onTogglePin()
          }}
          className={`p-0.5 rounded hover:bg-background ${
            session.isPinned ? 'text-primary' : 'text-muted-foreground'
          }`}
          title={session.isPinned ? '取消置顶' : '置顶'}
        >
          <Pin className="w-3.5 h-3.5" />
        </button>
        <button
          onClick={(e) => {
            e.stopPropagation()
            onDelete()
          }}
          className="p-0.5 rounded hover:bg-background text-muted-foreground hover:text-destructive"
          title="删除"
        >
          <Trash2 className="w-3.5 h-3.5" />
        </button>
      </div>
    </div>
  )
}
