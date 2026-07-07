import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { User, Cpu, AlertCircle, FileText } from 'lucide-react'
import type { Message, MessageContent, AgentType } from '@/types'
import { BOMCard, PCBCard, TestCard, KnowledgeCard, ReportCard } from '@/components/cards'

interface MessageBubbleProps {
  message: Message
  isStreaming?: boolean
}

const AGENT_LABELS: Record<AgentType, string> = {
  orchestrator: '调度中心',
  bom: 'BOM管家',
  pcb: 'PCB审查',
  test: '测试分析',
  knowledge: '知识检索',
  jlc: '嘉立创EDA',
}

const AGENT_COLORS: Record<AgentType, string> = {
  orchestrator: 'text-indigo-500 bg-indigo-50 dark:bg-indigo-950',
  bom: 'text-emerald-500 bg-emerald-50 dark:bg-emerald-950',
  pcb: 'text-amber-500 bg-amber-50 dark:bg-amber-950',
  test: 'text-blue-500 bg-blue-50 dark:bg-blue-950',
  knowledge: 'text-purple-500 bg-purple-50 dark:bg-purple-950',
  jlc: 'text-cyan-500 bg-cyan-50 dark:bg-cyan-950',
}

export function MessageBubble({ message, isStreaming }: MessageBubbleProps) {
  const isUser = message.role === 'user'
  const isSystem = message.role === 'system'
  const agentType = message.agentType as AgentType | undefined

  if (isSystem) return null // Don't render system messages

  return (
    <div
      className={`flex gap-3 animate-slide-up ${
        isUser ? 'justify-end' : 'justify-start'
      }`}
    >
      {/* Avatar */}
      {!isUser && (
        <div
          className={`w-8 h-8 rounded-lg flex items-center justify-center shrink-0 mt-0.5 ${
            agentType ? AGENT_COLORS[agentType] : 'bg-primary/10 text-primary'
          }`}
        >
          <Cpu className="w-4 h-4" />
        </div>
      )}

      {/* Content */}
      <div className={`max-w-[75%] ${isUser ? 'order-first' : ''}`}>
        {/* Agent Label */}
        {!isUser && agentType && (
          <div className="flex items-center gap-2 mb-1">
            <span
              className={`text-xs font-medium px-2 py-0.5 rounded-full ${
                AGENT_COLORS[agentType]
              }`}
            >
              {AGENT_LABELS[agentType]}
            </span>
            {isStreaming && (
              <span className="text-xs text-muted-foreground animate-pulse">
                生成中...
              </span>
            )}
          </div>
        )}

        {/* Message Body */}
        <div
          className={`rounded-2xl px-4 py-3 ${
            isUser
              ? 'bg-primary text-primary-foreground'
              : 'bg-card border border-border shadow-sm'
          }`}
        >
          {message.content.map((content, idx) => (
            <MessageContentRenderer key={idx} content={content} />
          ))}
        </div>
      </div>

      {/* User Avatar */}
      {isUser && (
        <div className="w-8 h-8 rounded-lg bg-primary flex items-center justify-center shrink-0 mt-0.5">
          <User className="w-4 h-4 text-primary-foreground" />
        </div>
      )}
    </div>
  )
}

function MessageContentRenderer({ content }: { content: MessageContent }) {
  switch (content.type) {
    case 'text':
      return (
        <div className="markdown-content text-sm">
          <ReactMarkdown
            remarkPlugins={[remarkGfm]}
            components={{
              table: ({ children, ...props }) => (
                <div className="table-wrapper">
                  <table {...props}>{children}</table>
                </div>
              ),
            }}
          >
            {content.text || ''}
          </ReactMarkdown>
        </div>
      )

    case 'file-attachment':
      return (
        <div className="flex items-center gap-2 px-3 py-2 rounded-lg bg-muted/50 text-sm">
          <FileText className="w-4 h-4 text-primary shrink-0" />
          <span className="truncate">{content.file?.filename}</span>
          {content.file && (
            <span className="text-xs text-muted-foreground shrink-0">
              {formatFileSize(content.file.fileSize)}
            </span>
          )}
        </div>
      )

    case 'agent-card-bom':
      return content.card?.data ? (
        <BOMCard data={content.card.data as any} />
      ) : null

    case 'agent-card-pcb':
      return content.card?.data ? (
        <PCBCard data={content.card.data as any} />
      ) : null

    case 'agent-card-test':
      return content.card?.data ? (
        <TestCard data={content.card.data as any} />
      ) : null

    case 'agent-card-knowledge':
      return content.card?.data ? (
        <KnowledgeCard data={content.card.data as any} />
      ) : null

    case 'agent-card-report':
      return content.card?.data ? (
        <ReportCard
          data={content.card.data as any}
          onExport={(format) => console.log('Export:', format)}
        />
      ) : null

    case 'error-card':
      return (
        <div className="flex items-start gap-2 text-sm text-danger">
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <div>{content.text || '处理出错，请重试'}</div>
        </div>
      )

    default:
      return <div className="text-sm text-muted-foreground">{content.text}</div>
  }
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes}B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)}KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)}MB`
}
