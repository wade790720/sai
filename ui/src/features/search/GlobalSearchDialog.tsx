import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { runtimeHighlights, runtimeKnowledgeSearch, runtimeListThreads, runtimeUniverse, type ConversationThread, type Excerpt, type KnowledgeCandidate } from '../../lib/runtimeApi'
import { candidateLabel, candidateNames } from '../knowledge-universe/candidateReview'
import { HOME_NEXT_PATH, highlightHref, threadHref } from '../sai-home/paths'
import { inSandbox } from '../sai-home/sandbox/mode'
import { excerptSource, videoHref } from '../sai-home/video/model'
import './global-search.css'

type Kind = 'page' | 'conversation' | 'highlight' | 'concept' | 'claim' | 'candidate'
type Hit = { key: string; label: string; kind: Kind; path: string; source?: string; editor?: string }

// DEV-DOCS-PORTAL-001: docs pages and headings join the Page group in a dev build only (a static condition).
// UIUX-FIX-COPY-001: page hits use the dock's names (one name per page).
const loadDocsIndex = import.meta.env.DEV ? () => import('../dev-docs/docsIndex') : null

/** Opens an editor link the way a click on an <a> would, so it can be observed (and stopped) like any link click. */
function openLink(href: string) {
  const a = document.createElement('a')
  a.href = href
  a.dataset.editorLink = ''
  document.body.appendChild(a)
  a.click()
  a.remove()
}

const KNOWLEDGE_KINDS: Record<string, Kind> = { CONCEPT: 'concept', CLAIM: 'claim' }

