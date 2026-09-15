import { useTranslation } from 'react-i18next'
import type { CertaintyTier, ProvenanceClass } from './adapter/types'

/**
 * Epistemic marks (K-003 TASK 08/09, restyled by K-003.1 TASK 19/20).
 *
 * These are inline status words, not pills. The tier still reaches the reader
 * three ways — the word itself, a small glyph whose fill/stroke follows the
 * tier, and a restrained hue — so nothing is carried by colour alone while
 * the page stops looking like a badge dashboard.
 */

export function CertaintyMark({
  tier,
  confidence,
}: {
  tier: CertaintyTier
  confidence?: number | null
}) {
  const { t } = useTranslation('knowledge')
  return (
    <span className={`ku-mark ku-mark--certainty is-${tier}`}>
      <span className="ku-mark__glyph" aria-hidden />
      {t(`certainty.${tier}`)}
      {typeof confidence === 'number' && (
        <span className="ku-mark__value">{Math.round(confidence * 100)}%</span>
      )}
    </span>
  )
}

/** Quiet text at reading depth; the origin still matters, it just whispers. */
export function ProvenanceMark({ provenance }: { provenance: ProvenanceClass }) {
  const { t } = useTranslation('knowledge')
  return (
    <span className={`ku-prov is-${provenance}`}>{t(`provenance.${provenance}`)}</span>
  )
}

/**
 * Support vs challenge at a glance — counts only, no evidence bodies.
 * Rendered as a sentence fragment rather than three coloured chips.
 */
export function SupportBalance({
  supports,
  challenges,
  qualifies,
}: {
  supports: number
  challenges: number
  qualifies: number
}) {
  const { t } = useTranslation('knowledge')
  const parts: string[] = []
  if (supports > 0) parts.push(`${supports} ${t('stanceShort.SUPPORTS')}`)
  if (challenges > 0) parts.push(`${challenges} ${t('stanceShort.CHALLENGES')}`)
  if (qualifies > 0) parts.push(`${qualifies} ${t('stanceShort.QUALIFIES')}`)
  if (parts.length === 0) return null
  return <span className="ku-balance">{parts.join(' · ')}</span>
}
