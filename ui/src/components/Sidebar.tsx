import type { UniverseId, NavSection } from '../types/sai'
import { DemoBadge } from './DemoBadge'

interface SidebarProps {
  activeUniverse: UniverseId
  activeNav: NavSection
  online: boolean
  open: boolean
  onClose?: () => void
  onNav: (nav: NavSection) => void
  onUniverse: (id: UniverseId) => void
}

const CORE_NAV: { id: NavSection; label: string; enabled: boolean }[] = [
  { id: 'overview', label: 'Overview', enabled: true },
  { id: 'activity', label: 'Activity', enabled: false },
  { id: 'memory', label: 'Memory', enabled: false },
  { id: 'models', label: 'Models', enabled: false },
]

const UNIVERSE_NAV: { id: UniverseId; label: string }[] = [
  { id: 'general', label: 'General' },
  { id: 'coding', label: 'Coding' },
  { id: 'lol', label: 'LOL' },
  { id: 'marketing', label: 'Marketing' },
]

const SYSTEM_NAV: { id: NavSection; label: string; enabled: boolean }[] = [
  { id: 'events', label: 'Events', enabled: false },
  { id: 'logs', label: 'Logs', enabled: false },
  { id: 'settings', label: 'Settings', enabled: false },
]

export function Sidebar({
  activeUniverse,
  activeNav,
  online,
  open,
  onClose,
  onNav,
  onUniverse,
}: SidebarProps) {
  return (
    <>
      {open && (
        <button
          type="button"
          aria-label="關閉側欄"
          className="fixed inset-0 z-20 bg-black/50 lg:hidden"
          onClick={onClose}
        />
      )}
      <aside
        className={`fixed inset-y-0 left-0 z-30 flex w-[220px] shrink-0 flex-col border-r border-sai-border bg-sai-surface transition-transform duration-200 lg:static lg:translate-x-0 ${
          open ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex flex-col gap-2 px-4 pb-3 pt-4">
          <div className="flex items-center gap-2.5">
            <span className="text-[15px] font-medium tracking-wide text-sai-text">Sai</span>
            <span className="flex items-center gap-1.5 text-[11px] uppercase tracking-[0.14em] text-sai-secondary">
              <span
                className={`inline-block h-1.5 w-1.5 rounded-full ${
                  online ? 'bg-sai-accent' : 'bg-sai-muted'
                }`}
              />
              {online ? 'Online' : 'Offline'}
              <span className="text-sai-muted">· 模擬</span>
            </span>
          </div>
          <DemoBadge />
        </div>

        <nav className="flex-1 overflow-y-auto px-2 pb-4">
          <SectionLabel>Core</SectionLabel>
          {CORE_NAV.map((item) => (
            <NavItem
              key={item.id}
              label={item.label}
              active={activeNav === item.id}
              disabled={!item.enabled}
              onClick={() => {
                if (!item.enabled) return
                onNav(item.id)
                onClose?.()
              }}
            />
          ))}

          <SectionLabel className="mt-5">Universes</SectionLabel>
          {UNIVERSE_NAV.map((item) => (
            <NavItem
              key={item.id}
              label={item.label}
              active={activeUniverse === item.id}
              indicator
              onClick={() => {
                onUniverse(item.id)
                onClose?.()
              }}
            />
          ))}

          <SectionLabel className="mt-5">System</SectionLabel>
          {SYSTEM_NAV.map((item) => (
            <NavItem
              key={item.id}
              label={item.label}
              active={false}
              disabled
              onClick={() => undefined}
            />
          ))}
        </nav>
      </aside>
    </>
  )
}

function SectionLabel({
  children,
  className = '',
}: {
  children: React.ReactNode
  className?: string
}) {
  return (
    <div
      className={`mb-1.5 px-2.5 text-[11px] font-medium uppercase tracking-[0.16em] text-sai-muted ${className}`}
    >
      {children}
    </div>
  )
}

function NavItem({
  label,
  active,
  indicator,
  disabled,
  onClick,
}: {
  label: string
  active: boolean
  indicator?: boolean
  disabled?: boolean
  onClick: () => void
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={disabled ? '尚未開放' : undefined}
      className={`relative mb-0.5 flex w-full items-center justify-between gap-2 rounded-sm px-2.5 py-1.5 text-left text-[13px] transition-colors duration-200 ${
        disabled
          ? 'cursor-not-allowed text-sai-muted/70'
          : active
            ? 'bg-sai-accent-dim text-sai-text'
            : 'text-sai-secondary hover:bg-white/[0.03] hover:text-sai-text'
      }`}
    >
      {indicator && active && !disabled && (
        <span className="absolute left-0 top-1/2 h-3.5 w-[2px] -translate-y-1/2 rounded-full bg-sai-accent" />
      )}
      <span>{label}</span>
      {disabled && (
        <span className="shrink-0 font-mono text-[10px] text-sai-muted">尚未開放</span>
      )}
    </button>
  )
}
