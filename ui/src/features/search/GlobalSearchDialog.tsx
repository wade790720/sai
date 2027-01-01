import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { runtimeKnowledgeSearch, runtimeLibrary, runtimeLibrarySources, runtimeListThreads, runtimeUniverse, type ConversationThread, type KnowledgeCandidate } from '../../lib/runtimeApi'
import { candidateLabel, candidateNames } from '../knowledge-universe/candidateReview'
import { HOME_NEXT_PATH, threadHref } from '../sai-home/paths'
import type { LibrarySource } from '../sai-home/knowledge/library/model'
import { routeKey } from '../v84/library/model'
import { proposalRoutes } from './proposalRoute'
import { apartByDetail } from './sameTitle'
import { DialogShell } from '../../components/layout'
import { Button } from '../../components/Button'
import { cx } from '../../components/cx'
import { Input } from '../../components/Input'
import { RowButton } from '../../components/RowButton'
import { DEV_MODE } from '../../lib/devMode'
import './global-search.css'

type Kind = 'page' | 'region' | 'source' | 'conversation' | 'concept' | 'candidate'
/** `detail`: what tells this row from another with the same label. */
type Hit = { key: string; label: string; detail?: string; kind: Kind; path: string; source?: string; editor?: string }

const loadDocsIndex = DEV_MODE ? () => import('../dev-docs/docsIndex') : null

function openLink(href: string) {
  const a = document.createElement('a')
  a.href = href
  a.dataset.editorLink = ''
  document.body.appendChild(a)
  a.click()
  a.remove()
}

