import { Menu, Pause, Play, Settings } from 'lucide-react'
import type { ObservationState, UniverseId } from '../types/sai'
import { DemoBadge } from './DemoBadge'

interface TopBarProps {
  activeUniverse: UniverseId
  modelName: string
  observation: ObservationState
  onPause: () => void
  onToggleSidebar: () => void
}

export function TopBar({
  activeUniverse,
  modelName,
  observation,
  onPause,
  onToggleSidebar,
}: TopBarProps) {
  const universeLabel =
    activeUniverse.charAt(0).toUpperCase() + activeUniverse.slice(1)

  return (
    <header className="flex h-11 shrink-0 items-center justify-between gap-3 border-b border-sai-border px-3 sm:px-4">
      <div className="flex min-w-0 items-center gap-2 text-[13px] text-sai-secondary">
        <button
          type="button"
          onClick={onToggleSidebar}
          className="flex h-7 w-7 items-center justify-center rounded-sm text-sai-secondary hover:bg-white/[0.04] hover:text-sai-text lg:hidden"
          aria-label="切換側欄"
          title="切換側欄"
        >
          <Menu size={15} />
        </button>
        <span className="truncate">
          <span className="text-sai-text">Active Context</span>
          <span className="mx-2 text-sai-muted">/</span>
          <span>
            {universeLabel} / Sai
          </span>
        </span>
        <DemoBadge className="hidden sm:inline-flex" />
      </div>

      <div className="hidden items-center gap-5 font-mono text-[11px] uppercase tracking-[0.12em] text-sai-muted md:flex">
        <Meta label="Active Universe" value={universeLabel} />
        <Meta label="Model" value={`${modelName} · Demo`} />
        <Meta label="Status" value={`${observation} · 模擬`} accent />
      </div>

      <div className="flex items-center gap-1">
        <IconButton
          label={observation === 'paused' ? 'Resume' : 'Pause'}
          onClick={onPause}
        >
          {observation === 'paused' ? <Play size={14} /> : <Pause size={14} />}
        </IconButton>
        <IconButton label="尚未開放" disabled>
          <Settings size={14} />
        </IconButton>
      </div>
    </header>
  )
}

function Meta({
  label,
  value,
  accent,
}: {
  label: string
  value: string
  accent?: boolean
}) {
  return (
    <div className="flex items-center gap-2">
      <span>{label}</span>
      <span className={accent ? 'text-sai-accent' : 'text-sai-secondary'}>{value}</span>
    </div>
  )
}

function IconButton({
  children,
  label,
  onClick,
  disabled,
}: {
  children: React.ReactNode
  label: string
  onClick?: () => void
  disabled?: boolean
}) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      onClick={onClick}
      disabled={disabled}
      className={`flex h-7 w-7 items-center justify-center rounded-sm transition-colors duration-200 ${
        disabled
          ? 'cursor-not-allowed text-sai-muted/60'
          : 'text-sai-secondary hover:bg-white/[0.04] hover:text-sai-text'
      }`}
    >
      {children}
    </button>
  )
}
