import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'

/** The V4 home composer. Enter sends the text to a new conversation; Ctrl+Space hides or shows it. */
export function HomeComposer({ onSend, onFocusChange, disabled }: { onSend: (text: string) => void; onFocusChange: (focused: boolean) => void; disabled: boolean }) {
  const { t } = useTranslation('saiShell')
  const [text, setText] = useState('')
  const [open, setOpen] = useState(true)
  const [focused, setFocused] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const composing = useRef(false)

  // A hidden input cannot take focus, so focus waits one frame (prototype notes §7.2).
  const show = () => { setOpen(true); window.requestAnimationFrame(() => input.current?.focus()) }
  const hide = () => { setOpen(false); input.current?.blur() }

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!e.ctrlKey || (e.code !== 'Space' && e.key !== ' ') || e.isComposing) return
      e.preventDefault()
      if (open) hide()
      else show()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])

  const send = () => {
    const q = text.trim()
    if (!q || disabled) return
    onSend(q)
    setText('')
  }
  const focus = (on: boolean) => { setFocused(on); onFocusChange(on) }

  return (
    <>
      <div className={`sn-composer ${open ? 'open' : ''} ${focused ? 'focused' : ''}`} inert={!open}>
        <form className="c-box" onSubmit={(e) => { e.preventDefault(); send() }}>
          <span className={`c-orb ${disabled ? 'busy' : ''}`} aria-hidden />
          <input
            ref={input}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onFocus={() => focus(true)}
            onBlur={() => focus(false)}
            onCompositionStart={() => { composing.current = true }}
            onCompositionEnd={() => { composing.current = false }}
            onKeyDown={(e) => {
              // A CJK IME reports isComposing (or keyCode 229) while its candidate window is open.
              if (composing.current || e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229) return
              if (e.key === 'Enter') { e.preventDefault(); send() }
              else if (e.key === 'Escape') { if (text) setText(''); else hide() }
            }}
            placeholder={t('composer.placeholder')}
            aria-label={t('composer.placeholder')}
          />
          <button type="submit" className="c-send" disabled={!text.trim() || disabled} aria-label={t('composer.send')}>↑</button>
        </form>
        <div className="c-foot">
          <kbd>Enter</kbd> {t('composer.hintSend')} · <kbd>Ctrl</kbd><kbd>K</kbd> {t('composer.hintSearch')} · <kbd>Ctrl</kbd><kbd>Space</kbd> {t('composer.hintHide')}
        </div>
      </div>
      {!open && <button type="button" className="sn-summon" onClick={show}>{t('composer.summon')} <kbd>Ctrl</kbd><kbd>Space</kbd></button>}
    </>
  )
}
