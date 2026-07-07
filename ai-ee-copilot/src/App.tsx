import { useEffect, useState } from 'react'
import { AppShell } from '@/components/layout/AppShell'
import { useSettingsStore } from '@/stores/settingsStore'
import { useSessionStore, useProjectStore } from '@/stores/sessionStore'
import { apiService } from '@/services/api'

export default function App() {
  const settings = useSettingsStore((s) => s.settings)
  const setSessions = useSessionStore((s) => s.setSessions)
  const setActiveSession = useSessionStore((s) => s.setActiveSession)
  const sessions = useSessionStore((s) => s.sessions)
  const setProjects = useProjectStore((s) => s.setProjects)
  const [loading, setLoading] = useState(true)

  // Apply theme on mount
  useEffect(() => {
    const root = document.documentElement
    const theme = settings.appearance.theme
    if (theme === 'dark') {
      root.classList.add('dark')
    } else if (theme === 'light') {
      root.classList.remove('dark')
    } else {
      const mq = window.matchMedia('(prefers-color-scheme: dark)')
      if (mq.matches) root.classList.add('dark')
      else root.classList.remove('dark')
    }
  }, [settings.appearance.theme])

  // Load sessions and projects from backend on mount
  useEffect(() => {
    const loadData = async () => {
      try {
        const backendOnline = await apiService.healthCheck()
        if (!backendOnline) {
          console.warn('Backend not available, skipping data load')
          setLoading(false)
          return
        }

        const [sessionList, projectList] = await Promise.all([
          apiService.getSessions(),
          apiService.getProjects(),
        ])

        setProjects(projectList)
        if (sessionList.length > 0) {
          setSessions(sessionList)
          setActiveSession(sessionList[0].id)
        } else {
          // No sessions exist yet — auto-create one so the user can start chatting immediately
          try {
            const result = await apiService.createSession({})
            const newSession = {
              id: result.id,
              projectId: result.projectId ?? null,
              title: result.title,
              createdAt: result.createdAt,
              updatedAt: result.updatedAt,
              isPinned: result.isPinned ?? false,
              messageCount: result.messageCount ?? 0,
            }
            useSessionStore.getState().addSession(newSession)
          } catch {
            // Backend unreachable — create a local-only session so the UI is usable
            const localSession = {
              id: `session-${Date.now()}`,
              projectId: null,
              title: '新会话',
              createdAt: new Date().toISOString(),
              updatedAt: new Date().toISOString(),
              isPinned: false,
              messageCount: 0,
            }
            useSessionStore.getState().addSession(localSession)
          }
        }
      } catch (err) {
        console.error('Failed to load data from backend:', err)
      } finally {
        setLoading(false)
      }
    }
    loadData()
  }, [])

  if (loading) {
    return (
      <div className="h-screen flex items-center justify-center bg-background">
        <div className="text-muted-foreground text-sm">正在连接后端服务...</div>
      </div>
    )
  }

  return <AppShell />
}
