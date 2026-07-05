/**
 * Test Analyst Agent Card — test results, anomaly analysis, 5W2H report.
 */
import { useState } from 'react'
import {
  CheckCircle, XCircle, AlertTriangle, FileText,
  Download, TrendingUp, TrendingDown, Activity
} from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import type { TestCardData, TestItem, TestAnomaly } from '@/types'

interface TestCardProps {
  data: TestCardData
}

export function TestCard({ data }: TestCardProps) {
  const [activeTab, setActiveTab] = useState<'summary' | 'anomalies' | 'report'>('summary')

  return (
    <div className="agent-card border-blue-500/30">
      {/* Header */}
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 rounded-lg bg-blue-100 dark:bg-blue-900 flex items-center justify-center">
            <Activity className="w-4 h-4 text-blue-600 dark:text-blue-400" />
          </div>
          <div>
            <h3 className="text-sm font-semibold">测试分析师 · 分析结果</h3>
            {data.passFailSummary && (
              <p className="text-xs text-muted-foreground">
                通过率: {data.passFailSummary.passRate.toFixed(1)}% · 异常: {data.anomalies?.length || 0}项
              </p>
            )}
          </div>
        </div>
        <button className="p-1.5 rounded-md hover:bg-muted transition-colors" title="导出报告">
          <Download className="w-3.5 h-3.5 text-muted-foreground" />
        </button>
      </div>

      {/* Tabs */}
      <div className="flex gap-1 mb-3 border-b border-border pb-2">
        <TabBtn active={activeTab === 'summary'} onClick={() => setActiveTab('summary')}>
          📊 测试汇总
        </TabBtn>
        <TabBtn active={activeTab === 'anomalies'} onClick={() => setActiveTab('anomalies')} count={data.anomalies?.length}>
          ⚠️ 异常分析
        </TabBtn>
        <TabBtn active={activeTab === 'report'} onClick={() => setActiveTab('report')}>
          📝 报告草稿
        </TabBtn>
      </div>

      {/* Content */}
      <div className="max-h-[500px] overflow-y-auto">
        {activeTab === 'summary' && <SummaryTab summary={data.passFailSummary} />}
        {activeTab === 'anomalies' && <AnomaliesTab anomalies={data.anomalies || []} />}
        {activeTab === 'report' && <ReportTab markdown={data.reportDraftMarkdown} />}
      </div>
    </div>
  )
}

