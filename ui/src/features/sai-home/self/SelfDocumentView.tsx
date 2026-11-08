import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  RuntimeHttpError,
  runtimeConfirmSelfItem,
  runtimeCorrectContext,
  runtimeDeleteContext,
  runtimeGenerateNarrative,
  runtimeRejectSelfItem,
  runtimeSelfDocument,
  runtimeUpdateNarrative,
  type SelfDocItem,
  type SelfDocSection,
  type SelfDocument,
} from '../../../lib/runtimeApi'
import { PALETTES, readTheme } from '../shell/orbitTheme'
import { useToast } from '../shell/Toast'
import { Evidence } from './Evidence'
import { reviewGroups } from './review'
import { itemBadge, narrativeParts, sectionId, type SelfTarget } from './model'
import '../growth/growth.css'
import './selfDocument.css'

/** PC-REVIEW-001: how many CANDIDATE items the review screen would list. */
const candidateCount = (doc: SelfDocument | null) => (doc ? reviewGroups(doc).reduce((n, g) => n + g.items.length, 0) : 0)

const codeOf = (e: unknown) => (e instanceof RuntimeHttpError ? e.code : null)

/**
 * "Sai 怎麼看我" (SELF-DOCUMENT-001): the Self items as a document, one section per category.
 * Edits land on items (a correction is a new declared item) or on the section's narrative, never on free text.
 */
export function SelfDocumentView({ target, onClose, onReview }: { target: SelfTarget; onClose: () => void; onReview?: () => void }) {
  const { t } = useTranslation('saiSelf')
  const { t: ts } = useTranslation('saiShell')
  const toast = useToast()
  const [doc, setDoc] = useState<SelfDocument | null>(null)
  const [failed, setFailed] = useState(false)
  const [showChanges, setShowChanges] = useState(false)
  const scrolled = useRef(false)

  const reload = useCallback(() => runtimeSelfDocument().then((d) => { setDoc(d); setFailed(false) }, () => setFailed(true)), [])
  useEffect(() => { void reload() }, [reload])

  // Open on the section the orbit named, once the document is there.
  useEffect(() => {
    if (!doc || scrolled.current || !target.category) return
    scrolled.current = true
    document.getElementById(sectionId(target.category))?.scrollIntoView({ block: 'start' })
  }, [doc, target.category])

  /** Run one action, then reload. Returns false when it failed (the toast already said so). */
  const act = useCallback(async (run: () => Promise<unknown>, done?: string, fail = 'item.failed') => {
    try {
      await run()
      if (done) toast(t(done))
      await reload()
      return true
    } catch {
      toast(t(fail))
      return false
    }
  }, [reload, t, toast])

  const pal = PALETTES[readTheme()]
  const route = doc?.route
  const routeLabel = !route ? t('narrative.routeNone')
    : t(route.external ? 'narrative.routeExternal' : 'narrative.route', { route: route.model ? `${route.provider} / ${route.model}` : route.provider })

  return (
    <div className="sn-g sn-self" style={{ ['--ce' as string]: pal.memory }}>
      <header className="sn-g-head sn-self-head">
        <div>
          <h1>{t('title')}</h1>
          <p>{t('subtitle')}</p>
        </div>
        <div className="sn-g-actions">
          {onReview && <button type="button" className="primary" onClick={onReview}>{t('review.open', { count: candidateCount(doc) })}</button>}
          <button type="button" aria-expanded={showChanges} onClick={() => setShowChanges((s) => !s)}>{t(showChanges ? 'changes.hide' : 'changes.show')}</button>
          <button type="button" onClick={onClose} aria-label={t('close')}>×</button>
        </div>
      </header>

      {failed && <p className="sn-g-empty" role="alert">{t('loadFailed')}</p>}
      {!doc && !failed && <p className="sn-g-empty">{t('loading')}</p>}

      {doc && showChanges && <ChangeList changes={doc.changes} />}

      {doc?.sections.map((s) => (
        <Section key={s.category} section={s} label={ts(`category.${s.category}`)} routeLabel={routeLabel} canGenerate={!!route}
          guessesOpen={!!target.guesses} act={act} />
      ))}
    </div>
  )
}

export type Act = (run: () => Promise<unknown>, done?: string, fail?: string) => Promise<boolean>

