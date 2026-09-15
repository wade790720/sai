import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { KnowledgeExportPayload } from './adapter/types'

/**
 * Quiet search (K-003 TASK 11).
 *
 * Reuses the already-loaded bundle rather than adding a search backend. It
 * stays collapsed to a single control so it never competes with the Universe
 * for attention, and only opens a result list once the user types.
 */
type Hit = { id: string; label: string; kind: 'concept' | 'claim' | 'source' }

export function KnowledgeSearch({
  payload,
  onOpenConcept,
}: {
  payload: KnowledgeExportPayload
  onOpenConcept: (conceptId: string) => void
}) {
  const { t } = useTranslation('knowledge')
  const [query, setQuery] = useState('')

  const hits = useMemo<Hit[]>(() => {
    const q = query.trim().toLowerCase()
    if (q.length < 2) return []
    const out: Hit[] = []
    for (const c of payload.bundle.concepts) {
      if (`${c.canonical_name} ${c.description || ''}`.toLowerCase().includes(q)) {
        out.push({ id: c.id, label: c.canonical_name, kind: 'concept' })
      }
    }
    for (const c of payload.bundle.claims) {
      if ((c.statement || '').toLowerCase().includes(q)) {
        // A claim is reached through the concept it is about.
        const conceptRef = c.subject_ref || c.object_ref
        if (conceptRef?.startsWith('concept.')) {
          out.push({ id: conceptRef, label: c.statement || c.id, kind: 'claim' })
        }
      }
    }
    for (const s of payload.bundle.sources) {
      if ((s.title || '').toLowerCase().includes(q)) {
        out.push({ id: s.id, label: s.title || s.id, kind: 'source' })
      }
    }
    return out.slice(0, 8)
  }, [query, payload])

  return (
    <div className="ku-search">
      <input
        type="search"
        className="ku-search__input"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder={t('searchPlaceholder')}
        aria-label={t('searchLabel')}
      />
      {query.trim().length >= 2 && (
        <ul className="ku-search__results">
          {hits.length === 0 ? (
            <li className="ku-search__empty">{t('searchNoResults')}</li>
          ) : (
            hits.map((hit) => (
              <li key={`${hit.kind}:${hit.id}:${hit.label}`}>
                <button
                  type="button"
                  // Sources have no page of their own yet; they are inspected
                  // inside a claim, so only concept-bearing hits navigate.
                  disabled={hit.kind === 'source'}
                  onClick={() => {
                    onOpenConcept(hit.id)
                    setQuery('')
                  }}
                >
                  <span className="ku-search__kind">{t(`types.${hit.kind}`)}</span>
                  <span className="ku-search__label">{hit.label}</span>
                </button>
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  )
}
