import { ArrowUp, Paperclip } from 'lucide-react'
import { ResearchLive, ResearchSwitch } from '../../home/ResearchPanel'
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { IconButton } from '../../../components/IconButton'
import { Textarea } from '../../../components/Textarea'
import { Tooltip } from '../../../components/Tooltip'
import { AttachmentTray } from '../../home/attachments/AttachmentTray'
import { ACCEPT } from '../../home/attachments/model'
import { useAttachments } from '../../home/attachments/useAttachments'

/**
 * The sticky composer inside the V4 chat panel. ResearchSwitch and ResearchLive
 * need ResearchProvider above (SaiHomeNext). Home uses HomeComposer instead.
 * Attachments stay here so the paperclip and consent tray are not lost.
 */

/** Auto-grow bounds. Beyond MAX the textarea scrolls internally rather than
 *  eating the transcript it belongs to. */
const MIN_H = 22
const MAX_H = 184

/** Coarse pointer ≈ touch keyboard, where Enter must insert a newline and the
 *  send button is the way to send. Requiring Shift+Enter on a phone would be
 *  unusable. */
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
  variant,
}: {
  value: string
  onChange: (next: string) => void
  onSubmit: () => void
  disabled: boolean
  onFocusChange?: (focused: boolean) => void
  variant: 'center' | 'panel'
}) {
  const { t } = useTranslation('home')
  const ref = useRef<HTMLTextAreaElement>(null)
  const softKeyboard = useSoftKeyboard()
  // A CJK IME fires keydown with isComposing while the candidate window is
  // open. Some browsers also report keyCode 229 instead. Both are checked,
  // because sending someone's half-typed 注音 is unforgivable.
  const composing = useRef(false)
  // RUNTIME-CHAT-003D: attachments, when the page provides them.
  const att = useAttachments()
  const fileRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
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
    // Keep the caret where the user is already typing.
    requestAnimationFrame(() => ref.current?.focus())
  }, [canSend, onSubmit])

  // Files only: a pasted screenshot becomes an attachment, pasted text stays text.
  const onPaste = useCallback(
    (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
      const files = Array.from(e.clipboardData?.files ?? [])
      // While a reply is pending, markSent() would claim new uploads for it.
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
      if (e.shiftKey || softKeyboard) return // newline
      e.preventDefault()
      send()
    },
    [send, softKeyboard],
  )

  return (
    <div className={`sai-composer sai-composer--${variant}${dragging ? ' is-dragging' : ''}`} {...dropHandlers}>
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
          <span className="sai-composer__hint">{t(softKeyboard ? 'input.touchHint' : 'input.keyboardHint')}</span>
          <div className="sai-composer__tools">
        {att && (
          <>
            {/* The browser's file picker has no shared control: this input is never seen, the paperclip opens it. */}
            <input
              ref={fileRef}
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
            <Tooltip label={t('attachments.addHint')}>
              <IconButton onClick={() => fileRef.current?.click()} disabled={disabled} label={t('attachments.add')}>
                <Paperclip size={15} strokeWidth={1.8} aria-hidden />
              </IconButton>
            </Tooltip>
          </>
        )}
        <ResearchSwitch disabled={disabled} />
        <IconButton variant="primary" onClick={send} disabled={!canSend} label={att?.busy ? t('attachments.waitUpload') : t('input.send')}>
          <ArrowUp size={18} strokeWidth={1.8} aria-hidden />
        </IconButton>
          </div>
        </div>
      </div>
    </div>
  )
}
