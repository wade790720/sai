import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { RuntimeHttpError, runtimeAboutYou, runtimeSaveAboutYou, runtimeSetAboutYouReading } from '../../../lib/runtimeApi'
import { Button } from '../../../components/Button'
import { Link } from '../../../components/Link'
import { Switch } from '../../../components/Switch'
import { MarkdownEditor } from './MarkdownEditor'

/** Where the note stands against the runtime. Only `dirty` waits for the 5-second pause. */
type Status = 'saved' | 'dirty' | 'saving' | 'failed' | 'conflict' | 'tooLong'

export const SAVE_PAUSE_MS = 5000
const SUGGESTED = ['personality', 'faith', 'beliefs', 'goals', 'manifest', 'movies'] as const

/** Characters as the runtime counts them (code points, not UTF-16 units). */
const chars = (s: string) => [...s].length

// Leaving 關於你 inside the app fires no beforeunload, and a refused save cannot run on the way out,
// so unsaved text also lives in this tab's sessionStorage. Storage may be blocked; the page works without it.
const draftKey = (tenant: string) => `sai.aboutYou.draft.${tenant}`
// Drafts offered back and not yet answered move here, newest last, so new typing (kept under the draft key)
// never replaces one. Each page open moves an unsaved draft onto this list; 恢復 or 捨棄 answers the newest.
const offeredKey = (key: string) => `${key}.offered`
const readOffers = (key: string): Draft[] => {
  let raw: string | null
  try { raw = sessionStorage.getItem(offeredKey(key)) } catch { return [] }
  if (raw === null) return []
  try {
    const list = JSON.parse(raw) as { v?: number; drafts?: unknown } | null
    if (list && Array.isArray(list.drafts)) {
      return list.drafts.filter((d): d is Draft => !!d && typeof (d as Draft).markdown === 'string')
    }
  } catch { /* fall through to the single-draft form */ }
  const one = readDraft(offeredKey(key))
  return one === null ? [] : [one]
}
/** False when storage refused the write, so the caller keeps the draft where it is. */
const writeOffers = (key: string, drafts: Draft[]): boolean => {
  try {
    if (drafts.length === 0) sessionStorage.removeItem(offeredKey(key))
    else sessionStorage.setItem(offeredKey(key), JSON.stringify({ v: 1, drafts }))
    return true
  } catch { return false }
}

/**
 * Unsaved text and the version it started from. `base_version_id` absent: not known (a draft stored as a
 * plain string before the base was kept), so restoring it can never save over another window unasked.
 */
type Draft = { markdown: string; base_version_id?: string | null }

const readDraft = (key: string): Draft | null => {
  let raw: string | null
  try { raw = sessionStorage.getItem(key) } catch { return null }
  if (raw === null) return null
  try {
    const d = JSON.parse(raw) as Partial<Draft> | null
    if (d && typeof d === 'object' && typeof d.markdown === 'string') {
      const base = d.base_version_id
      return typeof base === 'string' || base === null ? { markdown: d.markdown, base_version_id: base } : { markdown: d.markdown }
    }
  } catch { /* the old format: plain markdown */ }
  return { markdown: raw }
}
const writeDraft = (key: string, d: Draft) => { try { sessionStorage.setItem(key, JSON.stringify({ v: 1, ...d })) } catch { /* optional */ } }
const dropDraft = (key: string) => { try { sessionStorage.removeItem(key) } catch { /* optional */ } }

/**
 * 「你認識的你」: one free-form Markdown page per tenant. It saves after a 5-second pause, on blur and
 * when the page goes away; a save names the version it started from, so a second window cannot overwrite it.
 * While the text differs from the saved text, closing or reloading the tab asks the browser to confirm, and the
 * text is kept as a draft that the page offers back the next time it opens. The draft is never saved unasked:
 * restoring a draft that started from another version than the saved one opens the conflict choices.
 */