// ---- Summary Tab ----
function SummaryTab({ summary }: { summary?: TestCardData['passFailSummary'] }) {
  if (!summary) {
    return <EmptyState text="暂无测试汇总数据" />
  }

  return (
    <div className="space-y-4">
      {/* Stats Cards */}
      <div className="grid grid-cols-4 gap-3">
        <StatCard label="总测试项" value={summary.totalTests} color="default" />
        <StatCard label="通过" value={summary.passed} color="success" />
        <StatCard label="失败" value={summary.failed} color="danger" />
        <StatCard label="跳过" value={summary.skipped} color="muted" />
      </div>

      {/* Pass Rate Bar */}
      <div className="relative h-3 rounded-full bg-muted overflow-hidden">
        <div
          className="absolute left-0 top-0 h-full bg-success rounded-full transition-all duration-500"
          style={{ width: `${summary.passRate}%` }}
        />
        <div className="absolute inset-0 flex items-center justify-center">
          <span className="text-[10px] font-bold text-foreground drop-shadow-sm">
            {summary.passRate.toFixed(1)}%
          </span>
        </div>
      </div>

      {/* Items Table */}
      {summary.items && summary.items.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border">
                <th className="text-left py-2 px-2 font-medium text-muted-foreground">测试项</th>
                <th className="text-left py-2 px-2 font-medium text-muted-foreground">结果</th>
                <th className="text-left py-2 px-2 font-medium text-muted-foreground">实测值</th>
                <th className="text-left py-2 px-2 font-medium text-muted-foreground">规格范围</th>
              </tr>
            </thead>
            <tbody>
              {summary.items.map((item, idx) => (
                <tr key={idx} className="border-b border-border/50 hover:bg-muted/30">
                  <td className="py-2 px-2">{item.name}</td>
                  <td className="py-2 px-2">
                    <TestResultIcon result={item.result} />
                  </td>
                  <td className="py-2 px-2 font-mono text-xs">{item.measuredValue}</td>
                  <td className="py-2 px-2 text-xs text-muted-foreground">{item.specRange}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function StatCard({ label, value, color }: { label: string; value: number; color: 'default' | 'success' | 'danger' | 'muted' }) {
  const colors = {
    default: 'bg-card border-border',
    success: 'bg-success/10 border-success/30 text-success',
    danger: 'bg-danger/10 border-danger/30 text-danger',
    muted: 'bg-muted border-border text-muted-foreground',
  }
  return (
    <div className={`p-2.5 rounded-lg border text-center ${colors[color]}`}>
      <div className="text-lg font-bold">{value}</div>
      <div className="text-xs">{label}</div>
    </div>
  )
}

function TestResultIcon({ result }: { result: TestItem['result'] }) {
  switch (result) {
    case 'pass':
      return <CheckCircle className="w-4 h-4 text-success inline" />
    case 'fail':
      return <XCircle className="w-4 h-4 text-danger inline" />
    case 'skip':
      return <span className="text-xs text-muted-foreground">—</span>
  }
}

// ---- Anomalies Tab ----
function AnomaliesTab({ anomalies }: { anomalies: TestAnomaly[] }) {
  if (anomalies.length === 0) {
    return <EmptyState text="未发现异常项" />
  }

  return (
    <div className="space-y-3">
      {anomalies.map((anomaly) => (
        <div key={anomaly.id} className={`p-3 rounded-lg border ${
          anomaly.severity === 'critical'
            ? 'border-l-4 border-l-danger bg-danger/5'
            : anomaly.severity === 'warning'
              ? 'border-l-4 border-l-warning bg-warning/5'
              : 'border-l-4 border-l-blue-500 bg-blue-50/50'
        }`}>
          <div className="flex items-center gap-2 mb-2">
            <AlertTriangle className={`w-4 h-4 ${
              anomaly.severity === 'critical' ? 'text-danger' : 'text-warning'
            }`} />
            <span className="text-sm font-medium">{anomaly.phenomenon}</span>
          </div>

          {/* Waveform Image */}
          {anomaly.relatedWaveformBase64 && (
            <div className="mb-3 p-2 bg-black/5 dark:bg-white/5 rounded-lg">
              <img
                src={`data:image/png;base64,${anomaly.relatedWaveformBase64}`}
                alt="异常波形"
                className="max-w-full rounded"
              />
            </div>
          )}

          {/* Possible Causes */}
          {anomaly.possibleCauses && anomaly.possibleCauses.length > 0 && (
            <div className="mb-2">
              <span className="text-xs font-medium text-muted-foreground">可能原因:</span>
              <ul className="mt-1 space-y-1">
                {anomaly.possibleCauses.map((cause, i) => (
                  <li key={i} className="text-xs flex items-start gap-1.5">
                    <span className="text-muted-foreground">{i + 1}.</span>
                    {cause}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Suggested Actions */}
          {anomaly.suggestedActions && anomaly.suggestedActions.length > 0 && (
            <div>
              <span className="text-xs font-medium text-primary">建议措施:</span>
              <ul className="mt-1 space-y-1">
                {anomaly.suggestedActions.map((action, i) => (
                  <li key={i} className="text-xs flex items-start gap-1.5">
                    <span className="text-primary">→</span>
                    {action}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

// ---- Report Tab ----
function ReportTab({ markdown }: { markdown?: string }) {
  if (!markdown) {
    return <EmptyState text="报告草稿生成中..." />
  }

  return (
    <div className="markdown-content text-sm p-3 bg-muted/20 rounded-lg">
      <ReactMarkdown>{markdown}</ReactMarkdown>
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

function EmptyState({ text }: { text: string }) {
  return (
    <div className="text-center py-8 text-sm text-muted-foreground">
      <FileText className="w-8 h-8 mx-auto mb-2 opacity-30" />
      {text}
    </div>
  )
}
