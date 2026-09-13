import type { DocStatus } from '../types'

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
}

export function StatusBadge({ status }: { status: DocStatus }) {
  const key = String(status)
  const color = COLORS[key] ?? '#9ca3a3'
  return (
    <span
      className="docs-badge"
      style={{ color, borderColor: `${color}55` }}
      title={key}
    >
      {key}
    </span>
  )
}
