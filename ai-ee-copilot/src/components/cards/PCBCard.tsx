/**
 * PCB Reviewer Agent Card — EMC risk heatmap with annotated image viewer.
 */
import { useState, useRef, useCallback } from 'react'
import {
  Zap, AlertTriangle, Lightbulb, Maximize2, Minimize2,
  ZoomIn, ZoomOut, RotateCcw, Eye, EyeOff, ChevronDown, ChevronUp, Move
} from 'lucide-react'
import type { PCBCardData, EMCRisk, RoutingViolation, OptimizationTip } from '@/types'

interface PCBCardProps {
  data: PCBCardData
}

export function PCBCard({ data }: PCBCardProps) {
  const [activeTab, setActiveTab] = useState<'emc' | 'routing' | 'tips'>('emc')
  const [expandedImage, setExpandedImage] = useState(false)
  const [showAnnotations, setShowAnnotations] = useState(true)
  const [hoveredRisk, setHoveredRisk] = useState<string | null>(null)

  const totalIssues = (data.emcRisks?.length || 0) + (data.routingViolations?.length || 0)

  return (
    <div className="agent-card border-amber-500/30">
      {/* Header */}
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 rounded-lg bg-amber-100 dark:bg-amber-900 flex items-center justify-center">
            <Zap className="w-4 h-4 text-amber-600 dark:text-amber-400" />
          </div>
          <div>
            <h3 className="text-sm font-semibold">PCB审查 · 分析结果</h3>
            <p className="text-xs text-muted-foreground">
              发现 {totalIssues} 个问题点 · {data.optimizationTips?.length || 0} 条优化建议
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span className={`status-badge ${totalIssues > 0 ? 'status-badge-fail' : 'status-badge-pass'}`}>
            {totalIssues > 0 ? '需整改' : '通过'}
          </span>
        </div>
      </div>

      {/* Annotated Image */}
      {data.annotatedImageBase64 && (
        <div className={`relative mb-4 ${expandedImage ? 'fixed inset-4 z-50 bg-black/90 rounded-xl p-4 flex items-center justify-center' : ''}`}>
          <div className="relative inline-block">
            <PCBImageViewer
              imageBase64={data.annotatedImageBase64}
              risks={data.emcRisks || []}
              violations={data.routingViolations || []}
              showAnnotations={showAnnotations}
              hoveredRisk={hoveredRisk}
              onHoverRisk={setHoveredRisk}
              expanded={expandedImage}
            />
          </div>

          {/* Image Controls */}
          <div className="absolute top-2 right-2 flex items-center gap-1 bg-card/90 backdrop-blur rounded-lg p-1">
            <button
              onClick={() => setShowAnnotations(!showAnnotations)}
              className={`p-1.5 rounded-md transition-colors ${showAnnotations ? 'bg-primary/10 text-primary' : 'hover:bg-muted'}`}
              title="切换标注"
            >
              {showAnnotations ? <Eye className="w-3.5 h-3.5" /> : <EyeOff className="w-3.5 h-3.5" />}
            </button>
            <button
              onClick={() => setExpandedImage(!expandedImage)}
              className="p-1.5 rounded-md hover:bg-muted transition-colors"
              title="全屏"
            >
              {expandedImage ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
            </button>
          </div>
        </div>
      )}

      {/* Tabs */}
      <div className="flex gap-1 mb-3 border-b border-border pb-2">
        <TabBtn active={activeTab === 'emc'} onClick={() => setActiveTab('emc')} count={data.emcRisks?.length} icon={<Zap className="w-3 h-3" />}>
          EMC风险
        </TabBtn>
        <TabBtn active={activeTab === 'routing'} onClick={() => setActiveTab('routing')} count={data.routingViolations?.length} icon={<AlertTriangle className="w-3 h-3" />}>
          布线违规
        </TabBtn>
        <TabBtn active={activeTab === 'tips'} onClick={() => setActiveTab('tips')} count={data.optimizationTips?.length} icon={<Lightbulb className="w-3 h-3" />}>
          优化建议
        </TabBtn>
      </div>

      {/* Content */}
      <div className="max-h-[400px] overflow-y-auto">
        {activeTab === 'emc' && <EMCTabContent risks={data.emcRisks || []} onHover={setHoveredRisk} />}
        {activeTab === 'routing' && <RoutingTabContent violations={data.routingViolations || []} onHover={setHoveredRisk} />}
        {activeTab === 'tips' && <TipsTabContent tips={data.optimizationTips || []} />}
      </div>
    </div>
  )
}

// ---- PCB Image Viewer ----
function PCBImageViewer({
  imageBase64, risks, violations, showAnnotations, hoveredRisk, onHoverRisk, expanded,
}: {
  imageBase64: string
  risks: EMCRisk[]
  violations: RoutingViolation[]
  showAnnotations: boolean
  hoveredRisk: string | null
  onHoverRisk: (id: string | null) => void
  expanded: boolean
}) {
  const [scale, setScale] = useState(1)
  const [pan, setPan] = useState({ x: 0, y: 0 })
  const [isPanning, setIsPanning] = useState(false)
  const panStart = useRef({ x: 0, y: 0 })
  const containerRef = useRef<HTMLDivElement>(null)

  const allItems = [...risks.map(r => ({ ...r, type: 'risk' })), ...violations.map(v => ({ ...v, type: 'violation' }))]

  const handleZoomIn = () => setScale(s => Math.min(s + 0.25, 4))
  const handleZoomOut = () => setScale(s => Math.max(s - 0.25, 0.5))
  const handleReset = () => { setScale(1); setPan({ x: 0, y: 0 }) }

  const handleMouseDown = (e: React.MouseEvent) => {
    setIsPanning(true)
    panStart.current = { x: e.clientX - pan.x, y: e.clientY - pan.y }
  }
  const handleMouseMove = (e: React.MouseEvent) => {
    if (isPanning) {
      setPan({ x: e.clientX - panStart.current.x, y: e.clientY - panStart.current.y })
    }
  }
  const handleMouseUp = () => setIsPanning(false)

  return (
    <div className="relative" ref={containerRef}>
      {/* Zoom Controls */}
      <div className="absolute bottom-2 left-2 z-10 flex items-center gap-1 bg-card/90 backdrop-blur rounded-lg p-1">
        <button onClick={handleZoomIn} className="p-1 rounded hover:bg-muted"><ZoomIn className="w-3.5 h-3.5" /></button>
        <span className="text-xs px-1 font-mono">{Math.round(scale * 100)}%</span>
        <button onClick={handleZoomOut} className="p-1 rounded hover:bg-muted"><ZoomOut className="w-3.5 h-3.5" /></button>
        <button onClick={handleReset} className="p-1 rounded hover:bg-muted"><RotateCcw className="w-3.5 h-3.5" /></button>
      </div>

      <div
        className={`overflow-hidden rounded-lg ${isPanning ? 'cursor-grabbing' : 'cursor-grab'}`}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
        onMouseLeave={handleMouseUp}
      >
        <div
          style={{
            transform: `translate(${pan.x}px, ${pan.y}px) scale(${scale})`,
            transformOrigin: 'center center',
            transition: isPanning ? 'none' : 'transform 0.2s ease',
          }}
          className="relative inline-block"
        >
          <img
            src={`data:image/png;base64,${imageBase64}`}
            alt="PCB布局"
            className="max-w-full rounded"
            draggable={false}
          />

          {/* Annotation Overlays */}
          {showAnnotations && allItems.map((item) => {
            const boundingBox = 'boundingBox' in item ? item.boundingBox : undefined
            if (!boundingBox) return null

            const isHovered = hoveredRisk === item.id
            const isCritical = ('severity' in item && item.severity === 'critical')

            return (
              <div
                key={item.id}
                style={{
                  left: `${boundingBox.x}%`,
                  top: `${boundingBox.y}%`,
                  width: `${boundingBox.w}%`,
                  height: `${boundingBox.h}%`,
                }}
                className={`absolute border-2 rounded cursor-pointer transition-all duration-200 ${
                  isHovered
                    ? 'border-white bg-white/20 scale-105 z-10'
                    : isCritical
                      ? 'border-red-500 bg-red-500/10 animate-pulse'
                      : 'border-amber-500 bg-amber-500/10'
                }`}
                onMouseEnter={() => onHoverRisk(item.id)}
                onMouseLeave={() => onHoverRisk(null)}
              >
                <span className={`absolute -top-5 left-0 text-[10px] px-1.5 py-0.5 rounded whitespace-nowrap ${
                  isCritical ? 'bg-red-500 text-white' : 'bg-amber-500 text-white'
                }`}>
                  {item.id}
                </span>
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}

// ---- EMC Risk Tab ----
function EMCTabContent({ risks, onHover }: { risks: EMCRisk[]; onHover: (id: string | null) => void }) {
  if (risks.length === 0) {
    return <EmptyState icon={<Zap className="w-8 h-8" />} text="未检测到EMC风险点" />
  }

  return (
    <div className="space-y-2">
      {risks.map((risk) => (
        <div
          key={risk.id}
          className={`p-3 rounded-lg border transition-colors cursor-pointer ${
            risk.severity === 'critical'
              ? 'border-l-4 border-l-danger bg-danger/5 hover:bg-danger/10'
              : risk.severity === 'warning'
                ? 'border-l-4 border-l-warning bg-warning/5 hover:bg-warning/10'
                : 'border-l-4 border-l-blue-500 bg-blue-50/50'
          }`}
          onMouseEnter={() => onHover(risk.id)}
          onMouseLeave={() => onHover(null)}
        >
          <div className="flex items-start justify-between">
            <div className="flex-1">
              <div className="flex items-center gap-2 mb-1">
                <span className="text-xs font-mono bg-muted px-1.5 py-0.5 rounded">{risk.id}</span>
                <span className="text-sm font-medium">{risk.riskType}</span>
                <span className="text-xs text-muted-foreground">{risk.location}</span>
              </div>
              <p className="text-xs text-muted-foreground">{risk.description}</p>
            </div>
          </div>
          <div className="mt-2 flex items-start gap-1.5 text-xs bg-primary/5 rounded p-2">
            <Lightbulb className="w-3 h-3 text-primary shrink-0 mt-0.5" />
            <span>{risk.suggestion}</span>
          </div>
        </div>
      ))}
    </div>
  )
}

// ---- Routing Violation Tab ----
function RoutingTabContent({ violations, onHover }: { violations: RoutingViolation[]; onHover: (id: string | null) => void }) {
  if (violations.length === 0) {
    return <EmptyState icon={<CheckCircle className="w-8 h-8" />} text="未检测到布线违规" />
  }

  return (
    <div className="space-y-2">
      {violations.map((v) => (
        <div
          key={v.id}
          className={`p-3 rounded-lg border transition-colors cursor-pointer ${
            v.severity === 'critical'
              ? 'border-l-4 border-l-danger bg-danger/5 hover:bg-danger/10'
              : 'border-l-4 border-l-warning bg-warning/5 hover:bg-warning/10'
          }`}
          onMouseEnter={() => onHover(v.id)}
          onMouseLeave={() => onHover(null)}
        >
          <div className="flex items-center justify-between">
            <div>
              <div className="flex items-center gap-2 mb-1">
                <span className="text-xs font-mono bg-muted px-1.5 py-0.5 rounded">{v.id}</span>
                <span className="text-sm font-medium">{v.rule}</span>
              </div>
              <p className="text-xs text-muted-foreground">
                {v.location} · 实测: {v.measuredValue} · 要求: {v.requiredValue}
                <span className="ml-2 text-muted-foreground/60">({v.standard})</span>
              </p>
            </div>
          </div>
          <div className="mt-2 text-xs bg-primary/5 rounded p-2 flex items-start gap-1.5">
            <Lightbulb className="w-3 h-3 text-primary shrink-0 mt-0.5" />
            {v.suggestion}
          </div>
        </div>
      ))}
    </div>
  )
}

// ---- Tips Tab ----
function TipsTabContent({ tips }: { tips: OptimizationTip[] }) {
  if (tips.length === 0) {
    return <EmptyState icon={<Lightbulb className="w-8 h-8" />} text="暂无优化建议" />
  }

  const priorityOrder = { high: 0, medium: 1, low: 2 }
  const sorted = [...tips].sort((a, b) => priorityOrder[a.priority] - priorityOrder[b.priority])

  return (
    <div className="space-y-2">
      {sorted.map((tip) => (
        <div key={tip.id} className="flex items-start gap-3 p-3 rounded-lg bg-muted/30">
          <div className={`mt-0.5 ${
            tip.priority === 'high' ? 'text-danger' : tip.priority === 'medium' ? 'text-warning' : 'text-muted-foreground'
          }`}>
            <Lightbulb className="w-4 h-4" />
          </div>
          <div className="flex-1">
            <div className="flex items-center gap-2 mb-1">
              <span className="text-xs text-muted-foreground">{tip.category}</span>
              <PriorityBadge priority={tip.priority} />
            </div>
            <p className="text-sm">{tip.description}</p>
          </div>
        </div>
      ))}
    </div>
  )
}

// ---- Shared ----
function TabBtn({ active, onClick, count, icon, children }: {
  active: boolean; onClick: () => void; count?: number; icon?: React.ReactNode; children: React.ReactNode
}) {
  return (
    <button
      onClick={onClick}
      className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors flex items-center gap-1.5 ${
        active ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:text-foreground hover:bg-muted'
      }`}
    >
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

function PriorityBadge({ priority }: { priority: 'high' | 'medium' | 'low' }) {
  const config = {
    high: { label: '高优先', cls: 'bg-red-100 text-red-700 dark:bg-red-900 dark:text-red-200' },
    medium: { label: '中优先', cls: 'bg-yellow-100 text-yellow-700 dark:bg-yellow-900 dark:text-yellow-200' },
    low: { label: '低优先', cls: 'bg-gray-100 text-gray-600 dark:bg-gray-800 dark:text-gray-300' },
  }
  const { label, cls } = config[priority]
  return <span className={`text-[10px] px-1.5 py-0.5 rounded-full font-medium ${cls}`}>{label}</span>
}

function EmptyState({ icon, text }: { icon: React.ReactNode; text: string }) {
  return (
    <div className="text-center py-8 text-sm text-muted-foreground">
      <div className="flex justify-center mb-2 text-success">{icon}</div>
      {text}
    </div>
  )
}

function CheckCircle({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />
      <polyline points="22 4 12 14.01 9 11.01" />
    </svg>
  )
}
