import { motion, useReducedMotion } from 'framer-motion'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeRunSummary } from '../../lib/runtimeApi'
import { toCognitiveRunView, type CognitiveRunView } from './cognitiveViewModel'
import { modelName, providerName } from '../../lib/engineName'

/**
 * Provenance body for one run (UI-HCI-002). Mount it only while open: the
 * parent owns open/closed, the toggle and Escape. It takes focus when it opens,
 * so Escape reaches the parent's row even where a click does not focus the toggle (Safari).
 */
export function WhyPanel({ runId }: { runId: string }) {
  const { t } = useTranslation('home')
  const [view, setView] = useState<CognitiveRunView | null>(null)
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const reduced = useReducedMotion()

  useEffect(() => { root.current?.focus({ preventScroll: true }) }, [])

  useEffect(() => {
    let cancelled = false
    void (async () => {
      try {
        const next = toCognitiveRunView(runId, await runtimeRunSummary(runId))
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
    <motion.div
      initial={{ opacity: 0, height: 0 }}
      animate={{ opacity: 1, height: 'auto' }}
      exit={{ opacity: 0, height: 0 }}
      transition={{ duration: reduced ? 0 : 0.24, ease: [0.22, 1, 0.36, 1] }}
      className="sai-why__body"
      ref={root}
      tabIndex={-1}
    >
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
                <span className="sai-why__summary-count">{group.items.length}</span>{' '}
                {t(`why.group.${group.key}`)}
              </span>
            ))}
          </p>

          {view.groups.map((group) => (
            <div key={group.key} className="sai-why__group">
              <div className="sai-why__group-head">
                <span className="sai-why__group-label">{t(`why.group.${group.key}`)}</span>
                <span className="sai-why__group-count">{group.items.length}</span>
              </div>
              {group.items.length === 0 ? (
                <p className="sai-why__empty">
                  {view.historyComplete ? t('why.noneUsed') : t('why.unknownUsed')}
                </p>
              ) : (
                <ul className="sai-why__list">
                  {group.items.map((item) => (
                    <li key={item.id} className="sai-why__item">
                      <span className="sai-why__item-label">{item.label}</span>
                      {item.detail && <span className="sai-why__item-detail">{item.detail}</span>}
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
                integrity: view.historyIntegrity,
              })
              : t('why.trace', {
                provider: providerName(view.provider) || '—',
                model: modelName(view.model) || '—',
                integrity: view.historyIntegrity,
              })}
            {view.developmentFallback && ` · ${t('why.devFallback')}`}
          </div>
        </>
      )}
    </motion.div>
  )
}