export function GlobalSearchDialog({ onClose }: { onClose: () => void }) {
  const { t, i18n } = useTranslation('common')
  const kindLabel = (kind: Kind) => t(`search.${kind}`)
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  // The picked row by key, so results that arrive later and shift the rows do not change what Enter opens.
  const [activeKey, setActiveKey] = useState<string | null>(null)
  const [candidates, setCandidates] = useState<KnowledgeCandidate[]>([])
  const [threads, setThreads] = useState<ConversationThread[]>([])
  const [regions, setRegions] = useState<{ id: string; name: string }[]>([])
  const [sources, setSources] = useState<LibrarySource[]>([])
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
    }).catch(() => {})
    void runtimeLibrary().then((tree) => { if (mounted) setRegions(tree.regions.map((g) => g.region)) }).catch(() => {})
    void runtimeLibrarySources().then(({ sources }) => { if (mounted) setSources(sources) }).catch(() => {})
    void runtimeListThreads().then((list) => { if (mounted) setThreads(list) }).catch(() => {})
    if (loadDocsIndex) void loadDocsIndex().then((m) => { if (mounted) setDocs({ hits: m.docsHits().map((h) => ({ ...h, kind: 'page' })), hint: m.editorHint() }) }).catch(() => {})
    return () => {
      mounted = false
      previous?.focus()
    }
  }, [])

  const trimmed = query.trim()
  useEffect(() => {
    if (trimmed.length < 2) return
    let current = true
    const timer = window.setTimeout(() => {
      void runtimeKnowledgeSearch(trimmed, 'CONCEPT').then((items) => {
        if (!current) return
        setKnowledge({ q: trimmed, hits: items.map((item) => ({
          key: `concept:${item.scope_id}:${item.bundle_id}:${item.object_id}`,
          label: item.title,
          kind: 'concept',
          path: `${HOME_NEXT_PATH}?go=${encodeURIComponent(`concept:${item.object_id}`)}`,
        })) })
      }).catch(() => { if (current) setKnowledge({ q: trimmed, hits: [] }) })
    }, 200)
    return () => { current = false; window.clearTimeout(timer) }
  }, [trimmed])

  const hits = useMemo(() => {
    const pages: Hit[] = [
      { key: 'home', label: t('saiShell:nav.home'), kind: 'page', path: `${HOME_NEXT_PATH}?go=doc:letter` },
      ...(DEV_MODE ? [{ key: 'docs', label: t('saiShell:nav.docs'), kind: 'page' as const, path: '/docs' }] : []),
    ]
    const q = trimmed.toLocaleLowerCase()
    if (!q) return pages
    const found = knowledge.q === trimmed ? knowledge.hits : []
    const matches = (hit: Hit) => hit.label.toLocaleLowerCase().includes(q)
    const names = candidateNames(candidates)
    // KNOWLEDGE-SEED-001: search covers the Owner's runtime Knowledge only;
    // the K-002 prototype bundle is a test fixture and is not indexed.
    const routes = proposalRoutes(candidates)
    const candidateHits: Hit[] = candidates.flatMap((candidate) => {
      const route = routes.get(candidate.id)
      return route ? [{
        key: `candidate:${candidate.id}`,
        label: candidateLabel(candidate, names, i18n.language.startsWith('en')),
        kind: 'candidate' as const,
        path: `${HOME_NEXT_PATH}?go=${encodeURIComponent(route)}`,
      }] : []
    })
    const regionHits: Hit[] = regions.map((r) => ({
      key: `region:${r.id}`,
      label: r.name,
      kind: 'region',
      path: `${HOME_NEXT_PATH}?go=${encodeURIComponent(`district:${r.id}`)}`,
    }))
    const details = apartByDetail(sources, t('saiShell:library.unplaced'), i18n.language)
    const sourceHits: Hit[] = sources.map((s) => ({
      key: `source:${s.id}`,
      label: s.title,
      detail: details.get(s.id),
      kind: 'source',
      path: `${HOME_NEXT_PATH}?go=${encodeURIComponent(`src:${routeKey(s.id)}`)}`,
    }))
    const threadHits: Hit[] = threads.map((thread) => ({
      key: `conversation:${thread.id}`,
      label: thread.title,
      kind: 'conversation',
      path: threadHref(thread.id),
    }))
    return [
      ...pages.filter(matches),
      ...(docs?.hits.filter(matches).slice(0, 8) ?? []),
      ...regionHits.filter(matches).slice(0, 6),
      ...sourceHits.filter(matches).slice(0, 6),
      ...threadHits.filter(matches).slice(0, 6),
      ...found,
      ...candidateHits.filter(matches).slice(0, 6),
    ]
  }, [trimmed, candidates, regions, sources, threads, knowledge, docs, i18n.language, t])
  // Pin the row shown first too, so a result landing above it does not take Enter.
  if (activeKey === null && hits.length) setActiveKey(hits[0].key)
  const activeIndex = Math.max(0, hits.findIndex((hit) => hit.key === activeKey))

  const openHit = (hit: Hit) => {
    // On a workspace page the engine adds the history entry itself, so this one only carries the request and DeepLinks puts the page back. The hash keeps the page when the engine starts in between.
    const request = (history.state?.saiV84 || document.querySelector('.v84-workspace:not(.sai-showcase)')) && hit.path.startsWith(`${HOME_NEXT_PATH}?`)
    navigate(request ? hit.path + location.hash : hit.path, request ? { replace: true, state: { back: { state: history.state, url: location.pathname + location.search + location.hash } } } : undefined)
    onClose()
  }

  const moveTo = (index: number) => {
    setActiveKey(hits[index]?.key ?? null)
    document.getElementById(`sai-search-hit-${index}`)?.scrollIntoView({ block: 'nearest' })
  }

  const onKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      onClose()
    } else if (event.key === 'ArrowDown') {
      event.preventDefault()
      moveTo(Math.min(activeIndex + 1, hits.length - 1))
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      moveTo(Math.max(activeIndex - 1, 0))
    } else if (event.key === 'Enter' && event.target === inputRef.current && hits[activeIndex]) {
      event.preventDefault()
      const hit = hits[activeIndex]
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

  return (
    <DialogShell panelRef={dialogRef} label={t('search.title')} onBackdrop={onClose} onKeyDown={onKeyDown} className="sai-search">
      <DialogShell.Header className="sai-search__top">
        <Input
          ref={inputRef}
          variant="search"
          className="sai-search__field"
          icon={<svg aria-hidden="true" viewBox="-10 -10 20 20" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round"><path d="M-7,-2 a5,5 0 1 0 10,0 a5,5 0 1 0 -10,0 M1.6,1.6 L7,7" /></svg>}
          value={query}
          onChange={(event) => { setQuery(event.target.value); setActiveKey(null) }}
          placeholder={t('search.placeholderAll')}
          aria-label={t('search.title')}
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={hits.length > 0}
          aria-controls="sai-search-results"
          aria-activedescendant={hits[activeIndex] ? `sai-search-hit-${activeIndex}` : undefined}
        />
        <Button variant="text" onClick={onClose} aria-label={`${t('actions.close')} Esc`}>Esc</Button>
      </DialogShell.Header>
      <p className="sai-search__hint">{t('search.scopeAll')}</p>
      <ul id="sai-search-results" className="sai-search__results" role="listbox">
        {hits.length ? hits.map((hit, index) => (
          <li key={hit.key} role="none">
            {hit.kind !== hits[index - 1]?.kind && <span className="sai-search__group" aria-hidden="true">{kindLabel(hit.kind)}</span>}
            <RowButton id={`sai-search-hit-${index}`} role="option" aria-selected={index === activeIndex} className={cx('sai-search__hit', index === activeIndex && 'is-active')} onMouseEnter={() => setActiveKey(hit.key)} onClick={() => openHit(hit)} aria-label={[kindLabel(hit.kind), hit.label, hit.detail].filter(Boolean).join(' · ')}>
              <span>{hit.label}</span>
              {hit.detail && <small className="sai-search__detail">{hit.detail}</small>}
              {hit.source && <code className="sai-search__source">{hit.source}</code>}
            </RowButton>
          </li>
        )) : <li role="none" className="sai-search__empty">{t('search.empty')}</li>}
      </ul>
      <DialogShell.Footer className="sai-search__footer">↑ ↓ {t('search.choose')} · Enter {t('search.open')}{docs && <> · Ctrl+Enter {docs.hint}</>} · Esc {t('actions.close')}</DialogShell.Footer>
    </DialogShell>
  )
}
