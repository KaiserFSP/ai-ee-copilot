import { Cpu } from 'lucide-react'
import type { AgentType } from '@/types'

interface ThinkingIndicatorProps {
  agentType?: AgentType | null
  message?: string
}

const THINKING_MESSAGES: Record<string, string> = {
  orchestrator: '正在分析您的需求，规划任务...',
  bom: '正在核对BOM与CDF数据，搜索替代料...',
  pcb: '正在扫描PCB布局，检测EMC风险点...',
  test: '正在分析测试数据，判读异常项...',
  knowledge: '正在检索相关案例与标准条款...',
  default: 'AI正在思考中...',
}

export function ThinkingIndicator({ agentType, message }: ThinkingIndicatorProps) {
  const displayMessage = message
    || (agentType ? THINKING_MESSAGES[agentType] || THINKING_MESSAGES.default : THINKING_MESSAGES.default)

  return (
    <div className="flex gap-3 animate-fade-in">
      {/* Animated Avatar */}
      <div className="w-8 h-8 rounded-lg bg-primary/10 flex items-center justify-center shrink-0 mt-0.5 animate-thinking">
        <Cpu className="w-4 h-4 text-primary" />
      </div>

      {/* Thinking bubble */}
      <div className="max-w-[75%]">
        <div className="rounded-2xl px-4 py-3 bg-card border border-border shadow-sm">
          <div className="flex items-center gap-2">
            <span className="text-sm text-muted-foreground">{displayMessage}</span>
            <div className="flex items-center gap-1">
              <span className="thinking-dot w-1.5 h-1.5 bg-primary rounded-full inline-block" />
              <span className="thinking-dot w-1.5 h-1.5 bg-primary rounded-full inline-block" />
              <span className="thinking-dot w-1.5 h-1.5 bg-primary rounded-full inline-block" />
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
