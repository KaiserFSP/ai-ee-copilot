import { useRef, useEffect, useState } from 'react'
import { useChatStore } from '@/stores/chatStore'
import { useSessionStore } from '@/stores/sessionStore'
import { MessageBubble } from './MessageBubble'
import { InputArea } from './InputArea'
import { ThinkingIndicator } from './ThinkingIndicator'
import { Cpu, AlertTriangle, RefreshCw, WifiOff } from 'lucide-react'
import { apiService } from '@/services/api'

export function ChatPanel() {
  const messages = useChatStore((s) => s.messages)
  const isLoading = useChatStore((s) => s.isLoading)
  const streamingContent = useChatStore((s) => s.streamingContent)
  const streamingAgentType = useChatStore((s) => s.streamingAgentType)
  const thinkingText = useChatStore((s) => s.thinkingText)
  const error = useChatStore((s) => s.error)
  const setError = useChatStore((s) => s.setError)
  const setMessages = useChatStore((s) => s.setMessages)
  const clearMessages = useChatStore((s) => s.clearMessages)
  const activeSessionId = useSessionStore((s) => s.activeSessionId)
  const scrollRef = useRef<HTMLDivElement>(null)
  const [backendOnline, setBackendOnline] = useState(true)

  // Check backend health with adaptive backoff
  useEffect(() => {
    let intervalMs = 30000  // start at 30s (was 10s)
    let timerId: ReturnType<typeof setTimeout>
    let cancelled = false

    const check = async () => {
      try {
        const ok = await apiService.healthCheck()
        setBackendOnline(ok)
        if (ok) {
          intervalMs = 30000  // reset to normal interval on success
        } else {
          intervalMs = Math.min(intervalMs * 1.5, 120_000)  // back off on failure, max 2min
        }
      } catch {
        setBackendOnline(false)
        intervalMs = Math.min(intervalMs * 1.5, 120_000)
      }
      if (!cancelled) {
        timerId = setTimeout(check, intervalMs)
      }
    }
    // Initial check
    check()

    return () => {
      cancelled = true
      clearTimeout(timerId)
    }
  }, [])

  // Load messages when active session changes
  useEffect(() => {
    if (!activeSessionId) {
      clearMessages()
      return
    }

    const loadMessages = async () => {
      try {
        const msgs = await apiService.getMessages(activeSessionId)
        setMessages(msgs)
      } catch (err) {
        console.error('Failed to load messages:', err)
      }
    }
    loadMessages()
  }, [activeSessionId])

  // Auto-scroll
  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [messages, streamingContent])

  return (
    <div className="h-full flex flex-col">
      <div ref={scrollRef} className="flex-1 overflow-y-auto px-4 py-4 space-y-4">
        {/* Backend offline */}
        {!backendOnline && (
          <div className="flex items-center gap-3 p-4 rounded-xl bg-destructive/10 border border-destructive/30 text-sm">
            <WifiOff className="w-5 h-5 text-destructive shrink-0" />
            <div className="flex-1">
              <div className="font-medium text-destructive">Backend Not Connected</div>
              <div className="text-xs text-muted-foreground mt-0.5">
                Python backend (localhost:8777) is not running. Run <code className="mx-1 px-1.5 py-0.5 rounded bg-muted text-xs">start.bat</code> first.
              </div>
            </div>
            <button
              onClick={async () => {
                const ok = await apiService.healthCheck()
                setBackendOnline(ok)
              }}
              className="px-3 py-1.5 rounded-lg bg-destructive/20 text-destructive text-xs font-medium hover:bg-destructive/30"
            >
              <RefreshCw className="w-3 h-3 inline mr-1" />Retry
            </button>
          </div>
        )}

        {/* Error banner */}
        {error && (
          <div className="flex items-start gap-3 p-4 rounded-xl bg-destructive/10 border border-destructive/30 text-sm">
            <AlertTriangle className="w-5 h-5 text-destructive shrink-0 mt-0.5" />
            <div className="flex-1">
              <div className="font-medium text-destructive">Request Failed</div>
              <div className="text-xs text-muted-foreground mt-0.5 whitespace-pre-wrap break-all">{error}</div>
            </div>
            <button onClick={() => setError(null)} className="text-xs text-muted-foreground hover:text-foreground px-2 py-1">Dismiss</button>
          </div>
        )}

        {/* Welcome / Messages */}
        {messages.length === 0 && !isLoading && <WelcomeScreen />}

        {messages.map((message) => (
          <MessageBubble key={message.id} message={message} />
        ))}

        {/* Streaming */}
        {isLoading && streamingContent && (
          <MessageBubble
            message={{
              id: 'streaming', sessionId: '', role: 'assistant',
              content: [{ type: 'text', text: streamingContent }],
              agentType: streamingAgentType || undefined,
              createdAt: new Date().toISOString(),
            }}
            isStreaming
          />
        )}

        {isLoading && !streamingContent && !thinkingText && (
          <ThinkingIndicator agentType={streamingAgentType} />
        )}

        {isLoading && thinkingText && (
          <ThinkingIndicator agentType={streamingAgentType} message={thinkingText} />
        )}
      </div>

      <InputArea />
    </div>
  )
}

function WelcomeScreen() {
  return (
    <div className="flex flex-col items-center justify-center h-full text-center px-8">
      <div className="w-16 h-16 rounded-2xl bg-primary/10 flex items-center justify-center mb-6">
        <Cpu className="w-8 h-8 text-primary" />
      </div>
      <h1 className="text-2xl font-bold mb-2">AI EE Copilot</h1>
      <p className="text-muted-foreground max-w-md mb-8">
        Your AI R&D partner covering BOM management, PCB review, test analysis, and knowledge retrieval.
        Upload a file or type a question to start.
      </p>
      <div className="grid grid-cols-2 gap-3 max-w-lg">
        <SuggestionCard icon="BOM" title="BOM-CDF Check" desc="Check BOM vs CDF consistency" />
        <SuggestionCard icon="EMC" title="PCB EMC Review" desc="Detect PCB layout EMC risks" />
        <SuggestionCard icon="TEST" title="Test Data Analysis" desc="Analyze test report anomalies" />
        <SuggestionCard icon="KB" title="Standards Lookup" desc="Search safety standards & clauses" />
      </div>
    </div>
  )
}

function SuggestionCard({ icon, title, desc }: { icon: string; title: string; desc: string }) {
  return (
    <button
      className="p-3 rounded-xl border border-border bg-card text-left hover:border-primary/50 hover:bg-primary/5 transition-all"
      onClick={() => {
        const el = document.querySelector('textarea') as HTMLTextAreaElement
        if (el) { el.value = `${title} - ${desc}`; el.focus() }
      }}
    >
      <div className="text-xl mb-1">{icon}</div>
      <div className="text-sm font-medium">{title}</div>
      <div className="text-xs text-muted-foreground mt-0.5">{desc}</div>
    </button>
  )
}
