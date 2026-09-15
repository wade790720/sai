import { ArrowUp } from 'lucide-react'
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'

/**
 * One composer, two placements (UI-HCI-001), multi-line since UI-HCI-002.
 *
 * `center` is the idle stage composer, `panel` the one docked inside the
 * conversation surface. Same behaviour either way — only the chrome differs,
 * so there is never a second input implementation to keep in sync.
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

export function ConversationComposer({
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

  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(Math.max(el.scrollHeight, MIN_H), MAX_H)}px`
    el.style.overflowY = el.scrollHeight > MAX_H ? 'auto' : 'hidden'
  }, [value])

  const send = useCallback(() => {
    if (disabled || !value.trim()) return
    onSubmit()
    // Keep the caret where the user is already typing.
    requestAnimationFrame(() => ref.current?.focus())
  }, [disabled, value, onSubmit])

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
    <div className={`sai-composer sai-composer--${variant}`}>
      <div className="sai-composer__inner">
        <span className="sai-composer__mark" aria-hidden />
        <textarea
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
          placeholder={t('input.placeholder')}
          disabled={disabled}
          aria-label={t('input.placeholder')}
        />
        <button
          type="button"
          className="sai-composer__send"
          onClick={send}
          disabled={disabled || !value.trim()}
          aria-label={t('input.send')}
        >
          <ArrowUp size={14} strokeWidth={2.4} />
        </button>
      </div>
    </div>
  )
}
