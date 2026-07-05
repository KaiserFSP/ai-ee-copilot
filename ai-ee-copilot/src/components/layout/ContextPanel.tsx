import { useState, useEffect } from 'react'
import { useProjectStore, useSessionStore } from '@/stores/sessionStore'
import { useChatStore } from '@/stores/chatStore'
import { apiService } from '@/services/api'
import { FolderOpen, Tag, Clock, FileText, X } from 'lucide-react'
import type { ProjectPhase, Session } from '@/types'

const PHASE_LABELS: Record<ProjectPhase, string> = {
  '方案设计': '方案设计',
  'PCB设计': 'PCB设计',
  '样机调试': '样机调试',
  '试产跟进': '试产跟进',
  '量产支持': '量产支持',
}

const PHASE_COLORS: Record<ProjectPhase, string> = {
  '方案设计': 'bg-blue-100 text-blue-700 dark:bg-blue-900 dark:text-blue-200',
  'PCB设计': 'bg-purple-100 text-purple-700 dark:bg-purple-900 dark:text-purple-200',
  '样机调试': 'bg-amber-100 text-amber-700 dark:bg-amber-900 dark:text-amber-200',
  '试产跟进': 'bg-green-100 text-green-700 dark:bg-green-900 dark:text-green-200',
  '量产支持': 'bg-teal-100 text-teal-700 dark:bg-teal-900 dark:text-teal-200',
}

