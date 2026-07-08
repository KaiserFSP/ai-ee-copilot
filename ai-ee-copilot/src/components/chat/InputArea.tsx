import { useState, useRef, useCallback } from 'react'
import { Send, Paperclip, X, FileText, Loader2 } from 'lucide-react'
import { useChatStore } from '@/stores/chatStore'
import { useSessionStore } from '@/stores/sessionStore'
import type { FileAttachment } from '@/types'
import { apiService } from '@/services/api'

export function InputArea() {
  const [text, setText] = useState('')
  const [isSending, setIsSending] = useState(false)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)

  const addMessage = useChatStore((s) => s.addMessage)
  const createUserMessage = useChatStore((s) => s.createUserMessage)
  const setLoading = useChatStore((s) => s.setLoading)
  const setStreamingContent = useChatStore((s) => s.setStreamingContent)
  const appendStreamingContent = useChatStore((s) => s.appendStreamingContent)
  const setThinkingText = useChatStore((s) => s.setThinkingText)
  const setStreamingAgentType = useChatStore((s) => s.setStreamingAgentType)
  const setError = useChatStore((s) => s.setError)
  const pendingFiles = useChatStore((s) => s.pendingFiles)
  const addPendingFile = useChatStore((s) => s.addPendingFile)
  const removePendingFile = useChatStore((s) => s.removePendingFile)
  const clearPendingFiles = useChatStore((s) => s.clearPendingFiles)

  const activeSessionId = useSessionStore((s) => s.activeSessionId)

  // Auto-resize textarea
  const handleTextChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setText(e.target.value)
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
      textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 200)}px`
    }
  }

  // Handle file upload
  const handleFileSelect = useCallback(
    async (files: FileList | null) => {
      if (!files) return
      setError(null) // clear previous errors
      for (let i = 0; i < files.length; i++) {
        const file = files[i]
        const fileType = detectFileType(file.name, file.type)
        const attachmentId = `file_${Date.now()}_${i}`
        const attachment: FileAttachment = {
          id: attachmentId,
          filename: file.name,
          fileType,
          filePath: '',
          fileSize: file.size,
        }
        addPendingFile(attachment)

        try {
          const uploaded = await apiService.uploadFile(file)
          // Update file path in the store entry (find by id in pendingFiles)
          attachment.filePath = uploaded.filePath
        } catch (err: any) {
          const msg = err?.message || '文件上传失败'
          setError(msg)
          removePendingFile(attachmentId)
          // don't add more files after a failure
          break
        }
      }
    },
    [addPendingFile, removePendingFile, setError]
  )

  // Handle send
  const handleSend = async () => {
    const hasText = text.trim().length > 0
    const hasFiles = pendingFiles.length > 0

    if ((!hasText && !hasFiles) || isSending) return
    if (!activeSessionId) {
      setError('请先在左侧边栏点击「新建会话」')
      return
    }

    const sessionId = activeSessionId
    setIsSending(true)

    // Create and add user message
    const userMessage = createUserMessage(
      sessionId,
      text,
      [...pendingFiles]
    )
    addMessage(userMessage)
    setText('')
    clearPendingFiles()
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
    }

    // Send to backend
    setLoading(true)
    setStreamingContent('')
    setStreamingAgentType(null)
    setThinkingText('')
    setError(null)

    try {
      await apiService.sendMessage(
        sessionId,
        userMessage,
        // Streaming callbacks
        (chunk: string, agentType?: string) => {
          appendStreamingContent(chunk)
          if (agentType) setStreamingAgentType(agentType as any)
        },
        (finalContent: string, agentType?: string) => {
          // Message complete - add to messages
          addMessage({
            id: `msg_${Date.now()}_assistant`,
            sessionId,
            role: 'assistant',
            content: [{ type: 'text', text: finalContent }],
            agentType: agentType as any,
            createdAt: new Date().toISOString(),
          })
          setLoading(false)
          setStreamingContent('')
          setStreamingAgentType(null)
          setThinkingText('')
        },
        (error: string) => {
          setError(error)
          setLoading(false)
          setStreamingContent('')
          setStreamingAgentType(null)
          setThinkingText('')
        },
        // Thinking progress callback
        (thinkingText: string) => {
          setThinkingText(thinkingText)
        }
      )
    } catch (err: any) {
      setError(err.message || '发送失败，请检查后端服务是否启动')
      setLoading(false)
      setStreamingContent('')
    }

    setIsSending(false)
  }

  // Handle keyboard
  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend()
    }
  }

  const canSend = (text.trim().length > 0 || pendingFiles.length > 0) && !isSending

  return (
    <div className="border-t border-border bg-card p-4">
      {/* Pending files preview */}
      {pendingFiles.length > 0 && (
        <div className="flex flex-wrap gap-2 mb-3">
          {pendingFiles.map((file) => (
            <div
              key={file.id}
              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-muted text-sm"
            >
              <FileText className="w-3.5 h-3.5 text-primary" />
              <span className="truncate max-w-[150px]">{file.filename}</span>
              <button
                onClick={() => removePendingFile(file.id)}
                className="p-0.5 rounded hover:bg-background"
              >
                <X className="w-3 h-3 text-muted-foreground" />
              </button>
            </div>
          ))}
        </div>
      )}

      {/* Input Row */}
      <div className="flex items-end gap-2">
        {/* File upload button */}
        <button
          onClick={() => fileInputRef.current?.click()}
          className="p-2 rounded-lg hover:bg-muted transition-colors shrink-0"
          title="上传文件"
        >
          <Paperclip className="w-5 h-5 text-muted-foreground" />
        </button>
        <input
          ref={fileInputRef}
          type="file"
          multiple
          accept=".xlsx,.xls,.csv,.pdf,.png,.jpg,.jpeg,.gif,.bmp,.webp,.svg,.gbr,.gbl,.gtl,.gts,.gbs,.gto,.gbo,.gko,.gpt,.gpb,.drl,.gm1,.gm2,.gm3,.g1,.g2,.g3,.txt,.md,.markdown,.py,.zip,.rar,.7z,.tar,.gz,.eprj,.eprj2,.esch,.esch2,.epcb,.epcb2,.elib,.elib2,.lceda,.lcpro,.json,.SchDoc,.schdoc,.PcbDoc,.pcbdoc,.PrjPcb,.prjpcb,.SchLib,.schlib,.PcbLib,.pcblib,.IntLib,.intlib,.DbLib,.dblib,.PrjScr,.prjscr,.DsnWrk,.dsnwrk,.OutJob,.outjob,.step,.stp,.dxf,.dwg,.idf,.emn,.emp"
          className="hidden"
          onChange={(e) => handleFileSelect(e.target.files)}
        />

        {/* Text input */}
        <textarea
          ref={textareaRef}
          value={text}
          onChange={handleTextChange}
          onKeyDown={handleKeyDown}
          placeholder="输入问题或指令，支持拖拽上传文件..."
          rows={1}
          className="flex-1 resize-none bg-muted rounded-xl px-4 py-2.5 text-sm outline-none focus:ring-1 focus:ring-primary placeholder:text-muted-foreground max-h-[200px]"
          disabled={isSending}
        />

        {/* Send button */}
        <button
          onClick={handleSend}
          disabled={!canSend}
          className={`p-2.5 rounded-xl shrink-0 transition-all ${
            canSend
              ? 'bg-primary text-primary-foreground hover:bg-primary/90 shadow-sm'
              : 'bg-muted text-muted-foreground cursor-not-allowed'
          }`}
          title="发送 (Enter)"
        >
          {isSending ? (
            <Loader2 className="w-5 h-5 animate-spin" />
          ) : (
            <Send className="w-5 h-5" />
          )}
        </button>
      </div>

      {/* Hint text */}
      <div className="mt-2 text-xs text-muted-foreground text-center">
        Enter 发送 · Shift+Enter 换行 · 支持拖拽文件到输入框
      </div>
    </div>
  )
}

function detectFileType(
  filename: string,
  mimeType: string
): FileAttachment['fileType'] {
  const ext = filename.split('.').pop()?.toLowerCase() || ''

  if (['xlsx', 'xls', 'csv'].includes(ext)) return 'excel'
  if (ext === 'pdf') return 'pdf'
  if (['png', 'jpg', 'jpeg', 'gif', 'bmp', 'webp', 'svg'].includes(ext)) return 'image'
  if (['gbr', 'gbl', 'gtl', 'gts', 'gbs', 'gto', 'gbo', 'gko', 'gpt', 'gpb',
       'drl', 'gm1', 'gm2', 'gm3', 'g1', 'g2', 'g3'].includes(ext))
    return 'gerber'
  if (['txt', 'md', 'markdown'].includes(ext)) return 'text'
  if (ext === 'py') return 'python'
  if (['zip', 'rar', '7z', 'tar', 'gz'].includes(ext)) return 'archive'

  // JLC EDA (嘉立创 EDA / EasyEDA) native formats
  if (['eprj', 'eprj2', 'esch', 'esch2', 'epcb', 'epcb2',
       'elib', 'elib2', 'lceda', 'lcpro', 'json'].includes(ext))
    return 'jlc_eda'

  // Altium Designer native formats
  if (['schdoc', 'pcbdoc', 'prjpcb', 'schlib', 'pcblib', 'intlib',
       'dblib', 'prjscr', 'dsnwrk', 'outjob'].includes(ext))
    return 'altium'

  // CAD / Mechanical interchange formats
  if (['step', 'stp', 'dxf', 'dwg', 'idf', 'emn', 'emp'].includes(ext))
    return 'cad_mechanical'

  return 'other'
}
