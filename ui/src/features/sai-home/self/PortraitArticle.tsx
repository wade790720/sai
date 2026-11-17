import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import {
  RuntimeHttpError, runtimeAnswerPortraitProposal, runtimeEditPortraitSection, runtimePortrait, runtimeRefreshPortrait,
  type Portrait, type PortraitSection, type PortraitSentence, type PortraitState,
} from '../../../lib/runtimeApi'
import { Badge } from '../../../components/Badge'
import { Button } from '../../../components/Button'
import { Input } from '../../../components/Input'
import { Link } from '../../../components/Link'
import { Textarea } from '../../../components/Textarea'
import { useHighlights } from '../highlight/HighlightStore'
import { useToast } from '../../../components/Toast'
import { ITEM_BADGE, localDate } from './model'

const POLL_MS = 1500

/**
 * 「Sai 認識的你」 as an article Sai writes (ADR-120). Each sentence opens its sources; each section can be
 * rewritten by the person and then stays theirs. `basis(section)` draws the section's 依據 (its claims).
 */
export function PortraitArticle({ basis, onOpenNote, onOpenSettings, onStart, onChange, onPortrait }: {
  basis: (section: PortraitSection) => ReactNode
  onOpenNote?: () => void
  /** The shell's own way to Settings; without one, ?view=settings. */
  onOpenSettings?: () => void
  onStart?: () => void
  /** The article changed (a write ended): the claims under it may have changed too. */
  onChange?: () => void
  onPortrait?: (portrait: Portrait | null) => void
}) {
  const { t, i18n } = useTranslation('saiSelf')
  const toast = useToast()
  const [, setParams] = useSearchParams()
  const [state, setState] = useState<PortraitState | null>(null)
  const [failed, setFailed] = useState(false)
  const opened = useRef(false)
  const wasRunning = useRef(false)

  const load = useCallback(async () => {
    try {
      const next = await runtimePortrait()
      setState(next)
      setFailed(false)
      if (wasRunning.current && !next.running) onChange?.()
      wasRunning.current = next.running
      return next
    } catch {
      setFailed(true)
      return null
    }
  }, [onChange])

  const refresh = useCallback(async (trigger: 'open' | 'button') => {
    try {
      const res = await runtimeRefreshPortrait(trigger, i18n.language)
      if (!res.started && trigger === 'button') toast(t(`portrait.reason.${res.reason ?? 'unchanged'}`))
    } catch (e) {
      const code = e instanceof RuntimeHttpError ? e.code : null
      if (trigger === 'button') toast(t(code === 'portrait_off' ? 'portrait.off' : code === 'no_model_available' ? 'portrait.noModel' : code === 'portrait_running' ? 'portrait.running' : 'portrait.failed'), 'error')
    }
    wasRunning.current = true
    await load()
  }, [i18n.language, load, t, toast])

  // The first time the tab opens with no article and something to write from, Sai writes the first version.
  useEffect(() => {
    void load().then((s) => {
      if (s && !s.portrait && s.enabled && s.route && s.has_material && !s.running && !opened.current) {
        opened.current = true
        void refresh('open')
      }
    })
  }, [load, refresh])

  const portraitNow = state?.portrait ?? null
  useEffect(() => { onPortrait?.(portraitNow) }, [portraitNow, onPortrait])

  useEffect(() => {
    if (!state?.running) return
    const id = window.setInterval(() => void load(), POLL_MS)
    return () => window.clearInterval(id)
  }, [state?.running, load])

  if (failed && !state) return <p className="sn-g-empty" role="alert">{t('portrait.loadFailed')}</p>
  if (!state) return null

  const route = state.route
  const routeText = !route ? t('portrait.routeNone')
    : t(route.external ? 'portrait.routeExternal' : 'portrait.route', { route: route.model ? `${route.provider} / ${route.model}` : route.provider })
  const openSettings = onOpenSettings ?? (() => setParams((p) => { p.set('view', 'settings'); return p }))
  const portrait = state.portrait
  const lastFailed = state.last_run && state.last_run.outcome !== 'written' ? state.last_run : null

  return (
    <section className="sn-portrait" aria-label={t('portrait.label')}>
      <p className="sn-portrait-lead">
        {t(state.reading_page ? 'portrait.readsWithPage' : 'portrait.reads')} {routeText}{' '}
        <Link onClick={openSettings}>{t('portrait.settings')}</Link>
      </p>

      {!state.enabled && (
        <p className="sn-portrait-note" role="status">{t('portrait.off')}{' '}
          <Link onClick={openSettings}>{t('portrait.settings')}</Link>
        </p>
      )}
      {state.enabled && !route && <p className="sn-portrait-note" role="status">{t('portrait.noModel')}</p>}
      {state.running && <p className="sn-portrait-note" role="status" aria-live="polite">{t('portrait.writing')}</p>}
      {!state.running && lastFailed && (
        <p className="sn-portrait-note is-warn" role="status">
          {t(lastFailed.outcome === 'all_dropped' ? 'portrait.allDropped' : 'portrait.lastFailed', { date: localDate(lastFailed.at) })}
        </p>
      )}

      {!portrait && !state.running && state.enabled && !state.has_material && (
        <div className="sn-g-card sn-portrait-empty">
          <p className="sn-g-empty">{t('portrait.empty')}</p>
          <div className="sn-g-actions">
            {onOpenNote && <Button variant="primary" onClick={onOpenNote}>{t('portrait.toNote')}</Button>}
            {onStart && <Button onClick={onStart}>{t('model.start')}</Button>}
          </div>
        </div>
      )}

      {portrait && (
        <article className="sn-portrait-article">
          <header className="sn-portrait-head">
            <h2>{portrait.title || t('portrait.untitled')}</h2>
            <div className="sn-portrait-meta">
              <span>{t('portrait.updated', { date: localDate(portrait.updated_at) })}</span>
              <Button disabled={state.running || !state.enabled} onClick={() => void refresh('button')}>{t('portrait.refresh')}</Button>
            </div>
          </header>
          {portrait.sections.map((section) => (
            <PortraitSectionView key={section.id} section={section} basis={basis(section)}
              onSaved={(next) => setState((s) => (s ? { ...s, portrait: next } : s))} onStale={() => void load()} />
          ))}
        </article>
      )}
      {!portrait && state.enabled && route && state.has_material && !state.running && (
        <div className="sn-g-actions"><Button onClick={() => void refresh('button')}>{t('portrait.refresh')}</Button></div>
      )}
    </section>
  )
}