export function ContextPanel() {
  const projects = useProjectStore((s) => s.projects)
  const activeProjectId = useProjectStore((s) => s.activeProjectId)
  const setActiveProject = useProjectStore((s) => s.setActiveProject)
  const addProject = useProjectStore((s) => s.addProject)
  const setProjects = useProjectStore((s) => s.setProjects)
  const pendingFiles = useChatStore((s) => s.pendingFiles)
  const removePendingFile = useChatStore((s) => s.removePendingFile)
  const addSession = useSessionStore((s) => s.addSession)

  const [showCreateForm, setShowCreateForm] = useState(false)
  const [newProjectName, setNewProjectName] = useState('')
  const [newProjectPhase, setNewProjectPhase] = useState<ProjectPhase>('方案设计')

  const activeProject = projects.find((p) => p.id === activeProjectId)

  // Load projects on mount
  useEffect(() => {
    const loadProjects = async () => {
      try {
        const list = await apiService.getProjects()
        setProjects(list)
      } catch (err) {
        console.error('Failed to load projects:', err)
      }
    }
    loadProjects()
  }, [])

  const handleCreateProject = async () => {
    if (!newProjectName.trim()) return
    try {
      const result = await apiService.createProject({
        name: newProjectName.trim(),
        phase: newProjectPhase,
      })
      addProject({
        id: result.id,
        name: result.name,
        description: result.description || '',
        phase: result.phase as ProjectPhase,
        createdAt: result.createdAt,
        updatedAt: result.updatedAt,
      })
    } catch (err) {
      console.error('Failed to create project:', err)
      // Fallback: create locally
      addProject({
        id: `project-${Date.now()}`,
        name: newProjectName.trim(),
        description: '',
        phase: newProjectPhase,
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
      })
    }
    setNewProjectName('')
    setShowCreateForm(false)
  }

  const handleNewSession = async () => {
    try {
      const result = await apiService.createSession({ projectId: activeProjectId ?? undefined })
      addSession({
        id: result.id,
        projectId: result.projectId ?? null,
        title: result.title,
        createdAt: result.createdAt,
        updatedAt: result.updatedAt,
        isPinned: result.isPinned ?? false,
        messageCount: result.messageCount ?? 0,
      })
      useChatStore.getState().clearMessages()
    } catch (err) {
      console.error('Failed to create session:', err)
      // Local fallback
      addSession({
        id: `session-${Date.now()}`,
        projectId: activeProjectId,
        title: `新会话 ${new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })}`,
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
        isPinned: false,
        messageCount: 0,
      })
    }
  }

  const handleExportReport = () => {
    alert('报告导出功能: 请确保已进行对话分析后，在综合报告卡片中导出。')
  }

  return (
    <div className="h-full flex flex-col">
      {/* Header */}
      <div className="p-3 border-b border-border">
        <h2 className="text-sm font-semibold flex items-center gap-2">
          <FolderOpen className="w-4 h-4 text-primary" />
          上下文信息
        </h2>
      </div>

      <div className="flex-1 overflow-y-auto p-3 space-y-4">
        {/* Current Project */}
        <section>
          <h3 className="text-xs font-medium text-muted-foreground mb-2 flex items-center gap-1.5">
            <Tag className="w-3 h-3" />
            当前项目
          </h3>
          {activeProject ? (
            <div className="p-3 rounded-lg bg-muted/50 border border-border">
              <div className="text-sm font-medium">{activeProject.name}</div>
              <div className="text-xs text-muted-foreground mt-1">
                {activeProject.description || '暂无描述'}
              </div>
              <span
                className={`inline-block mt-2 px-2 py-0.5 rounded-full text-xs font-medium ${
                  PHASE_COLORS[activeProject.phase]
                }`}
              >
                {PHASE_LABELS[activeProject.phase]}
              </span>
            </div>
          ) : (
            <>
              {!showCreateForm && (
                <div className="text-xs text-muted-foreground p-3 rounded-lg bg-muted/30 border border-dashed border-border text-center">
                  未选择项目 —
                  <button
                    className="text-primary underline ml-1"
                    onClick={() => setShowCreateForm(true)}
                  >
                    创建项目
                  </button>
                </div>
              )}

              {showCreateForm && (
                <div className="p-3 rounded-lg bg-muted/50 border border-border space-y-2">
                  <input
                    type="text"
                    value={newProjectName}
                    onChange={(e) => setNewProjectName(e.target.value)}
                    placeholder="项目名称"
                    className="w-full px-2 py-1.5 text-xs bg-background border border-border rounded-md outline-none focus:ring-1 focus:ring-primary"
                    autoFocus
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') handleCreateProject()
                      if (e.key === 'Escape') { setShowCreateForm(false); setNewProjectName('') }
                    }}
                  />
                  <select
                    value={newProjectPhase}
                    onChange={(e) => setNewProjectPhase(e.target.value as ProjectPhase)}
                    className="w-full px-2 py-1.5 text-xs bg-background border border-border rounded-md outline-none"
                  >
                    {(['方案设计', 'PCB设计', '样机调试', '试产跟进', '量产支持'] as ProjectPhase[]).map((p) => (
                      <option key={p} value={p}>{PHASE_LABELS[p]}</option>
                    ))}
                  </select>
                  <div className="flex gap-2">
                    <button
                      onClick={handleCreateProject}
                      disabled={!newProjectName.trim()}
                      className="flex-1 px-3 py-1.5 bg-primary text-primary-foreground rounded-md text-xs font-medium disabled:opacity-50"
                    >
                      创建
                    </button>
                    <button
                      onClick={() => { setShowCreateForm(false); setNewProjectName('') }}
                      className="px-3 py-1.5 text-xs rounded-md hover:bg-muted"
                    >
                      取消
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </section>

        {/* Quick Project Switcher */}
        {projects.length > 1 && (
          <section>
            <h3 className="text-xs font-medium text-muted-foreground mb-2">
              切换项目
            </h3>
            <div className="space-y-1">
              {projects.map((project) => (
                <button
                  key={project.id}
                  onClick={() => setActiveProject(project.id)}
                  className={`w-full text-left px-3 py-2 rounded-lg text-sm transition-colors ${
                    project.id === activeProjectId
                      ? 'bg-primary/10 text-primary'
                      : 'hover:bg-muted'
                  }`}
                >
                  <div className="truncate">{project.name}</div>
                  <span
                    className={`inline-block mt-1 px-1.5 py-0 text-[10px] rounded-full ${
                      PHASE_COLORS[project.phase]
                    }`}
                  >
                    {PHASE_LABELS[project.phase]}
                  </span>
                </button>
              ))}
            </div>
          </section>
        )}

        {/* Recent Files in Session */}
        {pendingFiles.length > 0 && (
          <section>
            <h3 className="text-xs font-medium text-muted-foreground mb-2 flex items-center gap-1.5">
              <FileText className="w-3 h-3" />
              本次上传文件
            </h3>
            <div className="space-y-1">
              {pendingFiles.map((file) => (
                <div
                  key={file.id}
                  className="flex items-center gap-2 px-2 py-1.5 rounded-lg bg-muted/30 text-sm group"
                >
                  <FileText className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                  <span className="truncate flex-1">{file.filename}</span>
                  <button
                    onClick={() => removePendingFile(file.id)}
                    className="p-0.5 rounded hover:bg-muted opacity-0 group-hover:opacity-100 transition-opacity"
                  >
                    <X className="w-3 h-3 text-muted-foreground" />
                  </button>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* Phase Info */}
        <section>
          <h3 className="text-xs font-medium text-muted-foreground mb-2 flex items-center gap-1.5">
            <Clock className="w-3 h-3" />
            快捷操作
          </h3>
          <div className="space-y-1.5">
            <button
              onClick={handleExportReport}
              className="w-full text-left px-3 py-2 rounded-lg text-sm hover:bg-muted transition-colors flex items-center gap-2"
            >
              <FileText className="w-3.5 h-3.5 text-muted-foreground" />
              导出当前报告
            </button>
            <button
              onClick={handleNewSession}
              className="w-full text-left px-3 py-2 rounded-lg text-sm hover:bg-muted transition-colors flex items-center gap-2"
            >
              <FileText className="w-3.5 h-3.5 text-muted-foreground" />
              新建空白会话
            </button>
          </div>
        </section>
      </div>
    </div>
  )
}
