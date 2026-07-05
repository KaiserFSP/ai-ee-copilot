/**
 * Knowledge Retrieval Agent Card — case search, standard references, datasheet params.
 */
import { useState } from 'react'
import { BookOpen, FileText, ExternalLink, Calendar, Tag, Search } from 'lucide-react'
import type { KnowledgeCardData, KnowledgeCase, StandardReference } from '@/types'

interface KnowledgeCardProps {
  data: KnowledgeCardData
}

export function KnowledgeCard({ data }: KnowledgeCardProps) {
  const [activeTab, setActiveTab] = useState<'cases' | 'standards' | 'datasheet'>('cases')

  return (
    <div className="agent-card border-purple-500/30">
      {/* Header */}
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 rounded-lg bg-purple-100 dark:bg-purple-900 flex items-center justify-center">
            <BookOpen className="w-4 h-4 text-purple-600 dark:text-purple-400" />
          </div>
          <div>
            <h3 className="text-sm font-semibold">知识检索 · 检索结果</h3>
            <p className="text-xs text-muted-foreground">
              找到 {(data.relatedCases?.length || 0)} 个案例 · {(data.standards?.length || 0)} 条标准
            </p>
          </div>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex gap-1 mb-3 border-b border-border pb-2">
        <TabBtn active={activeTab === 'cases'} onClick={() => setActiveTab('cases')} count={data.relatedCases?.length}>
          历史案例
        </TabBtn>
        <TabBtn active={activeTab === 'standards'} onClick={() => setActiveTab('standards')} count={data.standards?.length}>
          标准条款
        </TabBtn>
        <TabBtn active={activeTab === 'datasheet'} onClick={() => setActiveTab('datasheet')}>
          规格书参数
        </TabBtn>
      </div>

      {/* Content */}
      <div className="max-h-[400px] overflow-y-auto">
        {activeTab === 'cases' && <CasesTab cases={data.relatedCases || []} />}
        {activeTab === 'standards' && <StandardsTab standards={data.standards || []} />}
        {activeTab === 'datasheet' && <DatasheetTab params={data.datasheetParams} />}
      </div>
    </div>
  )
}

// ---- Cases Tab ----
function CasesTab({ cases }: { cases: KnowledgeCase[] }) {
  if (cases.length === 0) {
    return <EmptyState text="未找到相关历史案例" icon={<Search className="w-8 h-8" />} />
  }

  return (
    <div className="space-y-3">
      {cases.map((c) => (
        <div key={c.id} className="p-3 rounded-lg border border-border hover:border-primary/30 hover:bg-muted/30 transition-colors cursor-pointer group">
          <div className="flex items-start justify-between mb-2">
            <div className="flex-1">
              <h4 className="text-sm font-medium group-hover:text-primary transition-colors">{c.title}</h4>
              <div className="flex items-center gap-3 mt-1 text-xs text-muted-foreground">
                <span className="flex items-center gap-1">
                  <Calendar className="w-3 h-3" /> {c.date}
                </span>
                <span>相关度: {c.relevanceScore}%</span>
              </div>
            </div>
            <ExternalLink className="w-3.5 h-3.5 text-muted-foreground opacity-0 group-hover:opacity-100 transition-opacity" />
          </div>
          <p className="text-xs text-muted-foreground mb-2">{c.summary}</p>
          <div className="flex items-center gap-1 flex-wrap">
            {c.tags.map((tag, i) => (
              <span key={i} className="px-1.5 py-0.5 rounded text-[10px] bg-muted text-muted-foreground">
                {tag}
              </span>
            ))}
          </div>
          {c.resolution && (
            <div className="mt-2 p-2 rounded bg-success/5 border border-success/20">
              <span className="text-xs font-medium text-success">解决方案: </span>
              <span className="text-xs">{c.resolution}</span>
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

// ---- Standards Tab ----
function StandardsTab({ standards }: { standards: StandardReference[] }) {
  if (standards.length === 0) {
    return <EmptyState text="未找到相关标准条款" icon={<BookOpen className="w-8 h-8" />} />
  }

  return (
    <div className="space-y-3">
      {standards.map((std, idx) => (
        <div key={idx} className="p-3 rounded-lg border border-border">
          <div className="flex items-center gap-2 mb-2">
            <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-primary/10 text-primary font-mono">
              {std.standardId}
            </span>
            <span className="text-xs text-muted-foreground">{std.clause}</span>
          </div>
          <h4 className="text-sm font-medium mb-1">{std.title}</h4>
          <p className="text-xs text-muted-foreground mb-2">{std.content}</p>
          <div className="text-[11px] text-primary/70 bg-primary/5 rounded px-2 py-1">
            💡 适用性: {std.applicability}
          </div>
        </div>
      ))}
    </div>
  )
}

// ---- Datasheet Tab ----
function DatasheetTab({ params }: { params?: Record<string, string> }) {
  if (!params || Object.keys(params).length === 0) {
    return <EmptyState text="请上传规格书PDF以提取参数" icon={<FileText className="w-8 h-8" />} />
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border">
            <th className="text-left py-2 px-3 font-medium text-muted-foreground">参数</th>
            <th className="text-left py-2 px-3 font-medium text-muted-foreground">数值</th>
          </tr>
        </thead>
        <tbody>
          {Object.entries(params).map(([key, value], idx) => (
            <tr key={idx} className="border-b border-border/50 hover:bg-muted/30">
              <td className="py-2 px-3 font-medium">{key}</td>
              <td className="py-2 px-3 font-mono text-xs">{value}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// ---- Shared ----
function TabBtn({ active, onClick, count, children }: {
  active: boolean; onClick: () => void; count?: number; children: React.ReactNode
}) {
  return (
    <button
      onClick={onClick}
      className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors flex items-center gap-1.5 ${
        active ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:text-foreground hover:bg-muted'
      }`}
    >
      {children}
      {count != null && count > 0 && (
        <span className={`px-1.5 py-0 rounded-full text-[10px] ${
          active ? 'bg-primary text-primary-foreground' : 'bg-muted-foreground/20'
        }`}>{count}</span>
      )}
    </button>
  )
}

function EmptyState({ text, icon }: { text: string; icon: React.ReactNode }) {
  return (
    <div className="text-center py-8 text-sm text-muted-foreground">
      <div className="flex justify-center mb-2 opacity-30">{icon}</div>
      {text}
    </div>
  )
}
