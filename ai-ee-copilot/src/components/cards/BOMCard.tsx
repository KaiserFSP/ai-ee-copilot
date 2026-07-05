/**
 * BOM Manager Agent Card — displays BOM-CDF comparison results.
 */
import { useState } from 'react'
import {
  AlertTriangle, CheckCircle, Info, TrendingDown,
  ChevronDown, ChevronUp, ExternalLink, Copy, Download
} from 'lucide-react'
import type { BOMCardData, BOMCdfDiffItem, AlternativeRecommendation, CostAnalysis, RiskItem } from '@/types'

interface BOMCardProps {
  data: BOMCardData
  onExport?: () => void
}

export function BOMCard({ data, onExport }: BOMCardProps) {
  const [activeTab, setActiveTab] = useState<'diff' | 'alternatives' | 'cost' | 'risks'>('diff')
  const hasDiff = data.bomCdfDiff && data.bomCdfDiff.length > 0
  const hasAlternatives = data.alternatives && data.alternatives.length > 0
  const hasCost = data.costAnalysis != null
  const hasRisks = data.riskItems && data.riskItems.length > 0

  return (
    <div className="agent-card border-primary/30">
      {/* Header */}
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 rounded-lg bg-emerald-100 dark:bg-emerald-900 flex items-center justify-center">
            <CheckCircle className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
          </div>
          <div>
            <h3 className="text-sm font-semibold">BOM管家 · 分析结果</h3>
            <p className="text-xs text-muted-foreground">
              {hasDiff ? `发现 ${data.bomCdfDiff!.length} 个不一致项` : 'BOM-CDF一致性检查完成'}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-1">
          <button
            onClick={onExport}
            className="p-1.5 rounded-md hover:bg-muted transition-colors"
            title="导出报告"
          >
            <Download className="w-3.5 h-3.5 text-muted-foreground" />
          </button>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex gap-1 mb-3 border-b border-border pb-2">
        <TabBtn active={activeTab === 'diff'} onClick={() => setActiveTab('diff')} count={data.bomCdfDiff?.length}>
          一致性检查
        </TabBtn>
        <TabBtn active={activeTab === 'alternatives'} onClick={() => setActiveTab('alternatives')} count={data.alternatives?.length}>
          替代料推荐
        </TabBtn>
        <TabBtn active={activeTab === 'cost'} onClick={() => setActiveTab('cost')}>
          成本分析
        </TabBtn>
        <TabBtn active={activeTab === 'risks'} onClick={() => setActiveTab('risks')} count={data.riskItems?.length}>
          风险提示
        </TabBtn>
      </div>

      {/* Tab Content */}
      <div className="max-h-[500px] overflow-y-auto">
        {activeTab === 'diff' && <DiffTabContent items={data.bomCdfDiff || []} />}
        {activeTab === 'alternatives' && <AlternativesTabContent items={data.alternatives || []} />}
        {activeTab === 'cost' && <CostTabContent analysis={data.costAnalysis!} />}
        {activeTab === 'risks' && <RisksTabContent items={data.riskItems || []} />}
      </div>
    </div>
  )
}

