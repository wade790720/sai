/**
 * A small action menu: a trigger button and a list of items. Keyboard: Enter, Space or ArrowDown opens it and
 * focuses the first item; ArrowUp/ArrowDown/Home/End move; Escape closes and returns focus to the trigger;
 * Tab or a click outside closes it.
 */
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'

export interface MenuItem {
  key: string
  label: string
  onSelect: () => void
  danger?: boolean
}

export function Menu({ label, children, items, className, triggerClass, menuClass, disabled, testId }: {
  /** The trigger's accessible name. */
  label: string
  /** What the trigger shows. */
  children: ReactNode
  items: MenuItem[]
  className?: string
  triggerClass?: string
  menuClass?: string
  disabled?: boolean
  testId?: string
}) {
  const [open, setOpen] = useState(false)
  const wrap = useRef<HTMLSpanElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    list.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
    const outside = (e: MouseEvent) => { if (!wrap.current?.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', outside)
    return () => document.removeEventListener('mousedown', outside)
  }, [open])

  const close = () => { setOpen(false); trigger.current?.focus() }
  const move = (e: KeyboardEvent<HTMLDivElement>) => {
    const all = [...(list.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])]
    const at = all.indexOf(document.activeElement as HTMLElement)
    const go = (i: number) => { e.preventDefault(); all[(i + all.length) % all.length]?.focus() }
    if (e.key === 'ArrowDown') go(at + 1)
    else if (e.key === 'ArrowUp') go(at - 1)
    else if (e.key === 'Home') go(0)
    else if (e.key === 'End') go(all.length - 1)
    else if (e.key === 'Escape') { e.preventDefault(); close() }
    else if (e.key === 'Tab') setOpen(false)
  }

  return (
    <span ref={wrap} className={className}>
      <button ref={trigger} type="button" className={triggerClass} aria-label={label} aria-haspopup="menu" aria-expanded={open}
        disabled={disabled} data-testid={testId} onClick={() => setOpen(!open)}
        onKeyDown={(e) => { if (e.key === 'ArrowDown' && !open) { e.preventDefault(); setOpen(true) } }}>
        {children}
      </button>
      {open && (
        <div ref={list} className={menuClass} role="menu" aria-label={label} onKeyDown={move}>
          {items.map((it) => (
            <button key={it.key} type="button" role="menuitem" tabIndex={-1} data-action={it.key} className={it.danger ? 'is-danger' : undefined}
              onClick={() => { close(); it.onSelect() }}>
              {it.label}
            </button>))}
        </div>
      )}
    </span>
  )
}
