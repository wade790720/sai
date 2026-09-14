import { AnimatePresence, motion } from 'motion/react'
import { Send } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { motionBase } from '../../design/motion'
import type { ChatMessage } from '../../types/sai'

interface SaiCommandLayerProps {
  messages: ChatMessage[]
  busy: boolean
  contextUniverse: string
  guardianOn: boolean
  confidence: number
  liveProvider?: string | null
  liveFallback?: boolean
  preferredProvider?: string
  onPreferredProvider?: (provider: string) => void
  onSend: (text: string) => Promise<void>
}

const PROVIDER_OPTIONS = [
  { id: 'openai', label: 'OpenAI' },
  { id: 'anthropic', label: 'Claude' },
  { id: 'kimi', label: 'Kimi K3' },
  { id: 'llama4', label: 'Llama 4' },
  { id: 'qwen', label: 'Qwen' },
] as const

export function SaiCommandLayer({
  messages,
  busy,
  contextUniverse,
  guardianOn,
  confidence,
  liveProvider = null,
  liveFallback = false,
  preferredProvider = 'openai',
  onPreferredProvider,
  onSend,
}: SaiCommandLayerProps) {
  const [expanded, setExpanded] = useState(false)
  const [value, setValue] = useState('')
  const [error, setError] = useState<string | null>(null)
  const composingRef = useRef(false)
  const historyRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!expanded) return
    const el = historyRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [expanded, messages, busy])

  const routeLabel = liveProvider
    ? liveFallback
      ? `${liveProvider} · fallback`
      : liveProvider
    : 'Demo'

  async function submit() {
    const text = value.trim()
    if (!text || busy || composingRef.current) return
    const previous = text
    setValue('')
    setError(null)
    setExpanded(true)
    try {
      await onSend(text)
    } catch (err) {
      setValue(previous)
      setError(err instanceof Error ? err.message : '送出失敗')
    }
  }

  return (
    <div className="sai-command-wrap">
      <motion.div
        className={`sai-command ${expanded ? 'is-expanded' : ''}`}
        layout
        transition={motionBase}
      >
        <AnimatePresence>
          {expanded && (
            <motion.div
              className="sai-command__body"
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              transition={motionBase}
            >
              <div className="sai-command__history" ref={historyRef}>
                {messages.length === 0 && (
                  <p className="sai-command__empty">No messages yet — ask Sai anything.</p>
                )}
                {messages.map((m) => (
                  <div key={m.id} className={`sai-msg sai-msg--${m.role}`}>
                    <div className="sai-msg__head">
                      <span>{m.role === 'sai' ? 'SAI' : 'YOU'}</span>
                      <time>{m.timestamp}</time>
                    </div>
                    <div className="sai-msg__body">
                      {m.role === 'sai' ? (
                        <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.text}</ReactMarkdown>
                      ) : (
                        m.text
                      )}
                    </div>
                  </div>
                ))}
                {busy && (
                  <p className="sai-command__thinking">
                    thinking… · {liveProvider ? `via ${liveProvider}` : 'OpenAI'}
                  </p>
                )}
              </div>
              {error && <p className="sai-command__error">{error}</p>}
              <button
                type="button"
                className="sai-command__dismiss"
                onClick={() => setExpanded(false)}
              >
                Collapse
              </button>
            </motion.div>
          )}
        </AnimatePresence>

        <div className="sai-command__input-row">
          <input
            value={value}
            onFocus={() => setExpanded(true)}
            onChange={(e) => setValue(e.target.value)}
            onCompositionStart={() => {
              composingRef.current = true
            }}
            onCompositionEnd={() => {
              composingRef.current = false
            }}
            onKeyDown={(e) => {
              if (e.nativeEvent.isComposing || composingRef.current) return
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                void submit()
              }
              if (e.key === 'Escape') setExpanded(false)
            }}
            placeholder="Ask Sai anything…"
            aria-label="Ask Sai"
          />
          <button
            type="button"
            className="sai-command__send"
            disabled={busy || !value.trim()}
            onClick={() => void submit()}
            aria-label="Send"
            title="Send"
          >
            <Send size={14} />
          </button>
        </div>

        <div className="sai-command__meta">
          <span>Context: {contextUniverse}</span>
          <span>Guardian {guardianOn ? 'ON' : 'OFF'}</span>
          <label className="sai-command__provider">
            Route
            <select
              value={preferredProvider}
              disabled={busy}
              onChange={(e) => onPreferredProvider?.(e.target.value)}
              aria-label="Preferred model provider"
            >
              {PROVIDER_OPTIONS.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
            </select>
          </label>
          <span>
            {Math.round(confidence * 100)}% · {routeLabel}
          </span>
        </div>
      </motion.div>
    </div>
  )
}
