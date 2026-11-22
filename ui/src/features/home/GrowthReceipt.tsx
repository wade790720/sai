import { useTranslation } from 'react-i18next'
import type { GrowthReceipt as Receipt } from '../../lib/runtimeApi'

const ORDER = [
  ['concepts_added', '+', 'concept'],
  ['relations_added', '+', 'relation'],
  ['evidence_added', '+', 'evidence'],
  ['concepts_strengthened', '↑', 'strengthened'],
  ['concepts_challenged', '↘', 'challenged'],
  ['galaxies_proposed', '?', 'galaxy proposed'],
] as const

/** What this turn changed in the Personal Universe. The delta counts only successful writes; an empty delta renders nothing. */
export function GrowthReceipt({ receipt }: { receipt: Receipt }) {
  const { t } = useTranslation('home')

  const counts = ORDER.filter(([key]) => (receipt.delta[key] ?? 0) > 0)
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
