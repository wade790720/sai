import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { KnowledgeExportPayload } from './adapter/types'
import { displayKnowledgeName } from '../../i18n/knowledgeDisplay'

/**
 * Where this concept sits in Knowledge (K-003.1 TASK 18).
 *
 * Entering Concept depth unmounts the canvas, which is correct but costs the
 * reader their sense of place. This restores orientation in plain DOM: the
 * home domain, this concept marked within it, and any other domain it reaches
 * through a relation. No 3D is reintroduced, and the domains are real links
 * back out, so it orients rather than decorates.
 */
export function ConceptOrientation({
  payload,
  conceptId,
  domainId,
  onJumpDomain,
}: {
  payload: KnowledgeExportPayload
  conceptId: string
  domainId: string | null
  onJumpDomain: (domainId: string) => void
}) {
  const { t } = useTranslation('knowledge')

  const { home, reaches, name } = useMemo(() => {
    const clusterOf = (ref: string) =>
      payload.layout.concepts.find((c) => c.knowledge_ref === ref)?.cluster ?? null
    const own = domainId ?? clusterOf(conceptId)

    const others = new Set<string>()
    for (const rel of payload.bundle.relations) {
      const other =
        rel.source_ref === conceptId
          ? rel.target_ref
          : rel.target_ref === conceptId
            ? rel.source_ref
            : null
      if (!other) continue
      const cluster = clusterOf(other)
      if (cluster && cluster !== own) others.add(cluster)
    }

    const concept = payload.bundle.concepts.find((c) => c.id === conceptId)
    return { home: own, reaches: [...others], name: concept?.canonical_name ?? conceptId }
  }, [payload, conceptId, domainId])

  if (!home) return null

  const label = (id: string) => displayKnowledgeName(id, id, t)

  return (
    <aside className="ku-orient" aria-label={t('orientationAria')}>
      <p className="ku-orient__row">
        <button type="button" className="ku-orient__domain" onClick={() => onJumpDomain(home)}>
          {label(home)}
        </button>
        <span className="ku-orient__dot" aria-hidden />
        <span className="ku-orient__here">{displayKnowledgeName(conceptId, name, t)}</span>
      </p>

      {reaches.length > 0 && (
        <p className="ku-orient__row ku-orient__row--reach">
          <span className="ku-orient__link" aria-hidden />
          {reaches.map((d) => (
            <button
              key={d}
              type="button"
              className="ku-orient__domain is-remote"
              onClick={() => onJumpDomain(d)}
            >
              {label(d)}
            </button>
          ))}
        </p>
      )}
    </aside>
  )
}
