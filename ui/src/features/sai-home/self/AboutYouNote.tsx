import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { RuntimeHttpError, runtimeAboutYou, runtimeSaveAboutYou, runtimeSetAboutYouReading } from '../../../lib/runtimeApi'
import { Button } from '../../../components/Button'
import { Link } from '../../../components/Link'
import { Switch } from '../../../components/Switch'
import { MarkdownEditor } from './MarkdownEditor'

type Status = 'saved' | 'dirty' | 'saving' | 'failed' | 'conflict' | 'tooLong'

export const SAVE_PAUSE_MS = 5000
export const DRAFT_PAUSE_MS = 300
const SUGGESTED = ['personality', 'faith', 'beliefs', 'goals', 'manifest', 'movies'] as const

const chars = (s: string) => [...s].length

// In-app navigation fires no beforeunload, so unsaved text also lives in sessionStorage, which may be blocked.
const draftKey = (tenant: string) => `sai.aboutYou.draft.${tenant}`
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
const writeOffers = (key: string, drafts: Draft[]): boolean => {
  try {
    if (drafts.length === 0) sessionStorage.removeItem(offeredKey(key))
    else sessionStorage.setItem(offeredKey(key), JSON.stringify({ v: 1, drafts }))
    return true
  } catch { return false }
}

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
  const live = useRef({ value: '', saved: '', base: null as string | null | undefined, status: 'saved' as Status, key: '', offer: null as Draft | null })
  const timer = useRef<number | null>(null)
  const draftTimer = useRef<number | null>(null)

  const show = (next: Status) => { live.current.status = next; setStatus(next) }

  const remember = useCallback(() => {
    const l = live.current
    if (!l.key) return
    if (l.value === l.saved) dropDraft(l.key)
    else writeDraft(l.key, l.base === undefined ? { markdown: l.value } : { markdown: l.value, base_version_id: l.base })
  }, [])
  // The draft can be 20k characters: write it after a short pause, not on every keystroke.
  const rememberSoon = () => {
    if (draftTimer.current !== null) window.clearTimeout(draftTimer.current)
    draftTimer.current = window.setTimeout(() => { draftTimer.current = null; remember() }, DRAFT_PAUSE_MS)
  }
  const flushDraft = useCallback(() => {
    if (draftTimer.current === null) return
    window.clearTimeout(draftTimer.current)
    draftTimer.current = null
    remember()
  }, [remember])

  const answerOffer = () => {
    const key = live.current.key
    const rest = key ? readOffers(key).slice(0, -1) : []
    if (key) writeOffers(key, rest)
    const next = rest.length > 0 ? rest[rest.length - 1] : null
    live.current.offer = next; setOffer(next)
  }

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
    rememberSoon()
    if (live.current.status === 'conflict') return
    if (chars(md) > maxChars) { show('tooLong'); return }
    show(md === live.current.saved ? 'saved' : 'dirty')
    if (timer.current !== null) window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => void save(), SAVE_PAUSE_MS)
  }

  useEffect(() => {
    const flush = () => { flushDraft(); void save(true) }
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
  }, [save, flushDraft])

  const keepMine = async () => {
    try {
      const data = await runtimeAboutYou()
      live.current.base = data.note?.version_id ?? null
      live.current.saved = data.note?.markdown ?? ''
      show('dirty')
      await save()
    } catch {
      show('conflict')
    }
  }

  const restoreDraft = () => {
    const draft = live.current.offer
    if (draft === null || live.current.value !== live.current.saved || live.current.status !== 'saved') return
    answerOffer()
    if (draft.base_version_id === live.current.base) { onChange(draft.markdown); return }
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
