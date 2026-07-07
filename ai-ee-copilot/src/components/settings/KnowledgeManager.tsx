/**
 * Knowledge Base Management UI component.
 */
import { useState, useEffect, useRef } from 'react'
import {
  BookOpen, Upload, Trash2, Search, Database,
  FileText, Shield, Cpu, Tag, RefreshCw, Plus, Download,
  AlertTriangle, X
} from 'lucide-react'
import { apiService } from '@/services/api'

interface KnowledgeEntry {
  id: string
  category: 'case' | 'standard' | 'datasheet'
  title: string
  content: string
  tags: string[]
  source: string
  createdAt: string
}

interface CollectionStats {
  [collection: string]: number
}

export function KnowledgeManager() {
  const [entries, setEntries] = useState<KnowledgeEntry[]>([])
  const [stats, setStats] = useState<CollectionStats>({})
  const [searchQuery, setSearchQuery] = useState('')
  const [selectedCategory, setSelectedCategory] = useState<string>('all')
  const [isLoading, setIsLoading] = useState(false)
  const [isSeeding, setIsSeeding] = useState(false)
  const [isUploading, setIsUploading] = useState(false)
  const [fileError, setFileError] = useState<string | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)

  // Load stats on mount
  useEffect(() => {
    loadStats()
  }, [])

  const loadStats = async () => {
    try {
      const data = await apiService.getKnowledgeStats()
      setStats(data)
    } catch (e) {
      console.error('Failed to load knowledge stats:', e)
    }
  }

  const handleSeed = async () => {
    setIsSeeding(true)
    setFileError(null)
    try {
      await apiService.seedKnowledge()
      await loadStats()
    } catch (e: any) {
      setFileError(e?.message || '导入预置数据失败')
    }
    setIsSeeding(false)
  }

  // Upload document to knowledge base
  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files
    if (!files || files.length === 0) return
    setFileError(null)
    setIsUploading(true)
    for (let i = 0; i < files.length; i++) {
      try {
        await apiService.uploadKnowledgeDocument(files[i], selectedCategory)
      } catch (err: any) {
        setFileError(err?.message || '知识文档上传失败')
        break
      }
    }
    await loadStats()
    setIsUploading(false)
    // Reset input so same file can be re-selected
    if (fileInputRef.current) fileInputRef.current.value = ''
  }

  const handleSearch = async () => {
    if (!searchQuery.trim()) return
    setIsLoading(true)
    setFileError(null)
    try {
      const results = await apiService.searchKnowledge({
        query: searchQuery,
        category: selectedCategory === 'all' ? undefined : selectedCategory,
        topK: 20,
      })
      setEntries(results)
    } catch (e: any) {
      setFileError(e?.message || '搜索失败')
    }
    setIsLoading(false)
  }

  const handleDelete = async (id: string) => {
    setFileError(null)
    try {
      await apiService.deleteKnowledge(id)
      setEntries(prev => prev.filter(e => e.id !== id))
      await loadStats()
    } catch (e: any) {
      setFileError(e?.message || '删除失败')
    }
  }

  const categoryIcons: Record<string, JSX.Element> = {
    case: <FileText className="w-4 h-4" />,
    standard: <Shield className="w-4 h-4" />,
    datasheet: <Cpu className="w-4 h-4" />,
  }

  const categoryLabels: Record<string, string> = {
    case: '历史案例',
    standard: '安规标准',
    datasheet: '规格书',
    user_docs: '用户文档',
  }

  return (
    <div className="h-full flex flex-col">
      {/* Header */}
      <div className="p-4 border-b border-border">
        <h2 className="text-lg font-semibold flex items-center gap-2 mb-3">
          <Database className="w-5 h-5 text-primary" />
          知识库管理
        </h2>

        {/* Stats Cards */}
        <div className="grid grid-cols-4 gap-2 mb-3">
          {(Object.entries(categoryLabels) as [string, string][]).map(([key, label]) => (
            <div
              key={key}
              className={`p-2 rounded-lg text-center cursor-pointer transition-colors ${
                selectedCategory === key
                  ? 'bg-primary/10 border border-primary/30'
                  : 'bg-muted/50 border border-border hover:bg-muted'
              }`}
              onClick={() => setSelectedCategory(selectedCategory === key ? 'all' : key)}
            >
              <div className="text-lg font-bold">{stats[key] || 0}</div>
              <div className="text-[10px] text-muted-foreground">{label}</div>
            </div>
          ))}
        </div>
      </div>

      {/* Search */}
      <div className="p-3 border-b border-border">
        <div className="flex gap-2">
          <div className="relative flex-1">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-muted-foreground" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleSearch()}
              placeholder="搜索知识库..."
              className="w-full pl-8 pr-3 py-2 text-sm bg-muted rounded-lg border-0 outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
          <button
            onClick={handleSearch}
            disabled={isLoading}
            className="px-3 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:bg-primary/90 transition-colors disabled:opacity-50"
          >
            {isLoading ? <RefreshCw className="w-4 h-4 animate-spin" /> : '搜索'}
          </button>
        </div>
      </div>

      {/* Error banner */}
      {fileError && (
        <div className="mx-3 mt-2 flex items-start gap-3 p-3 rounded-xl bg-destructive/10 border border-destructive/30 text-sm">
          <AlertTriangle className="w-4 h-4 text-destructive shrink-0 mt-0.5" />
          <div className="flex-1">
            <div className="font-medium text-destructive">上传失败</div>
            <div className="text-xs text-muted-foreground mt-0.5 whitespace-pre-wrap break-all">{fileError}</div>
          </div>
          <button onClick={() => setFileError(null)} className="shrink-0">
            <X className="w-4 h-4 text-muted-foreground hover:text-foreground" />
          </button>
        </div>
      )}

      {/* Actions */}
      <div className="flex items-center gap-2 px-4 py-2 border-b border-border">
        <button
          onClick={handleSeed}
          disabled={isSeeding}
          className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg bg-muted hover:bg-muted/80 transition-colors"
        >
          {isSeeding ? (
            <RefreshCw className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <Download className="w-3.5 h-3.5" />
          )}
          导入预置数据
        </button>
        <button
          onClick={() => fileInputRef.current?.click()}
          disabled={isUploading}
          className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg bg-muted hover:bg-muted/80 transition-colors disabled:opacity-50"
        >
          {isUploading ? (
            <RefreshCw className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <Upload className="w-3.5 h-3.5" />
          )}
          上传文档
        </button>
        <input
          ref={fileInputRef}
          type="file"
          multiple
          accept=".pdf,.txt,.md,.markdown"
          className="hidden"
          onChange={handleFileUpload}
        />
      </div>

      {/* Results List */}
      <div className="flex-1 overflow-y-auto p-3">
        {entries.length === 0 ? (
          <div className="text-center py-12 text-muted-foreground">
            <BookOpen className="w-12 h-12 mx-auto mb-3 opacity-20" />
            <p className="text-sm">搜索知识库或导入预置数据</p>
            <p className="text-xs mt-1">
              当前已索引: {Object.values(stats).reduce((a, b) => a + b, 0)} 条记录
            </p>
          </div>
        ) : (
          <div className="space-y-2">
            {entries.map((entry) => (
              <div
                key={entry.id}
                className="p-3 rounded-lg border border-border hover:border-primary/30 transition-colors group"
              >
                <div className="flex items-start justify-between mb-1">
                  <div className="flex items-center gap-2">
                    <span className="text-lg">{categoryIcons[entry.category]}</span>
                    <div>
                      <h4 className="text-sm font-medium">{entry.title}</h4>
                      <p className="text-xs text-muted-foreground">
                        {categoryLabels[entry.category]} · {entry.source || '未知来源'}
                      </p>
                    </div>
                  </div>
                  <button
                    onClick={() => handleDelete(entry.id)}
                    className="p-1 rounded opacity-0 group-hover:opacity-100 hover:bg-muted text-muted-foreground hover:text-danger transition-all"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
                <p className="text-xs text-muted-foreground line-clamp-2 mt-1">{entry.content}</p>
                {entry.tags && entry.tags.length > 0 && (
                  <div className="flex items-center gap-1 mt-2 flex-wrap">
                    <Tag className="w-3 h-3 text-muted-foreground" />
                    {entry.tags.map((tag, i) => (
                      <span key={i} className="px-1.5 py-0.5 rounded text-[10px] bg-muted text-muted-foreground">
                        {tag}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
