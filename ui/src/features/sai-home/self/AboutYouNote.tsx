import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { RuntimeHttpError, runtimeAboutYou, runtimeSaveAboutYou, runtimeSetAboutYouReading } from '../../../lib/runtimeApi'
import { MarkdownEditor } from './MarkdownEditor'

/** Where the note stands against the runtime. Only `dirty` waits for the 5-second pause. */
type Status = 'saved' | 'dirty' | 'saving' | 'failed' | 'conflict' | 'tooLong'

export const SAVE_PAUSE_MS = 5000
const SUGGESTED = ['personality', 'faith', 'beliefs', 'goals', 'manifest', 'movies'] as const

/** Characters as the runtime counts them (code points, not UTF-16 units). */
const chars = (s: string) => [...s].length

/**
 * 「你認識的你」: one free-form Markdown page per tenant. It saves after a 5-second pause, on blur and
 * when the page goes away; a save names the version it started from, so a second window cannot overwrite it.
 * While the text differs from the saved text, closing or reloading the tab asks the browser to confirm.
 */
export function AboutYouNote() {
  const { t } = useTranslation('saiSelf')
  const [loaded, setLoaded] = useState<'loading' | 'failed' | 'ready'>('loading')
  const [value, setValue] = useState('')
  const [status, setStatus] = useState<Status>('saved')
  const [reading, setReading] = useState(true)
  const [maxChars, setMaxChars] = useState(20000)
  const [picked, setPicked] = useState(0)
  // Timers and unload handlers read these, so they never see a stale render.
  const live = useRef({ value: '', saved: '', base: null as string | null, status: 'saved' as Status })
  const timer = useRef<number | null>(null)

  const show = (next: Status) => { live.current.status = next; setStatus(next) }

  const load = useCallback(async () => {
    try {
      const data = await runtimeAboutYou()
      const md = data.note?.markdown ?? ''
      live.current = { value: md, saved: md, base: data.note?.version_id ?? null, status: 'saved' }
      setValue(md); setReading(data.reading_enabled); setMaxChars(data.max_chars); setStatus('saved'); setLoaded('ready')
    } catch {
      setLoaded('failed')
    }
  }, [])
  useEffect(() => { void load() }, [load])

  const save = useCallback(async (keepalive = false) => {
    if (timer.current !== null) { window.clearTimeout(timer.current); timer.current = null }
    const l = live.current
    if (l.status === 'conflict' || l.status === 'saving' || l.status === 'tooLong') return
    if (l.value === l.saved) { if (l.status !== 'saved') show('saved'); return }
    const sent = l.value
    show('saving')
    try {
      const res = await runtimeSaveAboutYou(sent, l.base, keepalive)
      live.current.saved = sent
      live.current.base = res.note?.version_id ?? live.current.base
      show(live.current.value === sent ? 'saved' : 'dirty')
      if (live.current.value !== sent) timer.current = window.setTimeout(() => void save(), SAVE_PAUSE_MS)
    } catch (e) {
      const code = e instanceof RuntimeHttpError ? e.status : 0
      show(code === 409 ? 'conflict' : code === 413 ? 'tooLong' : 'failed')
    }
  }, [])

  const onChange = (md: string) => {
    live.current.value = md
    setValue(md)
    if (live.current.status === 'conflict') return
    if (chars(md) > maxChars) { show('tooLong'); return }
    show(md === live.current.saved ? 'saved' : 'dirty')
    if (timer.current !== null) window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => void save(), SAVE_PAUSE_MS)
  }

  // Leaving the page (closing the tab, reloading, or leaving 關於你) saves what is unsaved. A save that is
  // running, refused or too large for a keepalive request may not land, so the browser asks first.
  useEffect(() => {
    const flush = () => void save(true)
    const hidden = () => { if (document.visibilityState === 'hidden') flush() }
    const confirmLeave = (e: BeforeUnloadEvent) => {
      if (live.current.value === live.current.saved) return
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', confirmLeave)
    window.addEventListener('pagehide', flush)
    document.addEventListener('visibilitychange', hidden)
    return () => {
      window.removeEventListener('beforeunload', confirmLeave)
      window.removeEventListener('pagehide', flush)
      document.removeEventListener('visibilitychange', hidden)
      flush()
    }
  }, [save])

  /** Keep my text: save it on top of the version the other window wrote. */
  const keepMine = async () => {
    try {
      const data = await runtimeAboutYou()
      live.current.base = data.note?.version_id ?? null
      live.current.saved = data.note?.markdown ?? ''
      show('dirty')
      await save()
    } catch {
      show('failed')
    }
  }

  const toggleReading = async () => {
    try {
      setReading((await runtimeSetAboutYouReading(!reading)).reading_enabled)
    } catch {
      setReading(reading)
    }
  }

  if (loaded === 'loading') return <p className="sn-g-empty">{t('loading')}</p>
  if (loaded === 'failed') return (
    <p className="sn-g-empty" role="alert">{t('note.loadFailed')} <button type="button" onClick={() => { setLoaded('loading'); void load() }}>{t('note.retry')}</button></p>
  )

  const count = chars(value)
  return (
    <div className="sn-note">
      <p className="sn-note-lead">{t('note.lead')}</p>
      <div className="sn-note-reading">
        <button type="button" role="switch" aria-checked={reading} className="sn-note-switch" onClick={() => void toggleReading()}>
          <i aria-hidden />{t('note.reading')}
        </button>
        <small>{reading ? t('note.readingOn') : t('note.readingOff')}</small>
      </div>
      {value.trim() === '' && (
        <div className="sn-note-suggest" aria-label={t('note.suggestLabel')} role="group">
          <span>{t('note.suggestLead')}</span>
          {SUGGESTED.map((k) => (
            <button key={k} type="button" onClick={() => { onChange(`## ${t(`note.suggest.${k}`)}`); setPicked((n) => n + 1) }}>{t(`note.suggest.${k}`)}</button>
          ))}
        </div>
      )}
      <div className="sn-note-body" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) void save() }}>
        <MarkdownEditor value={value} onChange={onChange} focusEnd={picked} />
      </div>
      <div className="sn-note-foot">
        <span role="status" aria-live="polite" className={`sn-note-status is-${status}`}>{t(`note.status.${status}`, { max: maxChars.toLocaleString() })}</span>
        {status === 'failed' && <button type="button" onClick={() => void save()}>{t('note.retry')}</button>}
        {status === 'conflict' && (
          <>
            <button type="button" onClick={() => void load()}>{t('note.loadOther')}</button>
            <button type="button" onClick={() => void keepMine()}>{t('note.keepMine')}</button>
          </>
        )}
        <span className={`sn-note-count${count > maxChars ? ' is-over' : ''}`}>{t('note.count', { count: count.toLocaleString(), max: maxChars.toLocaleString() })}</span>
      </div>
    </div>
  )
}
