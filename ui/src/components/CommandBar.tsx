import { Plus, Send } from 'lucide-react'
import { useRef, useState } from 'react'
import type { ChatMessage } from '../types/sai'

interface CommandBarProps {
  messages: ChatMessage[]
  busy: boolean
  observation?: string
  onSend: (text: string) => Promise<void>
}

export function CommandBar({ messages, busy, observation, onSend }: CommandBarProps) {
  const [value, setValue] = useState('')
  const [error, setError] = useState<string | null>(null)
  const composingRef = useRef(false)

  async function submit() {
    const text = value.trim()
    if (!text || busy || composingRef.current) return
    const previous = text
    setValue('')
    setError(null)
    try {
      await onSend(text)
    } catch (err) {
      setValue(previous)
      setError(err instanceof Error ? err.message : '送出失敗，請再試一次')
    }
  }

  return (
    <div className="shrink-0 border-t border-sai-border bg-sai-surface/80 px-4 py-3">
      <div className="mb-2 max-h-24 space-y-1.5 overflow-y-auto">
        {messages.slice(-4).map((m) => (
          <div key={m.id} className="flex gap-2 text-[13px]">
            <span className="w-8 shrink-0 font-mono text-[11px] uppercase text-sai-muted">
              {m.role === 'user' ? 'You' : 'Sai'}
            </span>
            <span className={m.role === 'sai' ? 'text-sai-secondary' : 'text-sai-text'}>
              {m.text}
            </span>
          </div>
        ))}
        {busy && (
          <div className="flex gap-2 text-[13px] text-sai-accent">
            <span className="w-8 shrink-0 font-mono text-[11px] uppercase">Sai</span>
            <span>{observation === 'thinking' ? 'thinking…' : 'processing…'} · Demo</span>
          </div>
        )}
      </div>

      {error && (
        <div className="mb-2 text-[12px] text-[#c4a8a8]" role="alert">
          {error}
        </div>
      )}

      <div className="flex items-center gap-2 rounded-sm border border-sai-border bg-sai-bg px-2 py-1.5">
        <button
          type="button"
          disabled
          className="flex h-7 w-7 cursor-not-allowed items-center justify-center text-sai-muted/60"
          aria-label="尚未開放"
          title="尚未開放"
        >
          <Plus size={14} />
        </button>
        <input
          value={value}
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
          }}
          placeholder="Ask Sai anything...（Demo 模擬回覆）"
          className="h-8 flex-1 bg-transparent text-[13px] text-sai-text outline-none placeholder:text-sai-muted"
        />
        <button
          type="button"
          onClick={() => void submit()}
          disabled={busy || !value.trim()}
          className="flex h-7 items-center gap-1.5 rounded-sm px-2.5 text-[12px] text-sai-accent transition-colors duration-200 hover:bg-sai-accent-dim disabled:opacity-40"
        >
          <Send size={12} />
          Send
        </button>
      </div>
    </div>
  )
}