export function GlobalSearchDialog({ onClose }: { onClose: () => void }) {
  const { t, i18n } = useTranslation('common')
  const { t: th } = useTranslation('saiHighlight')
  const kindLabel = (kind: Kind) => (kind === 'highlight' ? th('search.group') : t(`search.${kind}`))
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const [candidates, setCandidates] = useState<KnowledgeCandidate[]>([])
  const [threads, setThreads] = useState<ConversationThread[]>([])
  const [highlights, setHighlights] = useState<Excerpt[]>([])
  const [knowledge, setKnowledge] = useState<{ q: string; hits: Hit[] }>({ q: '', hits: [] })
  const [docs, setDocs] = useState<{ hits: Hit[]; hint: string } | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const dialogRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null
    inputRef.current?.focus()
    let mounted = true
    void runtimeUniverse().then((view) => {
      if (mounted) setCandidates(view.candidates.filter((candidate) => candidate.governable !== false && candidate.status !== 'REJECTED'))
    }).catch(() => { /* Offline search still has pages. */ })
    void runtimeListThreads().then((list) => { if (mounted) setThreads(list) }).catch(() => { /* same */ })
    // shortcut: matches the newest 200 highlights in the browser; move to the runtime when people keep more.
    void runtimeHighlights({ limit: 200 }).then((list) => { if (mounted) setHighlights(list) }).catch(() => { /* same */ })
    if (loadDocsIndex && !inSandbox()) void loadDocsIndex().then((m) => { if (mounted) setDocs({ hits: m.docsHits().map((h) => ({ ...h, kind: 'page' })), hint: m.editorHint() }) }).catch(() => { /* Offline search still has pages. */ })
    return () => {
      mounted = false
      previous?.focus()
    }
  }, [])

  // Knowledge is matched by the runtime (lexical + CJK bigrams), so its hits are not re-filtered here.
  const trimmed = query.trim()
  useEffect(() => {
    if (trimmed.length < 2) return
    let current = true
    const timer = window.setTimeout(() => {
      void runtimeKnowledgeSearch(trimmed, 8).then((items) => {
        if (!current) return
        setKnowledge({ q: trimmed, hits: items.flatMap((item) => {
          const kind = KNOWLEDGE_KINDS[item.type]
          return kind ? [{
            key: `${kind}:${item.scope_id}:${item.bundle_id}:${item.object_id}`,
            label: item.title,
            kind,
            path: `${HOME_NEXT_PATH}?view=knowledge`,
          }] : []
        }) })
      }).catch(() => { if (current) setKnowledge({ q: trimmed, hits: [] }) })
    }, 200)
    return () => { current = false; window.clearTimeout(timer) }
  }, [trimmed])

  const hits = useMemo(() => {
    const pages: Hit[] = [
      { key: 'home', label: t('saiShell:nav.home'), kind: 'page', path: '/' },
      { key: 'knowledge', label: t('saiShell:nav.knowledge'), kind: 'page', path: `${HOME_NEXT_PATH}?view=knowledge` },
      // The /docs portal exists in a dev build only (DEV-DOCS-PORTAL-001).
      ...(import.meta.env.DEV ? [{ key: 'docs', label: t('saiShell:nav.docs'), kind: 'page' as const, path: '/docs' }] : []),
    ]
    const q = trimmed.toLocaleLowerCase()
    if (!q) return pages
    // Only hits for the current text count; an older answer is dropped.
    const found = knowledge.q === trimmed ? knowledge.hits : []
    const matches = (hit: Hit) => hit.label.toLocaleLowerCase().includes(q)
    const names = candidateNames(candidates)
    // KNOWLEDGE-SEED-001: search covers the Owner's runtime Knowledge only;
    // the K-002 prototype bundle is a test fixture and is not indexed.
    const candidateHits: Hit[] = candidates.map((candidate) => ({
      key: `candidate:${candidate.id}`,
      label: candidateLabel(candidate, names, i18n.language.startsWith('en')),
      kind: 'candidate',
      path: `${HOME_NEXT_PATH}?view=knowledge`,
    }))
    const threadHits: Hit[] = threads.map((thread) => ({
      key: `conversation:${thread.id}`,
      label: thread.title,
      kind: 'conversation',
      path: threadHref(thread.id),
    }))
    const highlightHits: Hit[] = highlights
      .filter((ex) => ex.quote.toLocaleLowerCase().includes(q) || ex.note.toLocaleLowerCase().includes(q))
      .slice(0, 6)
      .map((ex): Hit => {
        // A video highlight opens the in-Sai video page at its second; others open their card.
        const at = excerptSource(ex)
        return { key: `highlight:${ex.id}`, label: `“${ex.quote}”`, kind: 'highlight', path: at?.kind === 'video' ? videoHref(at.videoId, at.t) : highlightHref(ex.id) }
      })
    return [
      ...pages.filter(matches),
      ...(docs?.hits.filter(matches).slice(0, 8) ?? []),
      ...threadHits.filter(matches).slice(0, 6),
      ...highlightHits,
      ...found.filter((hit) => hit.kind === 'concept'),
      ...found.filter((hit) => hit.kind === 'claim'),
      ...candidateHits.filter(matches).slice(0, 6),
    ]
  }, [trimmed, candidates, threads, highlights, knowledge, docs, i18n.language, t])

  const openHit = (hit: Hit) => {
    navigate(hit.path)
    onClose()
  }

  const onKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      onClose()
    } else if (event.key === 'ArrowDown') {
      event.preventDefault()
      setActive((current) => Math.min(current + 1, Math.max(0, hits.length - 1)))
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      setActive((current) => Math.max(current - 1, 0))
    } else if (event.key === 'Enter' && event.target === inputRef.current && hits[activeIndex]) {
      event.preventDefault()
      const hit = hits[activeIndex]
      // Ctrl+Enter on a docs row opens the file at its line in the editor (dev build only).
      if ((event.ctrlKey || event.metaKey) && hit.editor) { openLink(hit.editor); onClose() }
      else openHit(hit)
    } else if (event.key === 'Tab') {
      const focusable = dialogRef.current?.querySelectorAll<HTMLElement>('input, button')
      if (focusable?.length) {
        const first = focusable[0]
        const last = focusable[focusable.length - 1]
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
      }
    }
  }

  // Knowledge results arrive late; keep the highlight on a real row.
  const activeIndex = Math.min(active, Math.max(0, hits.length - 1))

  return (
    <div className="sai-search__backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <div ref={dialogRef} className="sai-search" role="dialog" aria-modal="true" aria-label={t('search.title')} onKeyDown={onKeyDown}>
        <div className="sai-search__top">
          <span aria-hidden="true"><svg viewBox="-10 -10 20 20" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round"><path d="M-7,-2 a5,5 0 1 0 10,0 a5,5 0 1 0 -10,0 M1.6,1.6 L7,7" /></svg></span>
          <input ref={inputRef} type="search" value={query} onChange={(event) => { setQuery(event.target.value); setActive(0) }} placeholder={t('search.placeholderAll')} aria-label={t('search.title')} role="combobox" aria-autocomplete="list" aria-expanded={hits.length > 0} aria-controls="sai-search-results" aria-activedescendant={hits[activeIndex] ? `sai-search-hit-${activeIndex}` : undefined} />
          <button type="button" onClick={onClose} aria-label={t('actions.close')}>Esc</button>
        </div>
        <p className="sai-search__hint">{t('search.scopeAll')}</p>
        <ul id="sai-search-results" className="sai-search__results" role="listbox">
          {hits.length ? hits.map((hit, index) => (
            <li key={hit.key} id={`sai-search-hit-${index}`} role="option" aria-selected={index === activeIndex}>
              {hit.kind !== hits[index - 1]?.kind && <span className="sai-search__group" aria-hidden="true">{kindLabel(hit.kind)}</span>}
              <button type="button" className={index === activeIndex ? 'is-active' : ''} onMouseEnter={() => setActive(index)} onClick={() => openHit(hit)} aria-label={`${kindLabel(hit.kind)} · ${hit.label}`}>
                <span>{hit.label}</span>
                {hit.source && <code className="sai-search__source">{hit.source}</code>}
              </button>
            </li>
          )) : <li className="sai-search__empty">{t('search.empty')}</li>}
        </ul>
        <p className="sai-search__footer">↑ ↓ {t('search.choose')} · Enter {t('search.open')}{docs && <> · Ctrl+Enter {docs.hint}</>} · Esc {t('actions.close')}</p>
      </div>
    </div>
  )
}
