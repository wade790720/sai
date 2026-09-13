import type { ComponentHealth, SystemHealth } from '../types/sai'

interface SystemStatusBarProps {
  health: SystemHealth
  version: string
}

export function SystemStatusBar({ health, version }: SystemStatusBarProps) {
  const items: { label: string; status: ComponentHealth }[] = [
    { label: 'Perception', status: health.perception },
    { label: 'Memory', status: health.memory },
    { label: 'Model', status: health.model },
    { label: 'Event Bus', status: health.eventBus },
  ]

  return (
    <footer className="flex h-8 shrink-0 items-center justify-between gap-3 border-t border-sai-border bg-sai-bg px-4 font-mono text-[11px] uppercase tracking-[0.12em] text-sai-muted">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <span className="text-sai-accent">Demo · 健康燈為模擬</span>
        {items.map((item) => (
          <span key={item.label} className="flex items-center gap-1.5">
            <span>{item.label}</span>
            <StatusDot status={item.status} />
          </span>
        ))}
      </div>
      <span className="shrink-0">Sai v{version}</span>
    </footer>
  )
}

function StatusDot({ status }: { status: ComponentHealth }) {
  const color =
    status === 'online'
      ? 'bg-sai-accent'
      : status === 'warning'
        ? 'bg-[#A3A394]'
        : 'bg-sai-muted'
  return (
    <span
      className={`inline-block h-1.5 w-1.5 rounded-full ${color}`}
      title={`${status}（模擬）`}
    />
  )
}
