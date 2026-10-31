import { useEffect, useLayoutEffect, useRef, useState, type DragEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { ResearchLive, ResearchSwitch } from '../../home/ResearchPanel'
import { linkChip } from './composerLinks'
import { pickedPath, type Picked } from '../collection/model'
import { pickedFromDrop } from '../collection/useCollectionImport'

/** INTAKE-COLLECTION-001: what a drop may hold; the runtime still decides per file. */
const COLLECTION_ACCEPT = '.html,.htm,.pdf,.md,.markdown,.txt,.zip,.jpg,.jpeg,.png,.webp'

/** Auto-grow bounds: one line up to about eight, then the textarea scrolls inside. */
const MIN_H = 22
const MAX_H = 184

/**
 * The V4 home composer. Enter sends the text to a new conversation, Shift+Enter breaks a line; Ctrl+Space hides or shows it.
 * A link on its own also offers a chip (VIDEO-URL-ENTRY): the video page, or reading the page into Sources; Enter still sends it as typed.
 * Files, a folder or a zip (picked or dropped) become one collection import (INTAKE-COLLECTION-001).
 */
export function HomeComposer({ onSend, onVideo, onRead, onFiles, onFocusChange, disabled }: {
  onSend: (text: string) => void
  onVideo: (videoId: string) => void
  onRead: (url: string) => void
  onFiles: (files: Picked[]) => void
  onFocusChange: (focused: boolean) => void
  disabled: boolean
}) {
  const { t } = useTranslation('saiShell')
  const [text, setText] = useState('')
  const [open, setOpen] = useState(true)
  const [focused, setFocused] = useState(false)
  const input = useRef<HTMLTextAreaElement>(null)
  const filePick = useRef<HTMLInputElement>(null)
  const folderPick = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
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

  // Hidden while the answer card shows: an unmount sends no blur, so the orb would stay attentive.
  useEffect(() => () => onFocusChange(false), [onFocusChange])

  useLayoutEffect(() => {
    const el = input.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(Math.max(el.scrollHeight, MIN_H), MAX_H)}px`
    el.style.overflowY = el.scrollHeight > MAX_H ? 'auto' : 'hidden'
  }, [text])

  const send = () => {
    const q = text.trim()
    if (!q || disabled) return
    onSend(q)
    setText('')
  }
  const focus = (on: boolean) => { setFocused(on); onFocusChange(on) }
  const picked = (list: FileList | null) => {
    const files = [...(list ?? [])].map((file) => ({ file, path: pickedPath(file) }))
    if (files.length) onFiles(files)
  }
  const dropped = (e: DragEvent) => {
    e.preventDefault()
    setDragging(false)
    void pickedFromDrop(e.dataTransfer).then((files) => { if (files.length) onFiles(files) })
  }
  const chip = linkChip(text)
  const takeChip = () => {
    if (!chip) return
    if (chip.kind === 'video') onVideo(chip.id)
    else onRead(chip.url)
    setText('')
  }

  return (
    <>
      <div className={`sn-composer ${open ? 'open' : ''} ${focused ? 'focused' : ''}`} inert={!open}>
        <form className={`c-box ${dragging ? 'dragging' : ''}`} onSubmit={(e) => { e.preventDefault(); send() }}
          onDragOver={(e) => { if (!disabled && e.dataTransfer.types.includes('Files')) { e.preventDefault(); setDragging(true) } }}
          onDragLeave={() => setDragging(false)}
          onDrop={dropped}>
          <ResearchLive />
          {chip && (
            <div className="c-chips">
              <button type="button" onClick={takeChip}>{chip.kind === 'video' ? '\u25B6 ' : '\u2913 '}{t(chip.kind === 'video' ? 'composer.openVideo' : 'composer.readSource')}</button>
              <span>{t('composer.orSend')}</span>
            </div>
          )}
          <div className="c-row">
            <span className={`c-orb ${disabled ? 'busy' : ''}`} aria-hidden />
            <textarea
              ref={input}
              rows={1}
              value={text}
              onChange={(e) => setText(e.target.value)}
              onFocus={() => focus(true)}
              onBlur={() => focus(false)}
              onCompositionStart={() => { composing.current = true }}
              onCompositionEnd={() => { composing.current = false }}
              onKeyDown={(e) => {
                // A CJK IME reports isComposing (or keyCode 229) while its candidate window is open.
                if (composing.current || e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229) return
                if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() }
                else if (e.key === 'Escape') { if (text) setText(''); else hide() }
              }}
              placeholder={t('composer.placeholder')}
              aria-label={t('composer.placeholder')}
            />
          </div>
          <div className="c-tools">
            <button type="button" className="c-add" onClick={() => filePick.current?.click()} disabled={disabled}>{t('composer.addFiles')}</button>
            <button type="button" className="c-add" onClick={() => folderPick.current?.click()} disabled={disabled}>{t('composer.addFolder')}</button>
            <input ref={filePick} type="file" multiple hidden accept={COLLECTION_ACCEPT} data-testid="composer-files"
              onChange={(e) => { picked(e.target.files); e.target.value = '' }} />
            {/* webkitdirectory is not a React input attribute; spread as a plain one. */}
            <input ref={folderPick} type="file" hidden data-testid="composer-folder" {...{ webkitdirectory: '' }}
              onChange={(e) => { picked(e.target.files); e.target.value = '' }} />
            <ResearchSwitch disabled={disabled} />
            <button type="submit" className="c-send" disabled={!text.trim() || disabled} aria-label={t('composer.send')}>↑</button>
          </div>
        </form>
        <div className="c-foot">
          <kbd>Enter</kbd> {t('composer.hintSend')} · <kbd>Shift</kbd><kbd>Enter</kbd> {t('composer.hintNewline')} · <kbd>Ctrl</kbd><kbd>K</kbd> {t('composer.hintSearch')} · <kbd>Ctrl</kbd><kbd>Space</kbd> {t('composer.hintHide')}
        </div>
      </div>
      {!open && <button type="button" className="sn-summon" onClick={show}>{t('composer.summon')} <kbd>Ctrl</kbd><kbd>Space</kbd></button>}
    </>
  )
}
