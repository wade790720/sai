import type { WorldState } from '../types/sai'

interface WorldStatePanelProps {
  world: WorldState
}

export function WorldStatePanel({ world }: WorldStatePanelProps) {
  const rows = [
    { label: 'Active App', value: world.system.activeApp },
    { label: 'Foreground Process', value: world.system.foregroundProcess },
    { label: 'Universe', value: world.activeUniverse },
    { label: 'Focus', value: world.user.focus },
    { label: 'Interruptibility', value: world.user.interruptibility },
  ]

  return (
    <section className="rounded-sm border border-sai-border bg-sai-surface px-3.5 py-3">
      <h2 className="font-mono text-[11px] uppercase tracking-[0.16em] text-sai-muted">
        Current State · 模擬
      </h2>
      <dl className="mt-2.5 space-y-1.5">
        {rows.map((row) => (
          <div key={row.label} className="flex items-baseline justify-between gap-4">
            <dt className="font-mono text-[11px] uppercase tracking-[0.12em] text-sai-muted">
              {row.label}
            </dt>
            <dd className="text-right text-[13px] text-sai-text">{row.value}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
