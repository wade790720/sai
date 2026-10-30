import { useTranslation } from 'react-i18next'
import type { GrowthReceipt as Receipt } from '../../lib/runtimeApi'

/**
 * What this turn actually changed in the Personal Universe.
 *
 * Rendered only when the delta is non-empty, and the delta is counted from
 * writes that succeeded — so this can never claim growth that did not happen.
 * An ordinary turn changes nothing and shows nothing, which is the expected
 * case rather than a failure.
 *
 * Deliberately not a celebration. No XP, no streak, no confetti: the point is
 * that the person can see what was learned and go check it, not that they feel
 * rewarded for chatting.
 */

const ORDER = [
  ['concepts_added', '+', 'concept'],
  ['relations_added', '+', 'relation'],
  ['evidence_added', '+', 'evidence'],
  ['concepts_strengthened', '↑', 'strengthened'],
  ['concepts_challenged', '↘', 'challenged'],
  ['galaxies_proposed', '?', 'galaxy proposed'],
] as const

export function GrowthReceipt({ receipt }: { receipt: Receipt }) {
  const { t } = useTranslation('home')

  const counts = ORDER.filter(([key]) => (receipt.delta[key] ?? 0) > 0)
  // Defensive: a receipt with nothing in it must not render an empty card
  // claiming knowledge evolved.
  if (counts.length === 0) return null

  return (
    <section className="sai-growth" aria-label={t('growth.title', 'Knowledge evolved')}>
      <p className="sai-growth__title">{t('growth.title', 'Knowledge evolved')}</p>

      <ul className="sai-growth__counts">
        {counts.map(([key, mark, label]) => (
          <li key={key}>
            <span className="sai-growth__mark">{mark}</span>
            <span className="sai-growth__n">{receipt.delta[key]}</span>
            <span className="sai-growth__label">{t(`growth.${key}`, label)}</span>
          </li>
        ))}
      </ul>

      {receipt.created.length > 0 && (
        <ul className="sai-growth__items">
          {receipt.created.slice(0, 6).map((item) => (
            <li key={item.id} title={`${item.kind} · ${item.status}`}>
              <span className="sai-growth__dot" aria-hidden />
              {item.title}
            </li>
          ))}
        </ul>
      )}

      {receipt.model && (
        <p className="sai-growth__caveat" data-testid="growth-model">
          {t('growth.model', 'Read by {{engine}}', { engine: [receipt.provider, receipt.model].filter(Boolean).join(' · ') })}
        </p>
      )}

      <p className="sai-growth__caveat">
        {t(
          'growth.caveat',
          'Proposed, not confirmed. Review it in the Knowledge Universe.',
        )}
      </p>
    </section>
  )
}