export function AboutYouNote() {
  const { t } = useTranslation('saiSelf')
  const [loaded, setLoaded] = useState<'loading' | 'failed' | 'ready'>('loading')
  const [value, setValue] = useState('')
  const [status, setStatus] = useState<Status>('saved')
  const [reading, setReading] = useState(true)
  const [maxChars, setMaxChars] = useState(20000)
  const [picked, setPicked] = useState(0)
  const [offer, setOffer] = useState<Draft | null>(null)
  // Timers and unload handlers read these, so they never see a stale render. `base` is the version the editor
  // text started from; undefined (not known) only comes from a restored draft and only in the conflict state.
  const live = useRef({ value: '', saved: '', base: null as string | null | undefined, status: 'saved' as Status, key: '', offer: null as Draft | null })
  const timer = useRef<number | null>(null)

  const show = (next: Status) => { live.current.status = next; setStatus(next) }

  /** The draft holds the editor text while it differs from the saved text. */
  const remember = useCallback(() => {
    const l = live.current
    if (!l.key) return
    if (l.value === l.saved) dropDraft(l.key)
    else writeDraft(l.key, l.base === undefined ? { markdown: l.value } : { markdown: l.value, base_version_id: l.base })
  }, [])

  /** Answers the offered draft shown now; the next older one, if any, is offered after it. */
  const answerOffer = () => {
    const key = live.current.key
    const rest = key ? readOffers(key).slice(0, -1) : []
    if (key) writeOffers(key, rest)
    const next = rest.length > 0 ? rest[rest.length - 1] : null
    live.current.offer = next; setOffer(next)
  }

  /**
   * `offerDraft`: on opening the page, a draft that differs from the saved page is offered back, never saved.
   * Loading the other window's version keeps an open offer: only 恢復 or 捨棄 answers it.
   */
  const load = useCallback(async (offerDraft: boolean) => {
    try {
      const data = await runtimeAboutYou()
      const md = data.note?.markdown ?? ''
      const key = draftKey(data.tenant_id)
      let pending = offerDraft ? null : live.current.offer
      if (offerDraft) {
        const offers = readOffers(key)
        const draft = readDraft(key)
        if (draft !== null && draft.markdown !== md) offers.push(draft)
        const kept = offers.filter((d) => d.markdown !== md)
        if (writeOffers(key, kept)) dropDraft(key)
        pending = kept.length > 0 ? kept[kept.length - 1] : null
      }
      live.current = { value: md, saved: md, base: data.note?.version_id ?? null, status: 'saved', key, offer: pending }
      remember()
      setValue(md); setOffer(pending); setReading(data.reading_enabled); setMaxChars(data.max_chars); setStatus('saved'); setLoaded('ready')
    } catch {
      setLoaded('failed')
    }
  }, [remember])
  useEffect(() => { void load(true) }, [load])

  const save = useCallback(async (keepalive = false) => {
    if (timer.current !== null) { window.clearTimeout(timer.current); timer.current = null }
    const l = live.current
    if (l.status === 'conflict' || l.status === 'saving' || l.status === 'tooLong' || l.base === undefined) return
    if (l.value === l.saved) { if (l.status !== 'saved') show('saved'); return }
    const sent = l.value
    show('saving')
    try {
      const res = await runtimeSaveAboutYou(sent, l.base, keepalive)
      live.current.saved = sent
      live.current.base = res.note?.version_id ?? live.current.base
      remember()
      show(live.current.value === sent ? 'saved' : 'dirty')
      if (live.current.value !== sent) timer.current = window.setTimeout(() => void save(), SAVE_PAUSE_MS)
    } catch (e) {
      const code = e instanceof RuntimeHttpError ? e.status : 0
      show(code === 409 ? 'conflict' : code === 413 ? 'tooLong' : 'failed')
    }
  }, [remember])

  const onChange = (md: string) => {
    live.current.value = md
    setValue(md)
    remember()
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
      // Stay in the conflict state so its choices can be tried again; a failed state here could not save.
      show('conflict')
    }
  }

  const restoreDraft = () => {
    const draft = live.current.offer
    // Restoring replaces the editor, so it waits until what was typed since opening is saved and no save runs.
    if (draft === null || live.current.value !== live.current.saved || live.current.status !== 'saved') return
    answerOffer()
    if (draft.base_version_id === live.current.base) { onChange(draft.markdown); return }
    // Another window saved since this text was written (or the draft does not say): ask, never save over it.
    live.current.value = draft.markdown
    live.current.base = draft.base_version_id
    setValue(draft.markdown)
    show('conflict')
    remember()
  }

  const discardDraft = () => { answerOffer(); remember() }

  const toggleReading = async () => {
    try {
      setReading((await runtimeSetAboutYouReading(!reading)).reading_enabled)
    } catch {
      setReading(reading)
    }
  }

  if (loaded === 'loading') return <p className="sn-g-empty">{t('loading')}</p>
  if (loaded === 'failed') return (
    <p className="sn-g-empty" role="alert">{t('note.loadFailed')} <Link onClick={() => { setLoaded('loading'); void load(true) }}>{t('note.retry')}</Link></p>
  )

  const count = chars(value)
  return (
    <div className="sn-note">
      <p className="sn-note-lead">{t('note.lead')}</p>
      <div className="sn-note-reading">
        <label className="sn-note-switch">
          <Switch checked={reading} onChange={() => void toggleReading()} />{t('note.reading')}
        </label>
        <small>{reading ? t('note.readingOn') : t('note.readingOff')}</small>
      </div>
      {offer !== null && (
        <div className="sn-note-draft" role="alert">
          <span>{t('note.draft.found')}</span>
          <Button onClick={restoreDraft} disabled={value !== live.current.saved || status !== 'saved'}>{t('note.draft.restore')}</Button>
          <Button variant="text" onClick={discardDraft}>{t('note.draft.discard')}</Button>
        </div>
      )}
      {value.trim() === '' && (
        <div className="sn-note-suggest" aria-label={t('note.suggestLabel')} role="group">
          <span>{t('note.suggestLead')}</span>
          {SUGGESTED.map((k) => (
            <Button key={k} onClick={() => { onChange(`## ${t(`note.suggest.${k}`)}`); setPicked((n) => n + 1) }}>{t(`note.suggest.${k}`)}</Button>
          ))}
        </div>
      )}
      <div className="sn-note-body" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) void save() }}>
        <MarkdownEditor value={value} onChange={onChange} focusEnd={picked} />
      </div>
      <div className="sn-note-foot">
        <span role="status" aria-live="polite" className={`sn-note-status is-${status}`}>{t(`note.status.${status}`, { max: maxChars.toLocaleString() })}</span>
        {status === 'failed' && <Button onClick={() => void save()}>{t('note.retry')}</Button>}
        {status === 'conflict' && (
          <>
            <Button onClick={() => void load(false)}>{t('note.loadOther')}</Button>
            <Button onClick={() => void keepMine()}>{t('note.keepMine')}</Button>
          </>
        )}
        <span className={`sn-note-count${count > maxChars ? ' is-over' : ''}`}>{t('note.count', { count: count.toLocaleString(), max: maxChars.toLocaleString() })}</span>
      </div>
    </div>
  )
}
