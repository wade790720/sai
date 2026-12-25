import { use, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeRunSummary } from '../../lib/runtimeApi'
import { LibrarySourceContext } from './citationTitle'
import { toCognitiveRunView, type CognitiveRunView, type ProvenanceGroup } from './cognitiveViewModel'
import { modelName, providerName } from '../../lib/engineName'

/**
 * Provenance body for one run (UI-HCI-002). Mount it only while open: the
 * parent owns open/closed, focus, the toggle and Escape.
 */
export function WhyPanel({ runId }: { runId: string }) {
  const { t, i18n } = useTranslation('home')
  const [view, setView] = useState<CognitiveRunView | null>(null)
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)
  const source = use(LibrarySourceContext)
  /** One row per name with how many times it was used. What has no name left, such as a deleted source, is one last row. */
  const rowsOf = ({ key, used }: ProvenanceGroup): [string, number][] => {
    const names = used.map((id) => (id && (key === 'knowledge' ? source(id)?.title : i18n.exists(`saiShell:category.${id}`) && t(`saiShell:category.${id}`))) || '')
    const unnamed = names.filter((name) => !name).length
    const rows = [...new Set(names)].filter(Boolean).map((name): [string, number] => [name, names.filter((n) => n === name).length])
    return unnamed ? [...rows, [t('why.unnamed'), unnamed]] : rows
  }

  useEffect(() => {
    let cancelled = false
    void (async () => {
      try {
        const next = toCognitiveRunView(await runtimeRunSummary(runId))
        if (!cancelled) setView(next)
      } catch {
        if (!cancelled) setFailed(true)
      } finally {
        if (!cancelled) setLoading(false)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [runId])

  return (
    <div className="sai-why__body">
      {loading && <p className="sai-why__note">{t('why.loading')}</p>}
      {failed && <p className="sai-why__note">{t('why.unavailable')}</p>}

      {view && (
        <>
          {!view.historyComplete && <p className="sai-why__warning">{t('why.incompleteHistory')}</p>}

          <p className="sai-why__summary">
            <span className="sai-why__summary-label">{t('why.used')}</span>
            {view.groups.map((group, i) => (
              <span key={group.key} className="sai-why__summary-part">
                {i > 0 && <span className="sai-why__summary-sep"> · </span>}
                <span className="sai-why__summary-count">{group.used.length}</span>{' '}
                {t(`why.group.${group.key}`)}
              </span>
            ))}
          </p>

          {view.groups.map((group) => (
            <div key={group.key} className="sai-why__group">
              <div className="sai-why__group-head">
                <span className="sai-why__group-label">{t(`why.group.${group.key}`)}</span>
                <span className="sai-why__group-count">{group.used.length}</span>
              </div>
              {group.used.length === 0 ? (
                <p className="sai-why__empty">
                  {view.historyComplete ? t('why.noneUsed') : t('why.unknownUsed')}
                </p>
              ) : (
                <ul className="sai-why__list">
                  {rowsOf(group).map(([name, count]) => (
                    <li key={name} className="sai-why__item">
                      <span className="sai-why__item-label">{name}</span>
                      <span className="sai-why__item-detail">{t(`why.count.${group.key}`, { count })}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ))}

          <div className="sai-why__trace">
            {view.provider === 'local_openai_compatible'
              ? t('why.traceLocal', {
                provider: providerName(view.provider, undefined, view.model) || '—',
              })
              : t('why.trace', {
                provider: providerName(view.provider) || '—',
                model: modelName(view.model) || '—',
              })}
            {view.developmentFallback && ` · ${t('why.devFallback')}`}
          </div>
        </>
      )}
    </div>
  )
}
