import { useTranslation } from 'react-i18next'
import type { DocStatus } from '../types'
import { formatStatus } from '../../../i18n/formatters'

const COLORS: Record<string, string> = {
  verified: '#8faaa5',
  partial: '#a89878',
  mock: '#8a849c',
  broken: '#a8898d',
  planned: '#7f8178',
  'not-implemented': '#4a5452',
  'exists-unverified': '#9ca3a3',
  available: '#8faaa5',
  prototype: '#a89878',
  SUCCESS: '#8faaa5',
  PARTIAL: '#a89878',
  FAILED: '#a8898d',
  ROLLED_BACK: '#7f8178',
  accepted: '#8faaa5',
  proposed: '#a89878',
  deprecated: '#7f8178',
  superseded: '#7f8178',
  'non-negotiable': '#8faaa5',
  VERIFIED: '#8faaa5',
  PLANNED: '#7f8178',
  MOCK: '#8a849c',
  BROKEN: '#a8898d',
  NOT_IMPLEMENTED: '#4a5452',
  PROTOTYPE: '#a89878',
}

/** Canonical status tint. Exported so graphs can colour a node without
 * rendering a full badge next to it. */
export function statusColor(status: string | undefined): string {
  return COLORS[String(status ?? '')] ?? '#9ca3a3'
}

export function StatusBadge({ status }: { status: DocStatus }) {
  const { t } = useTranslation('common')
  const key = String(status)
  const color = statusColor(key)
  const label = formatStatus(key, t)
  return (
    <span
      className="docs-badge"
      style={{ color, borderColor: `${color}55` }}
      title={key}
      data-status={key}
    >
      {label}
    </span>
  )
}