function PortraitSectionView({ section, basis, onSaved, onStale }: {
  section: PortraitSection; basis: ReactNode; onSaved: (p: NonNullable<PortraitState['portrait']>) => void; onStale: () => void
}) {
  const { t } = useTranslation('saiSelf')
  const toast = useToast()
  const [editing, setEditing] = useState<{ heading: string; text: string } | null>(null)
  const body = section.author === 'USER' ? section.text : section.sentences.map((s) => s.text).join('')

  const run = async (call: () => Promise<NonNullable<PortraitState['portrait']>>, done: string) => {
    try {
      onSaved(await call())
      toast(t(done))
      return true
    } catch (e) {
      const code = e instanceof RuntimeHttpError ? e.code : null
      toast(t(code === 'section_conflict' ? 'portrait.conflict' : code === 'too_long' ? 'portrait.tooLong' : 'portrait.saveFailed'), 'error')
      if (code === 'section_conflict') onStale()
      return false
    }
  }

  return (
    <section className="sn-portrait-sec" id={`portrait-section-${section.id}`} aria-label={section.heading}>
      <div className="sn-portrait-sec-head">
        <h3>{section.heading}</h3>
        {section.author === 'USER' && <Badge {...ITEM_BADGE.said}>{t('portrait.yours')}</Badge>}
        {editing === null && <Link onClick={() => setEditing({ heading: section.heading, text: body })}>{t('portrait.edit')}</Link>}
      </div>
      {editing !== null ? (
        <form onSubmit={(e) => {
          e.preventDefault()
          void run(() => runtimeEditPortraitSection(section.id, editing.heading.trim(), editing.text.trim(), section.rev), 'portrait.saved')
            .then((ok) => ok && setEditing(null))
        }}>
          <label className="sn-self-field">{t('portrait.headingField')}
            <Input className="sn-self-input" value={editing.heading} onChange={(e) => setEditing({ ...editing, heading: e.target.value })} />
          </label>
          <label className="sn-self-field">{t('portrait.textField')}
            <Textarea className="sn-self-input" rows={5} autoFocus value={editing.text} onChange={(e) => setEditing({ ...editing, text: e.target.value })} />
          </label>
          <p className="sn-g-meta">{t('portrait.editNote')}</p>
          <div className="sn-g-actions">
            <Button type="submit" variant="primary" disabled={!editing.text.trim()}>{t('portrait.save')}</Button>
            <Button variant="text" onClick={() => setEditing(null)}>{t('item.cancel')}</Button>
          </div>
        </form>
      ) : section.author === 'USER' ? (
        <p className="sn-portrait-text">{section.text}</p>
      ) : (
        <p className="sn-portrait-text">{section.sentences.map((s) => <SentenceView key={s.id} sentence={s} />)}</p>
      )}
      {section.proposal && editing === null && (
        <div className="sn-portrait-proposal" role="group" aria-label={t('portrait.proposal')}>
          <b>{t('portrait.proposal')}</b>
          <p>{section.proposal.text}</p>
          <div className="sn-g-actions">
            <Button variant="primary" onClick={() => void run(() => runtimeAnswerPortraitProposal(section.id, 'accept', section.rev), 'portrait.accepted')}>{t('portrait.accept')}</Button>
            <Button onClick={() => void run(() => runtimeAnswerPortraitProposal(section.id, 'dismiss', section.rev), 'portrait.dismissed')}>{t('portrait.dismiss')}</Button>
          </div>
        </div>
      )}
      {basis}
    </section>
  )
}

