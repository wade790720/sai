import type { WorldState } from '../types/sai'

interface ContextPanelProps {
  world: WorldState
}

export function ContextPanel({ world }: ContextPanelProps) {
  return (
    <section className="rounded-sm border border-sai-border bg-sai-surface px-3.5 py-3">
      <h2 className="font-mono text-[11px] uppercase tracking-[0.16em] text-sai-muted">
        Current Context · Demo
      </h2>
      <div className="mt-1.5 space-y-0.5">
        <p className="text-[17px] font-medium tracking-tight text-sai-text">
          {world.system.activeApp}
        </p>
        <p className="text-[13px] text-sai-secondary">{world.system.activeWindow}</p>
        <p className="font-mono text-[12px] uppercase tracking-[0.1em] text-sai-accent">
          {world.activeUniverse} universe
        </p>
      </div>

      <div className="mt-3 border-t border-sai-border pt-2.5">
        <h3 className="font-mono text-[11px] uppercase tracking-[0.16em] text-sai-muted">
          Sai Interpretation
        </h3>
        <p className="mt-1.5 text-[13px] leading-relaxed text-sai-secondary">
          {world.interpretation}
        </p>
      </div>
    </section>
  )
}
