import { useId, useRef, type KeyboardEvent, type ReactNode } from 'react'
import { cx } from './cx'

export type TabItem = { id: string; label: string; disabled?: boolean }

/**
 * A tab strip and the panel of the selected tab. Keyboard: Tab enters the strip on the selected tab;
 * ArrowLeft / ArrowRight / Home / End move to another tab and select it; Tab again goes into the panel.
 */
export function Tabs({ tabs, value, onChange, label, className, children }: {
  tabs: TabItem[]
  value: string
  onChange: (id: string) => void
  /** The accessible name of the strip. */
  label: string
  className?: string
  /** The content of the selected tab. */
  children?: ReactNode
}) {
  const base = useId()
  const strip = useRef<HTMLDivElement>(null)
  const enabled = tabs.filter((t) => !t.disabled)

  const onKey = (e: KeyboardEvent) => {
    const at = enabled.findIndex((t) => t.id === value)
    const to = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: enabled.length - 1 }[e.key]
    if (to === undefined || !enabled.length) return
    e.preventDefault()
    const next = enabled[(to + enabled.length) % enabled.length]
    onChange(next.id)
    strip.current?.querySelector<HTMLElement>(`[data-tab="${next.id}"]`)?.focus()
  }

  return (
    <div className={className}>
      <div ref={strip} role="tablist" aria-label={label} className="d-tabs d-tabs-border">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            id={`${base}-tab-${t.id}`}
            data-tab={t.id}
            className={cx('d-tab')}
            aria-selected={t.id === value}
            aria-controls={`${base}-panel`}
            tabIndex={t.id === value ? 0 : -1}
            disabled={t.disabled}
            onClick={() => onChange(t.id)}
            onKeyDown={onKey}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`${base}-panel`} aria-labelledby={`${base}-tab-${value}`}>
        {children}
      </div>
    </div>
  )
}
