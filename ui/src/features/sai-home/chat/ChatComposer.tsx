import { ArrowUp, FlaskConical, History, Paperclip, Plus, Square } from 'lucide-react'
import { ResearchChip, ResearchHistory, ResearchLive } from '../../home/ResearchPanel'
import { useResearch } from '../../home/useResearch'
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { IconButton } from '../../../components/IconButton'
import { Menu, type MenuItem } from '../../../components/Menu'
import { Textarea } from '../../../components/Textarea'
import { AttachmentTray } from '../../home/attachments/AttachmentTray'
import { ACCEPT } from '../../home/attachments/model'
import { useAttachments } from '../../home/attachments/useAttachments'

const MIN_H = 22
const MAX_H = 184

function useSoftKeyboard(): boolean {
  const [soft, setSoft] = useState(() =>
    typeof window === 'undefined' ? false : window.matchMedia('(pointer: coarse)').matches,
  )
  useEffect(() => {
    const mq = window.matchMedia('(pointer: coarse)')
    const onChange = () => setSoft(mq.matches)
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [])
  return soft
}

export function ChatComposer({
  value,
  onChange,
  onSubmit,
  disabled,
  onFocusChange,
  streaming,
  onStop,
}: {
  value: string
  onChange: (next: string) => void
  onSubmit: () => void
  disabled: boolean
  onFocusChange?: (focused: boolean) => void
  streaming?: boolean
  onStop?: () => void
}) {
  const { t } = useTranslation('home')
  const ref = useRef<HTMLTextAreaElement>(null)
  const softKeyboard = useSoftKeyboard()
  // A CJK IME fires keydown with isComposing while its candidate window is open;
  // some browsers report keyCode 229 instead. Either way the Enter is the IME's.
  const composing = useRef(false)
  const att = useAttachments()
  const [fileInput, setFileInput] = useState<HTMLInputElement | null>(null)
  const [dragging, setDragging] = useState(false)
  const research = useResearch()
  const [historyOpen, setHistoryOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const closeHistory = () => {
    setHistoryOpen(false)
    box.current?.querySelector<HTMLElement>('[data-testid=composer-plus]')?.focus()
  }
  const canSend = !disabled && !att?.busy && Boolean(value.trim() || att?.ids.length)

  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(Math.max(el.scrollHeight, MIN_H), MAX_H)}px`
    el.style.overflowY = el.scrollHeight > MAX_H ? 'auto' : 'hidden'
  }, [value])

  const send = useCallback(() => {
    if (!canSend) return
    onSubmit()
    requestAnimationFrame(() => ref.current?.focus())
  }, [canSend, onSubmit])

  const onPaste = useCallback(
    (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
      const files = Array.from(e.clipboardData?.files ?? [])
      if (!att || disabled || !files.length) return
      e.preventDefault()
      att.addFiles(files)
    },
    [att, disabled],
  )
  const dropHandlers = att
    ? {
        onDragOver: (e: React.DragEvent) => {
          if (!Array.from(e.dataTransfer.types).includes('Files')) return
          e.preventDefault()
          setDragging(true)
        },
        onDragLeave: (e: React.DragEvent) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node)) setDragging(false)
        },
        onDrop: (e: React.DragEvent) => {
          const files = Array.from(e.dataTransfer.files)
          setDragging(false)
          if (!files.length) return
          e.preventDefault() // always, or the browser opens the file and unloads the app
          if (!disabled) att.addFiles(files)
        },
      }
    : {}

  const onKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
      if (e.key !== 'Enter') return
      if (composing.current || e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229) return
      if (e.shiftKey || softKeyboard) return
      e.preventDefault()
      send()
    },
    [send, softKeyboard],
  )

  const tools: MenuItem[] = [
    ...(att ? [{ key: 'file', label: t('attachments.add'), hint: t('attachments.scope'), icon: <Paperclip size={15} strokeWidth={1.8} aria-hidden />,
      disabled, onSelect: () => fileInput?.click() }] : []),
    ...(research ? [
      { key: 'research', label: t('research.mode'), icon: <FlaskConical size={15} strokeWidth={1.8} aria-hidden />,
        checked: research.armed, disabled, onSelect: () => research.setArmed(!research.armed) },
      { key: 'history', label: t('research.history'), icon: <History size={15} strokeWidth={1.8} aria-hidden />,
        onSelect: () => setHistoryOpen(!historyOpen) },
    ] : []),
  ]

  return (
    <div ref={box} className={`sai-composer sai-composer--panel${dragging ? ' is-dragging' : ''}`} {...dropHandlers}>
      <ResearchLive />
      {att && <AttachmentTray api={att} />}
      <div className="sai-composer__inner">
        <Textarea
          bare
          ref={ref}
          className="sai-composer__input"
          value={value}
          rows={1}
          onChange={(e) => onChange(e.target.value)}
          onFocus={() => onFocusChange?.(true)}
          onBlur={() => onFocusChange?.(false)}
          onCompositionStart={() => {
            composing.current = true
          }}
          onCompositionEnd={() => {
            composing.current = false
          }}
          onKeyDown={onKeyDown}
          onPaste={onPaste}
          placeholder={t('input.placeholder')}
          disabled={disabled}
          aria-label={t('input.placeholder')}
        />
        <div className="sai-composer__controls">
          <div className="sai-composer__tools">
            {att && (
              <input
                ref={setFileInput}
                className="sai-att__file"
                type="file"
                multiple
                accept={ACCEPT}
                tabIndex={-1}
                aria-hidden
                onChange={(e) => {
                  att.addFiles(Array.from(e.target.files ?? []))
                  e.target.value = '' // the same file can be chosen again
                }}
              />
            )}
            {tools.length > 0 && (
              <Menu icon label={t('input.tools')} items={tools} testId="composer-plus">
                <Plus size={18} strokeWidth={1.8} aria-hidden />
              </Menu>
            )}
            <ResearchChip disabled={disabled} onOff={() => ref.current?.focus()} />
          </div>
          <span className="sai-composer__hint">{t(softKeyboard ? 'input.touchHint' : 'input.keyboardHint')}</span>
          {streaming && onStop ? (
            <IconButton variant="primary" onClick={onStop} label={t('input.stop')}>
              <Square size={18} strokeWidth={1.8} aria-hidden />
            </IconButton>
          ) : (
            <IconButton variant="primary" onClick={send} disabled={!canSend} label={att?.busy ? t('attachments.waitUpload') : t('input.send')}>
              <ArrowUp size={18} strokeWidth={1.8} aria-hidden />
            </IconButton>
          )}
        </div>
        {historyOpen && <ResearchHistory onClose={closeHistory} />}
      </div>
    </div>
  )
}