function SentenceView({ sentence }: { sentence: PortraitSentence }) {
  const { t } = useTranslation('saiSelf')
  const { openSource } = useHighlights()
  const [open, setOpen] = useState(false)
  const label = sentence.basis === 'GUESS' ? 'guess' : sentence.basis === 'SELF_PAGE' ? 'selfPage' : null
  return (
    <span className={`sn-portrait-sentence${open ? ' is-open' : ''}`} data-basis={sentence.basis}>
      <Link variant="plain" className="sn-portrait-say" aria-expanded={open} onClick={() => setOpen((v) => !v)}>{sentence.text}</Link>
      {label && <Badge {...ITEM_BADGE[label === 'guess' ? 'inferred' : 'said']}>{t(`portrait.basis.${label}`)}</Badge>}
      {open && (
        <span className="sn-portrait-sources" role="group" aria-label={t('portrait.sources')}>
          {sentence.cites.map((c, i) => (
            <span key={i} className="sn-portrait-source">
              {c.kind === 'pc' && <>{t('portrait.cite.pc')}{c.title}：{c.content}</>}
              {c.kind === 'msg' && (
                <>
                  {t('portrait.cite.msg', { date: localDate(c.at), title: c.thread_title })}「{c.text}」{' '}
                  <Link onClick={() => openSource({ thread_id: c.thread_id, message_id: c.id })}>{t('item.evidence.open')}</Link>
                </>
              )}
              {c.kind === 'page' && <>{t('portrait.cite.page')}「{c.quote}」</>}
            </span>
          ))}
        </span>
      )}
    </span>
  )
}
