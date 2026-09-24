import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import knowledgePayload from '../../generated/knowledge.bundle.json'
import { runtimeUniverse, type KnowledgeCandidate } from '../../lib/runtimeApi'
import { candidateLabel, candidateNames } from '../knowledge-universe/candidateReview'
import './global-search.css'

type Hit = { key: string; label: string; kind: 'page' | 'concept' | 'claim' | 'candidate'; path: string }

export function GlobalSearchDialog({ onClose }: { onClose: () => void }) {
  const { t, i18n } = useTranslation('common')
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const [candidates, setCandidates] = useState<KnowledgeCandidate[]>([])
  const inputRef = useRef<HTMLInputElement>(null)
  const dialogRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null
    inputRef.current?.focus()
    let mounted = true
    void runtimeUniverse().then((view) => {
      if (mounted) setCandidates(view.candidates.filter((candidate) => candidate.governable !== false && candidate.status !== 'REJECTED'))
    }).catch(() => { /* Offline search still has pages and bundled knowledge. */ })
    return () => {
      mounted = false
      previous?.focus()
    }
  }, [])

  const hits = useMemo(() => {
    const pages: Hit[] = [
      { key: 'home', label: t('search.home'), kind: 'page', path: '/' },
      { key: 'knowledge', label: t('search.knowledge'), kind: 'page', path: '/knowledge' },
      { key: 'map', label: t('search.map'), kind: 'page', path: '/map' },
      { key: 'settings', label: t('settings.title'), kind: 'page', path: '/settings' },
      { key: 'docs', label: t('nav.docsTitle'), kind: 'page', path: '/docs' },
    ]
    const q = query.trim().toLocaleLowerCase()
    if (!q) return pages
    const names = candidateNames(candidates)
    const conceptHits: Hit[] = knowledgePayload.bundle.concepts.map((concept) => ({
      key: `concept:${concept.id}`,
      label: concept.canonical_name,
      kind: 'concept',
      path: `/knowledge?concept=${encodeURIComponent(concept.id)}`,
    }))
    const claimHits: Hit[] = knowledgePayload.bundle.claims.flatMap((claim) => {
      const ref = claim.subject_ref || claim.object_ref
      return ref?.startsWith('concept.') && claim.statement ? [{
        key: `claim:${claim.id}`,
        label: claim.statement,
        kind: 'claim' as const,
        path: `/knowledge?concept=${encodeURIComponent(ref)}`,
      }] : []
    })
    const candidateHits: Hit[] = candidates.map((candidate) => ({
      key: `candidate:${candidate.id}`,
      label: candidateLabel(candidate, names, i18n.language.startsWith('en')),
      kind: 'candidate',
      path: `/knowledge?candidate=${encodeURIComponent(candidate.id)}`,
    }))
    return [...pages, ...conceptHits, ...claimHits, ...candidateHits]
      .filter((hit) => hit.label.toLocaleLowerCase().includes(q))
      .slice(0, 20)
  }, [query, candidates, i18n.language, t])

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
    } else if (event.key === 'Enter' && event.target === inputRef.current && hits[active]) {
      event.preventDefault()
      openHit(hits[active])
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
    <div className="sai-search__backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <div ref={dialogRef} className="sai-search" role="dialog" aria-modal="true" aria-label={t('search.title')} onKeyDown={onKeyDown}>
        <div className="sai-search__top">
          <span aria-hidden="true">⌕</span>
          <input ref={inputRef} type="search" value={query} onChange={(event) => { setQuery(event.target.value); setActive(0) }} placeholder={t('search.placeholder')} aria-label={t('search.title')} role="combobox" aria-autocomplete="list" aria-expanded={hits.length > 0} aria-controls="sai-search-results" aria-activedescendant={hits[active] ? `sai-search-hit-${active}` : undefined} />
          <button type="button" onClick={onClose} aria-label={t('actions.close')}>Esc</button>
        </div>
        <p className="sai-search__hint">{t('search.scope')}</p>
        <ul id="sai-search-results" className="sai-search__results" role="listbox">
          {hits.length ? hits.map((hit, index) => (
            <li key={hit.key} id={`sai-search-hit-${index}`} role="option" aria-selected={index === active}>
              <button type="button" className={index === active ? 'is-active' : ''} onMouseEnter={() => setActive(index)} onClick={() => openHit(hit)}>
                <span className="sai-search__kind">{t(`search.${hit.kind}`)}</span>
                <span>{hit.label}</span>
              </button>
            </li>
          )) : <li className="sai-search__empty">{t('search.empty')}</li>}
        </ul>
        <p className="sai-search__footer">↑ ↓ {t('search.choose')} · Enter {t('search.open')} · Esc {t('actions.close')}</p>
      </div>
    </div>
  )
}
