import { motion } from 'framer-motion'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from '../../components/Link'
import { runtimeRunSummary } from '../../lib/runtimeApi'
import { toCognitiveRunView, type CognitiveRunView } from './cognitiveViewModel'

/**
 * Provenance body for one run (Task D; restructured by UI-HCI-002).
 *
 * The parent owns open/closed and renders the toggle in the message action
 * row, so rendered Markdown can never push "Why this response?" into a strange
 * position. This component is mounted only while open and renders the panel.
 *
 * Level 1 is the counts — in `dense` mode (compact conversation) that is all
 * it opens with, as a single "Used 4 You · 2 Knowledge · 1 Experience" line.
 * Level 2 is the individual safe refs, reached by inspecting in place; opening
 * Why never navigates. Prompts, hidden reasoning and provider internals are
 * never shown, because they are never stored.
 */
export function WhyPanel({
  runId,
  dense = false,
  onClose,
}: {
  runId: string
  dense?: boolean
  onClose: () => void
}) {
  const { t } = useTranslation('home')
  const [detailed, setDetailed] = useState(false)
  const [view, setView] = useState<CognitiveRunView | null>(null)
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)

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

  // Esc closes the provenance layer first — never the conversation itself.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      if (detailed) setDetailed(false)
      else onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [detailed, onClose])

  const showDetail = !dense || detailed

  return (
    <motion.div
      initial={{ opacity: 0, height: 0 }}
      animate={{ opacity: 1, height: 'auto' }}
      exit={{ opacity: 0, height: 0 }}
      transition={{ duration: 0.24, ease: [0.22, 1, 0.36, 1] }}
      className="sai-why__body"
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

          {dense && (
            <Link variant="quiet" className="sai-why__toggle" aria-expanded={detailed} onClick={() => setDetailed((v) => !v)}>
              {detailed ? t('why.less') : t('why.inspect')}
            </Link>
          )}

          {showDetail &&
            view.groups.map((group) => (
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
            {t('why.trace', {
              provider: view.provider ?? '—',
              model: view.model ?? '—',
              integrity: view.historyIntegrity,
            })}
            {view.developmentFallback && ` · ${t('why.devFallback')}`}
          </div>
        </>
      )}
    </motion.div>
  )
}
