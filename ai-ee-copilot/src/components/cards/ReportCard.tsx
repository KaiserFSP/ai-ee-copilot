/**
 * Report Card — multi-section executive report with action items.
 */
import { useState } from 'react'
import {
  FileText, AlertTriangle, CheckCircle, ArrowRight,
  Download, Printer, Copy, Clock, Flag
} from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import type { ReportCardData, ActionItem, ReportSection, RiskSummary } from '@/types'

interface ReportCardProps {
  data: ReportCardData
  onExport?: (format: 'pdf' | 'word' | 'markdown') => void
  onPrint?: () => void
}

export function ReportCard({ data, onExport, onPrint }: ReportCardProps) {
  const [activeSection, setActiveSection] = useState<string>(
    data.sections?.[0]?.title || 'summary'
  )

  return (
    <div className="agent-card border-primary/30">
      {/* Header */}
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 rounded-lg bg-indigo-100 dark:bg-indigo-900 flex items-center justify-center">
            <FileText className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
          </div>
          <div>
            <h3 className="text-sm font-semibold">综合报告</h3>
            <p className="text-xs text-muted-foreground">
              {data.sections?.length || 0} 个章节 · {data.actionItems?.length || 0} 个行动项
            </p>
          </div>
        </div>
        <div className="flex items-center gap-1">
          <button
            onClick={() => onExport?.('pdf')}
            className="px-2 py-1 text-xs rounded-md hover:bg-muted transition-colors flex items-center gap-1"
          >
            <Download className="w-3 h-3" /> PDF
          </button>
          <button
            onClick={() => onExport?.('word')}
            className="px-2 py-1 text-xs rounded-md hover:bg-muted transition-colors flex items-center gap-1"
          >
            <Copy className="w-3 h-3" /> Word
          </button>
          <button
            onClick={onPrint}
            className="px-2 py-1 text-xs rounded-md hover:bg-muted transition-colors flex items-center gap-1"
          >
            <Printer className="w-3 h-3" /> 打印
          </button>
        </div>
      </div>

      {/* Risk Summary Banner */}
      {data.riskSummary && data.riskSummary.totalRisks > 0 && (
        <RiskBanner summary={data.riskSummary} />
      )}

      {/* Executive Summary */}
      <div className="mb-4 p-4 rounded-lg bg-muted/20 border border-border">
        <div className="markdown-content text-sm">
          <ReactMarkdown>{data.executiveSummary}</ReactMarkdown>
        </div>
      </div>

      {/* Section Navigation */}
      <div className="flex gap-1 mb-3 border-b border-border pb-2 overflow-x-auto">
        <SectionTab
          active={activeSection === 'summary'}
          onClick={() => setActiveSection('summary')}
          icon={<FileText className="w-3 h-3" />}
        >
          执行摘要
        </SectionTab>
        {data.sections?.map((section) => (
          <SectionTab
            key={section.title}
            active={activeSection === section.title}
            onClick={() => setActiveSection(section.title)}
            hasIssues={section.hasIssues}
          >
            {section.title}
          </SectionTab>
        ))}
        <SectionTab
          active={activeSection === 'actions'}
          onClick={() => setActiveSection('actions')}
          icon={<Flag className="w-3 h-3" />}
          count={data.actionItems?.length}
        >
          行动清单
        </SectionTab>
      </div>

      {/* Section Content */}
      <div className="max-h-[450px] overflow-y-auto">
        {activeSection === 'summary' && (
          <div className="markdown-content text-sm">
            <ReactMarkdown>{data.executiveSummary}</ReactMarkdown>
          </div>
        )}

        {activeSection === 'actions' && (
          <ActionItemsList items={data.actionItems || []} />
        )}

        {data.sections?.map((section) =>
          activeSection === section.title ? (
            <div key={section.title} className="markdown-content text-sm">
              <div className="flex items-center gap-2 mb-3 pb-2 border-b border-border">
                <span className={`w-2 h-2 rounded-full ${
                  section.hasIssues ? 'bg-danger' : 'bg-success'
                }`} />
                <span className="text-xs text-muted-foreground">
                  {section.agentType} 分析结果
                </span>
              </div>
              <ReactMarkdown>{section.content}</ReactMarkdown>
            </div>
          ) : null
        )}
      </div>
    </div>
  )
}