function Section({ section, label, routeLabel, canGenerate, guessesOpen, act }: {
  section: SelfDocSection; label: string; routeLabel: string; canGenerate: boolean; guessesOpen: boolean; act: Act
}) {
  const { t } = useTranslation('saiSelf')
  const { category, confirmed, candidates } = section
  const empty = confirmed.length === 0 && candidates.length === 0

  return (
    <section id={sectionId(category)} className="sn-g-card sn-self-sec" aria-labelledby={`${sectionId(category)}-h`}>
      <h3 id={`${sectionId(category)}-h`}>{label}</h3>

      <Narrative section={section} cited={confirmed} routeLabel={routeLabel} canGenerate={canGenerate} act={act} />

      {empty && <p className="sn-g-empty">{t('empty', { topic: t(`topic.${category}`) })}</p>}
      {confirmed.length > 0 && (
        <ol className="sn-self-items">
          {confirmed.map((item) => <Item key={item.id} item={item} act={act} />)}
        </ol>
      )}

      {candidates.length > 0 && (
        <details className="sn-self-guesses" open={guessesOpen}>
          <summary>{t('guesses.title', { count: candidates.length })}</summary>
          <p className="sn-g-note">{t('guesses.what')}</p>
          <ul className="sn-self-items">
            {candidates.map((item) => <Item key={item.id} item={item} act={act} guess />)}
          </ul>
        </details>
      )}
    </section>
  )
}

/** The section's narrative: Sai's short text with numbered cites, and the Owner's 更新 / 這樣對 / 改寫. `cited` numbers the cites. */
export function Narrative({ section, cited, routeLabel, canGenerate, act }: {
  section: SelfDocSection; cited: { id: string; title: string }[]; routeLabel: string; canGenerate: boolean; act: Act
}) {
  const { t } = useTranslation('saiSelf')
  const toast = useToast()
  const { category, narrative, confirmed } = section
  const [busy, setBusy] = useState(false)
  const [askOverwrite, setAskOverwrite] = useState(false)
  const [rewriting, setRewriting] = useState<string | null>(null)

  const generate = async (overwrite = false) => {
    setBusy(true)
    setAskOverwrite(false)
    try {
      const r = await runtimeGenerateNarrative(category, overwrite)
      if (r.dropped_sentences) toast(t('narrative.dropped', { count: r.dropped_sentences }))
      await act(async () => undefined)
    } catch (e) {
      const code = codeOf(e)
      if (code === 'owner_narrative_exists') setAskOverwrite(true)
      else toast(t(code === 'no_usable_narrative' ? 'narrative.none' : code === 'no_model_available' ? 'narrative.noModel' : 'narrative.failed'))
    }
    setBusy(false)
  }

  const badge = narrative ? (narrative.author === 'OWNER' ? 'OWNER' : narrative.lifecycle) : null
  return (
    <div className="sn-self-nar">
      <div className="sn-g-prop-top">
        <span className="sn-self-nar-label">{t('narrative.label')}</span>
        {badge && <span className={`sn-g-chip nb-${badge.toLowerCase()}`}>{t(`narrative.badge.${badge}`)}</span>}
      </div>
      {narrative && rewriting === null && (
        <p className="sn-self-nar-text">
          {narrativeParts(narrative.text, cited).map((p, i) => ('text' in p ? <span key={i}>{p.text}</span> : (
            <sup key={i} className="sn-self-cite" title={p.cite ? t('narrative.citeTitle', { title: cited[p.cite - 1].title }) : t('narrative.citeGone')}>
              {p.cite || '–'}
            </sup>
          )))}
        </p>
      )}
      {rewriting !== null ? (
        <form onSubmit={(e) => { e.preventDefault(); void act(() => runtimeUpdateNarrative(category, { text: rewriting }), 'narrative.saved').then((ok) => ok && setRewriting(null)) }}>
          <textarea className="sn-self-input" value={rewriting} maxLength={600} rows={4} aria-label={t('narrative.rewrite')} onChange={(e) => setRewriting(e.target.value)} />
          <div className="sn-g-actions">
            <button type="submit" className="primary" disabled={!rewriting.trim()}>{t('narrative.save')}</button>
            <button type="button" onClick={() => setRewriting(null)}>{t('narrative.cancel')}</button>
          </div>
        </form>
      ) : (
        <>
          {askOverwrite && <p className="sn-g-note" role="alert">{t('narrative.overwriteAsk')}</p>}
          <div className="sn-g-actions">
            {askOverwrite ? (
              <>
                <button type="button" className="primary" onClick={() => void generate(true)}>{t('narrative.overwrite')}</button>
                <button type="button" onClick={() => setAskOverwrite(false)}>{t('narrative.cancel')}</button>
              </>
            ) : (
              <>
                {confirmed.length > 0 && (
                  <button type="button" className={narrative ? '' : 'primary'} disabled={busy || !canGenerate} onClick={() => void generate()}>
                    {busy ? t('narrative.generating') : t(narrative ? 'narrative.update' : 'narrative.write')}
                  </button>
                )}
                {narrative && narrative.lifecycle === 'CANDIDATE' && (
                  <button type="button" className="primary" onClick={() => void act(() => runtimeUpdateNarrative(category, { confirm: true }), 'narrative.confirmed')}>{t('narrative.confirm')}</button>
                )}
                {/* Decision 3: with no narrative yet, the Owner may write the section first. */}
                <button type="button" onClick={() => setRewriting(narrative ? narrative.text.replace(/\[ctx_[0-9a-f]+\]/g, '') : '')}>
                  {t(narrative ? 'narrative.rewrite' : 'narrative.writeOwn')}
                </button>
              </>
            )}
          </div>
          {confirmed.length > 0 && <p className="sn-g-note">{routeLabel} · {t('narrative.rule')}</p>}
        </>
      )}
    </div>
  )
}

