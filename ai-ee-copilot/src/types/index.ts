// ============================================================
// Core Types for AI-EE-Copilot
// ============================================================

// --- Project & Session ---
export interface Project {
  id: string
  name: string
  description: string
  phase: ProjectPhase
  createdAt: string
  updatedAt: string
}

export type ProjectPhase =
  | '方案设计'
  | 'PCB设计'
  | '样机调试'
  | '试产跟进'
  | '量产支持'

export interface Session {
  id: string
  projectId: string | null
  title: string
  createdAt: string
  updatedAt: string
  isPinned: boolean
  messageCount: number
}

// --- Messages ---
export type MessageRole = 'user' | 'assistant' | 'system'

export type MessageType =
  | 'text'
  | 'file-attachment'
  | 'agent-card-bom'
  | 'agent-card-pcb'
  | 'agent-card-test'
  | 'agent-card-knowledge'
  | 'agent-card-report'
  | 'thinking-indicator'
  | 'error-card'

export type AgentType =
  | 'orchestrator'
  | 'bom'
  | 'pcb'
  | 'test'
  | 'knowledge'
  | 'jlc'

export interface MessageContent {
  type: MessageType
  text?: string
  file?: FileAttachment
  card?: AgentCardData
  agentType?: AgentType
  status?: 'pending' | 'streaming' | 'complete' | 'error'
}

export interface Message {
  id: string
  sessionId: string
  role: MessageRole
  content: MessageContent[]
  agentType?: AgentType
  tokensUsed?: number
  createdAt: string
}

export interface FileAttachment {
  id: string
  filename: string
  fileType: 'excel' | 'pdf' | 'image' | 'gerber' | 'text' | 'python' | 'archive' | 'jlc_eda' | 'altium' | 'cad_mechanical' | 'other'
  filePath: string
  fileSize: number
  previewUrl?: string
}

// --- Agent Cards ---
export interface AgentCardData {
  agentType: AgentType
  title: string
  summary?: string
  data: BOMCardData | PCBCardData | TestCardData | KnowledgeCardData | ReportCardData
}

export interface BOMCardData {
  type: 'bom'
  bomCdfDiff?: BOMCdfDiffItem[]
  alternatives?: AlternativeRecommendation[]
  costAnalysis?: CostAnalysis
  riskItems?: RiskItem[]
}

export interface BOMCdfDiffItem {
  position: string        // BOM中的行号/位置
  partNumber: string
  bomValue: string
  cdfValue: string
  field: string           // 不一致的字段名
  severity: 'critical' | 'warning' | 'info'
  suggestion?: string
}

export interface AlternativeRecommendation {
  originalPart: string
  alternativePart: string
  manufacturer: string
  price: number
  priceDiff: string       // e.g. "-15%"
  leadTime: string
  compatibilityScore: number  // 1-100
  notes: string
}

export interface CostAnalysis {
  totalCost: number
  targetCost: number
  costDiff: number
  costDiffPercent: string
  topExpensiveItems: CostItem[]
  savingSuggestions: SavingSuggestion[]
}

export interface CostItem {
  partNumber: string
  name: string
  unitPrice: number
  quantity: number
  totalPrice: number
  percentOfTotal: number
}

export interface SavingSuggestion {
  description: string
  estimatedSaving: number
  difficulty: 'easy' | 'medium' | 'hard'
  partNumbers: string[]
}

export interface RiskItem {
  partNumber: string
  name: string
  riskType: 'discontinued' | 'long_lead_time' | 'single_source' | 'price_volatile'
  severity: 'critical' | 'warning'
  description: string
  mitigation?: string
}

export interface PCBCardData {
  type: 'pcb'
  emcRisks: EMCRisk[]
  routingViolations: RoutingViolation[]
  optimizationTips: OptimizationTip[]
  annotatedImageBase64?: string
}

export interface EMCRisk {
  id: string
  location: string           // e.g. "U3附近, 坐标(x,y)"
  riskType: string           // e.g. "高频信号跨分割", "缺少滤波电容"
  severity: 'critical' | 'warning' | 'info'
  description: string
  suggestion: string
  boundingBox?: { x: number; y: number; w: number; h: number }
}