// ---- Risk Banner ----
function RiskBanner({ summary }: { summary: RiskSummary }) {
  return (
    <div className="mb-4 p-3 rounded-lg bg-danger/5 border border-danger/20 flex items-center gap-3">
      <AlertTriangle className="w-5 h-5 text-danger shrink-0" />
      <div className="flex-1 min-w-0">
        <div className="text-sm font-medium text-danger">
          发现 {summary.totalRisks} 个风险项
        </div>
        <div className="flex items-center gap-3 mt-0.5 text-xs text-muted-foreground">
          <span className="text-danger font-medium">{summary.criticalCount} 严重</span>
          <span className="text-warning font-medium">{summary.warningCount} 警告</span>
          <span className="text-blue-500 font-medium">{summary.infoCount} 提示</span>
        </div>
      </div>
    </div>
  )
}

// ---- Action Items ----
function ActionItemsList({ items }: { items: ActionItem[] }) {
  if (items.length === 0) {
    return (
      <div className="text-center py-6 text-sm text-muted-foreground">
        <CheckCircle className="w-8 h-8 mx-auto mb-2 text-success" />
        所有检查项已完成，无需额外行动
      </div>
    )
  }

  const sorted = [...items].sort((a, b) => {
    const priorityOrder = { P0: 0, P1: 1, P2: 2, P3: 3 }
    return priorityOrder[a.priority] - priorityOrder[b.priority]
  })

  return (
    <div className="space-y-2">
      {sorted.map((item) => (
        <div
          key={item.id}
          className={`p-3 rounded-lg border flex items-start gap-3 transition-colors hover:bg-muted/30 ${
            item.priority === 'P0'
              ? 'border-l-4 border-l-danger bg-danger/5'
              : item.priority === 'P1'
                ? 'border-l-4 border-l-warning bg-warning/5'
                : 'border-l-4 border-l-muted'
          }`}
        >
          {/* Priority Badge */}
          <span className={`shrink-0 px-1.5 py-0.5 rounded text-[10px] font-bold font-mono ${
            item.priority === 'P0' ? 'bg-danger text-white' :
            item.priority === 'P1' ? 'bg-warning text-white' :
            item.priority === 'P2' ? 'bg-muted-foreground/20 text-muted-foreground' :
            'bg-transparent text-muted-foreground border border-border'
          }`}>
            {item.priority}
          </span>

          <div className="flex-1 min-w-0">
            <p className="text-sm">{item.description}</p>
            <div className="flex items-center gap-3 mt-1 text-xs text-muted-foreground">
              <span>{item.category}</span>
              {item.assignedTo && <span>👤 {item.assignedTo}</span>}
              {item.deadline && (
                <span className="flex items-center gap-1">
                  <Clock className="w-3 h-3" /> {item.deadline}
                </span>
              )}
            </div>
          </div>

          {/* Status */}
          <span className={`status-badge shrink-0 ${
            item.status === 'done' ? 'status-badge-pass' :
            item.status === 'in_progress' ? 'status-badge-warning' :
            'status-badge-info'
          }`}>
            {item.status === 'done' ? '已完成' :
             item.status === 'in_progress' ? '进行中' : '待处理'}
          </span>
        </div>
      ))}
    </div>
  )
}

// ---- Shared ----
function SectionTab({ active, onClick, count, icon, hasIssues, children }: {
  active: boolean; onClick: () => void; count?: number; icon?: React.ReactNode
  hasIssues?: boolean; children: React.ReactNode
}) {
  return (
    <button
      onClick={onClick}
      className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors flex items-center gap-1.5 whitespace-nowrap ${
        active ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:text-foreground hover:bg-muted'
      }`}
    >
      {hasIssues != null && (
        <span className={`w-1.5 h-1.5 rounded-full ${hasIssues ? 'bg-danger' : 'bg-success'}`} />
      )}
      {icon}
      {children}
      {count != null && count > 0 && (
        <span className={`px-1.5 py-0 rounded-full text-[10px] ${
          active ? 'bg-primary text-primary-foreground' : 'bg-muted-foreground/20'
        }`}>{count}</span>
      )}
    </button>
  )
}
