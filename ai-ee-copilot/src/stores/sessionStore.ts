import { create } from 'zustand'
import type { Session, Project, ProjectPhase } from '@/types'

// ---- Session Store ----
interface SessionState {
  sessions: Session[]
  activeSessionId: string | null

  setSessions: (sessions: Session[]) => void
  addSession: (session: Session) => void
  updateSession: (sessionId: string, updates: Partial<Session>) => void
  removeSession: (sessionId: string) => void
  setActiveSession: (sessionId: string) => void
  togglePin: (sessionId: string) => void
}

export const useSessionStore = create<SessionState>()((set) => ({
  sessions: [],
  activeSessionId: null,

  setSessions: (sessions) => set({ sessions }),
  addSession: (session) =>
    set((state) => ({
      sessions: [session, ...state.sessions],
      activeSessionId: session.id,
    })),
  updateSession: (sessionId, updates) =>
    set((state) => ({
      sessions: state.sessions.map((s) =>
        s.id === sessionId ? { ...s, ...updates } : s
      ),
    })),
  removeSession: (sessionId) =>
    set((state) => {
      const filtered = state.sessions.filter((s) => s.id !== sessionId)
      return {
        sessions: filtered,
        activeSessionId:
          state.activeSessionId === sessionId
            ? filtered[0]?.id ?? null
            : state.activeSessionId,
      }
    }),
  setActiveSession: (sessionId) => set({ activeSessionId: sessionId }),
  togglePin: (sessionId) =>
    set((state) => ({
      sessions: state.sessions.map((s) =>
        s.id === sessionId ? { ...s, isPinned: !s.isPinned } : s
      ),
    })),
}))

// ---- Project Store ----
interface ProjectState {
  projects: Project[]
  activeProjectId: string | null

  setProjects: (projects: Project[]) => void
  addProject: (project: Project) => void
  updateProject: (projectId: string, updates: Partial<Project>) => void
  removeProject: (projectId: string) => void
  setActiveProject: (projectId: string | null) => void

  // Derived
  getActiveProject: () => Project | undefined
}

export const useProjectStore = create<ProjectState>()((set, get) => ({
  projects: [],
  activeProjectId: null,

  setProjects: (projects) => set({ projects }),
  addProject: (project) =>
    set((state) => ({
      projects: [...state.projects, project],
      activeProjectId: project.id,
    })),
  updateProject: (projectId, updates) =>
    set((state) => ({
      projects: state.projects.map((p) =>
        p.id === projectId ? { ...p, ...updates, updatedAt: new Date().toISOString() } : p
      ),
    })),
  removeProject: (projectId) =>
    set((state) => ({
      projects: state.projects.filter((p) => p.id !== projectId),
      activeProjectId:
        state.activeProjectId === projectId ? null : state.activeProjectId,
    })),
  setActiveProject: (projectId) => set({ activeProjectId: projectId }),
  getActiveProject: () => {
    const { projects, activeProjectId } = get()
    return projects.find((p) => p.id === activeProjectId)
  },
}))