export interface RoutingViolation {
  id: string
  rule: string               // e.g. "爬电距离不足"
  location: string
  measuredValue: string
  requiredValue: string
  standard: string           // e.g. "IPC-2221A"
  severity: 'critical' | 'warning'
  suggestion: string
}

export interface OptimizationTip {
  id: string
  category: string           // e.g. "布局优化", "EMC设计", "散热"
  description: string
  priority: 'high' | 'medium' | 'low'
}

export interface TestCardData {
  type: 'test'
  passFailSummary?: PassFailSummary
  anomalies?: TestAnomaly[]
  reportDraftMarkdown?: string
  suggestions?: string[]
}

export interface PassFailSummary {
  totalTests: number
  passed: number
  failed: number
  skipped: number
  passRate: number
  items: TestItem[]
}

export interface TestItem {
  name: string
  result: 'pass' | 'fail' | 'skip'
  measuredValue: string
  specRange: string
  notes?: string
}

export interface TestAnomaly {
  id: string
  phenomenon: string
  possibleCauses: string[]
  suggestedActions: string[]
  severity: 'critical' | 'warning' | 'info'
  relatedWaveformBase64?: string
}

export interface KnowledgeCardData {
  type: 'knowledge'
  relatedCases?: KnowledgeCase[]
  standards?: StandardReference[]
  datasheetParams?: Record<string, string>
  references?: ReferenceLink[]
}

export interface KnowledgeCase {
  id: string
  title: string
  summary: string
  relevanceScore: number
  resolution: string
  date: string
  tags: string[]
}

export interface StandardReference {
  standardId: string        // e.g. "GB 4943.1-2022"
  clause: string
  title: string
  content: string
  applicability: string
}

export interface ReferenceLink {
  title: string
  url: string
  type: 'datasheet' | 'standard' | 'article' | 'other'
}

export interface ReportCardData {
  type: 'report'
  executiveSummary: string
  sections: ReportSection[]
  actionItems: ActionItem[]
  riskSummary: RiskSummary
}

export interface ReportSection {
  title: string
  content: string
  agentType: AgentType
  priority: number
  hasIssues: boolean
}

export interface ActionItem {
  id: string
  description: string
  priority: 'P0' | 'P1' | 'P2' | 'P3'
  category: string
  assignedTo?: string
  deadline?: string
  status: 'pending' | 'in_progress' | 'done'
}

export interface RiskSummary {
  totalRisks: number
  criticalCount: number
  warningCount: number
  infoCount: number
  topRisks: string[]
}

// --- API Types ---
export interface ChatRequest {
  sessionId: string
  message: string
  projectId?: string
  projectPhase?: ProjectPhase
  fileIds?: string[]
  context?: ChatContext
}

export interface ChatContext {
  projectName?: string
  projectPhase?: ProjectPhase
  recentFiles?: string[]
  preferredAgents?: AgentType[]
}

export interface SSEEvent {
  event: 'message' | 'card' | 'error' | 'done'
  data: any
  agentType?: AgentType
}

// --- Settings ---
export interface AppSettings {
  llm: LLMSettings
  embedding: EmbeddingSettings
  appearance: AppearanceSettings
  advanced: AdvancedSettings
}

export interface LLMSettings {
  provider: 'anthropic' | 'openai' | 'custom'
  apiKey: string
  model: string
  baseUrl: string | null
  maxTokens: number
  temperature: number
  mode: 'normal' | 'cc-switch'
  proxyPort: number
}

export interface EmbeddingSettings {
  provider: 'openai' | 'local'
  model: string
  apiKey: string
  baseUrl: string | null
}

export interface AppearanceSettings {
  theme: 'light' | 'dark' | 'system'
  language: 'zh-CN' | 'en-US'
  fontSize: 'small' | 'medium' | 'large'
}

export interface AdvancedSettings {
  pythonBackendUrl: string
  autoStartBackend: boolean
  maxHistoryMessages: number
  enableWebSearch: boolean
  debugMode: boolean
}