// ---- Tab Button ----
function TabBtn({
  active, onClick, count, children,
}: {
  active: boolean; onClick: () => void; count?: number; children: React.ReactNode
}) {
  return (
    <button
      onClick={onClick}
      className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors flex items-center gap-1.5 ${
        active
          ? 'bg-primary/10 text-primary'
          : 'text-muted-foreground hover:text-foreground hover:bg-muted'
      }`}
    >
      {children}
      {count != null && count > 0 && (
        <span className={`px-1.5 py-0 rounded-full text-[10px] ${
          active ? 'bg-primary text-primary-foreground' : 'bg-muted-foreground/20'
        }`}>
          {count}
        </span>
      )}
    </button>
  )
}

// ---- Difference Tab ----
function DiffTabContent({ items }: { items: BOMCdfDiffItem[] }) {
  if (items.length === 0) {
    return (
      <div className="text-center py-8 text-sm text-muted-foreground">
        <CheckCircle className="w-8 h-8 mx-auto mb-2 text-success" />
        BOM与CDF完全一致，无需处理
      </div>
    )
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border">
            <th className="text-left py-2 px-2 font-medium text-muted-foreground">位置</th>
            <th className="text-left py-2 px-2 font-medium text-muted-foreground">物料编码</th>
            <th className="text-left py-2 px-2 font-medium text-muted-foreground">BOM值</th>
            <th className="text-left py-2 px-2 font-medium text-muted-foreground">CDF值</th>
            <th className="text-left py-2 px-2 font-medium text-muted-foreground">状态</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item, idx) => (
            <tr key={idx} className="border-b border-border/50 hover:bg-muted/30 transition-colors">
              <td className="py-2 px-2 font-mono text-xs">{item.position}</td>
              <td className="py-2 px-2 font-mono text-xs">{item.partNumber}</td>
              <td className="py-2 px-2">{item.bomValue}</td>
              <td className={`py-2 px-2 ${item.cdfValue === '缺失' ? 'text-danger' : ''}`}>
                {item.cdfValue}
              </td>
              <td className="py-2 px-2">
                <SeverityBadge severity={item.severity} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// ---- Alternatives Tab ----
function AlternativesTabContent({ items }: { items: AlternativeRecommendation[] }) {
  const [expandedIdx, setExpandedIdx] = useState<number | null>(null)

  if (items.length === 0) {
    return (
      <div className="text-center py-8 text-sm text-muted-foreground">
        未找到替代料推荐，可尝试扩大搜索参数
      </div>
    )
  }

  return (
    <div className="space-y-2">
      {items.map((item, idx) => (
        <div key={idx} className="border border-border rounded-lg overflow-hidden">
          <button
            onClick={() => setExpandedIdx(expandedIdx === idx ? null : idx)}
            className="w-full flex items-center justify-between px-3 py-2.5 hover:bg-muted/30 transition-colors text-left"
          >
            <div className="flex items-center gap-3 min-w-0">
              <div className="text-sm font-medium truncate">{item.originalPart}</div>
              <div className="text-xs text-muted-foreground">→</div>
              <div className="text-sm font-medium text-emerald-600 dark:text-emerald-400 truncate">
                {item.alternativePart}
              </div>
            </div>
            <div className="flex items-center gap-3 shrink-0">
              <span className="text-xs text-success font-medium">{item.priceDiff}</span>
              <span className="text-xs bg-emerald-100 dark:bg-emerald-900 text-emerald-700 dark:text-emerald-300 px-1.5 py-0.5 rounded-full">
                兼容性 {item.compatibilityScore}%
              </span>
              {expandedIdx === idx ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
            </div>
          </button>
          {expandedIdx === idx && (
            <div className="px-3 pb-3 pt-1 border-t border-border bg-muted/20">
              <div className="grid grid-cols-3 gap-3 text-xs">
                <div>
                  <span className="text-muted-foreground">制造商:</span>{' '}
                  <span className="font-medium">{item.manufacturer}</span>
                </div>
                <div>
                  <span className="text-muted-foreground">价格:</span>{' '}
                  <span className="font-medium">¥{item.price}</span>
                </div>
                <div>
                  <span className="text-muted-foreground">交期:</span>{' '}
                  <span className="font-medium">{item.leadTime}</span>
                </div>
              </div>
              {item.notes && (
                <p className="text-xs text-muted-foreground mt-2">{item.notes}</p>
              )}
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

// ---- Cost Tab ----
function CostTabContent({ analysis }: { analysis: CostAnalysis }) {
  if (!analysis) {
    return <div className="text-center py-8 text-sm text-muted-foreground">成本分析数据不可用</div>
  }

  const isOverBudget = analysis.costDiff > 0

  return (
    <div className="space-y-4">
      {/* Summary */}
      <div className="grid grid-cols-3 gap-3">
        <div className="p-3 rounded-lg bg-muted/50 text-center">
          <div className="text-xs text-muted-foreground">当前成本</div>
          <div className="text-lg font-bold">¥{analysis.totalCost.toFixed(2)}</div>
        </div>
        <div className="p-3 rounded-lg bg-muted/50 text-center">
          <div className="text-xs text-muted-foreground">目标成本</div>
          <div className="text-lg font-bold">¥{analysis.targetCost.toFixed(2)}</div>
        </div>
        <div className={`p-3 rounded-lg text-center ${isOverBudget ? 'bg-danger/10' : 'bg-success/10'}`}>
          <div className="text-xs text-muted-foreground">偏差</div>
          <div className={`text-lg font-bold ${isOverBudget ? 'text-danger' : 'text-success'}`}>
            {analysis.costDiffPercent}
          </div>
        </div>
      </div>

      {/* Top N Expensive Items */}
      {analysis.topExpensiveItems && analysis.topExpensiveItems.length > 0 && (
        <div>
          <h4 className="text-xs font-semibold text-muted-foreground mb-2">成本占比 TOP5</h4>
          <div className="space-y-1">
            {analysis.topExpensiveItems.map((item, idx) => (
              <div key={idx} className="flex items-center justify-between text-sm px-3 py-1.5 rounded bg-muted/30">
                <div className="flex items-center gap-3">
                  <span className="text-xs text-muted-foreground w-4">{idx + 1}</span>
                  <span className="font-mono text-xs">{item.partNumber}</span>
                  <span className="text-xs text-muted-foreground">{item.name}</span>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-xs text-muted-foreground">{item.percentOfTotal}%</span>
                  <span className="font-medium">¥{item.totalPrice.toFixed(2)}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Saving Suggestions */}
      {analysis.savingSuggestions && analysis.savingSuggestions.length > 0 && (
        <div>
          <h4 className="text-xs font-semibold text-muted-foreground mb-2 flex items-center gap-1">
            <TrendingDown className="w-3 h-3" />
            降本建议
          </h4>
          <div className="space-y-2">
            {analysis.savingSuggestions.map((sug, idx) => (
              <div key={idx} className="flex items-start gap-2 p-2 rounded bg-muted/30 text-sm">
                <DifficultyBadge difficulty={sug.difficulty} />
                <div className="flex-1">
                  <p>{sug.description}</p>
                  <p className="text-xs text-success mt-0.5">预计节省: ¥{sug.estimatedSaving.toFixed(2)}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

// ---- Risks Tab ----
function RisksTabContent({ items }: { items: RiskItem[] }) {
  if (items.length === 0) {
    return (
      <div className="text-center py-8 text-sm text-muted-foreground">
        <CheckCircle className="w-8 h-8 mx-auto mb-2 text-success" />
        未检测到物料风险
      </div>
    )
  }

  return (
    <div className="space-y-2">
      {items.map((item, idx) => (
        <div key={idx} className="flex items-start gap-3 p-3 rounded-lg bg-muted/30">
          <div className={`mt-0.5 ${
            item.severity === 'critical' ? 'text-danger' : 'text-warning'
          }`}>
            <AlertTriangle className="w-4 h-4" />
          </div>
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 mb-1">
              <span className="font-mono text-sm font-medium">{item.partNumber}</span>
              <span className="text-sm">{item.name}</span>
              <SeverityBadge severity={item.severity} />
            </div>
            <p className="text-xs text-muted-foreground">{item.description}</p>
            {item.mitigation && (
              <p className="text-xs text-primary mt-1">💡 {item.mitigation}</p>
            )}
          </div>
        </div>
      ))}
    </div>
  )
}

// ---- Shared Components ----
function SeverityBadge({ severity }: { severity: 'critical' | 'warning' | 'info' }) {
  const config = {
    critical: { label: '严重', cls: 'status-badge-fail' },
    warning: { label: '警告', cls: 'status-badge-warning' },
    info: { label: '提示', cls: 'status-badge-info' },
  }
  const { label, cls } = config[severity]
  return <span className={`status-badge ${cls}`}>{label}</span>
}

function DifficultyBadge({ difficulty }: { difficulty: 'easy' | 'medium' | 'hard' }) {
  const config = {
    easy: { label: '易', cls: 'bg-green-100 text-green-700' },
    medium: { label: '中', cls: 'bg-yellow-100 text-yellow-700' },
    hard: { label: '难', cls: 'bg-red-100 text-red-700' },
  }
  const { label, cls } = config[difficulty]
  return <span className={`text-[10px] px-1.5 py-0.5 rounded-full font-medium ${cls}`}>{label}</span>
}