/** The change list of the last 30 days: added, corrected (with the old text), put away, crossed out. */
export function ChangeList({ changes }: { changes: SelfDocument['changes'] }) {
  const { t } = useTranslation('saiSelf')
  const { t: ts } = useTranslation('saiShell')
  return (
    <section className="sn-g-card" aria-label={t('changes.title')}>
      <h3>{t('changes.title')}</h3>
      {changes.length === 0 ? <p className="sn-g-empty">{t('changes.empty')}</p> : changes.map((c) => (
        <div key={`${c.item_id}:${c.kind}`} className="sn-g-row sn-self-change">
          <b>{c.at.slice(0, 10)}</b>
          <span className={`sn-g-chip ch-${c.kind}`}>{t(`changes.${c.kind}`)}</span>
          <p>
            <span className="sn-g-meta">{ts(`category.${c.category}`)} · </span>{c.content || c.title}
            {c.previous && <small className="sn-g-dim"> {t('changes.was', { text: c.previous.content || c.previous.title })}</small>}
          </p>
        </div>
      ))}
    </section>
  )
}

/** Where an item came from, in one line: its thread, its runs, or how it was written. */
export function sourceLine(t: (key: string, opts?: Record<string, unknown>) => string, src: SelfDocItem['source']): string {
  return src.thread_title ? t('item.sourceThread', { title: src.thread_title })
    : src.run_count ? t('item.sourceRuns', { count: src.run_count })
    : t(src.origin === 'INFERRED' ? 'item.sourceInferred' : 'item.sourceManual')
}

function Item({ item, act, guess = false }: { item: SelfDocItem; act: Act; guess?: boolean }) {
  const { t } = useTranslation('saiSelf')
  const [editing, setEditing] = useState<{ title: string; content: string } | null>(null)
  const badge = itemBadge(item)
  const src = item.source
  const line = sourceLine(t, src)

  if (editing) return (
    <li className="sn-self-item">
      <form onSubmit={(e) => {
        e.preventDefault()
        const title = editing.title.trim()
        void act(() => runtimeCorrectContext(item.id, editing.content.trim(), title && title !== item.title ? title : undefined), 'item.corrected')
          .then((ok) => ok && setEditing(null))
      }}>
        <label className="sn-self-field">{t('item.titleField')}
          <input className="sn-self-input" value={editing.title} onChange={(e) => setEditing({ ...editing, title: e.target.value })} />
        </label>
        <label className="sn-self-field">{t('item.contentField')}
          <textarea className="sn-self-input" rows={3} value={editing.content} onChange={(e) => setEditing({ ...editing, content: e.target.value })} />
        </label>
        <div className="sn-g-actions">
          <button type="submit" className="primary" disabled={!editing.content.trim()}>{t('item.save')}</button>
          <button type="button" onClick={() => setEditing(null)}>{t('item.cancel')}</button>
        </div>
      </form>
    </li>
  )

  return (
    <li className="sn-self-item">
      <div className="sn-g-prop-top">
        <b>{item.title}</b>
        <span className={`sn-g-chip ib-${badge}`}>{t(`item.badge.${badge}`)}</span>
      </div>
      {item.content && item.content !== item.title && <p>{item.content}</p>}
      <p className="sn-g-meta">{line}</p>
      <Evidence source={src} />
      {src.quote && (
        <details className="sn-self-quote">
          <summary>{t('item.quote')}</summary>
          <blockquote>「{src.quote}」</blockquote>
        </details>
      )}
      <div className="sn-g-actions">
        {guess && <button type="button" className="primary" onClick={() => void act(() => runtimeConfirmSelfItem(item.id), undefined, 'guesses.failed')}>{t('guesses.confirm')}</button>}
        {guess && <button type="button" onClick={() => void act(() => runtimeRejectSelfItem(item.id), undefined, 'guesses.failed')}>{t('guesses.notTrue')}</button>}
        <button type="button" aria-label={`${t('item.correct')}: ${item.title}`} onClick={() => setEditing({ title: item.title, content: item.content })}>✎ {t('item.correct')}</button>
        {!guess && <button type="button" onClick={() => void act(() => runtimeDeleteContext(item.id), 'item.archived')}>{t('item.archive')}</button>}
      </div>
    </li>
  )
}
