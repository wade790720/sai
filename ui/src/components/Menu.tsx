/**
 * A small action menu: a trigger button and a list of items. Keyboard: Enter, Space or ArrowDown opens it and
 * focuses the first item; ArrowUp/ArrowDown/Home/End move; Escape closes and returns focus to the trigger;
 * Tab or a click outside closes it. An item with `checked` is an on/off item (menuitemcheckbox) and shows a mark
 * while on; picking it closes the menu like any other item.
 */
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { Check } from 'lucide-react'
import { createPortal } from 'react-dom'
import { cx, layerRoot } from './cx'
import { useClickOutside, usePopStyle } from './popover'

export interface MenuItem {
  key: string
  label: string
  /** One line under the label that says what the item does. */
  hint?: string
  onSelect: () => void
  danger?: boolean
  /** The item stays in the list but cannot be picked, e.g. while its action runs. It keeps focus so the arrow keys still work. */
  disabled?: boolean
  /** A small icon before the label. */
  icon?: ReactNode
  /** Set for an on/off item: true while it is on. */
  checked?: boolean
}

const ROWS = '[role="menuitem"],[role="menuitemcheckbox"]'

export function Menu({ label, children, items, className, icon, disabled, testId }: {
  /** The trigger's accessible name. */
  label: string
  /** What the trigger shows. */
  children: ReactNode
  items: MenuItem[]
  className?: string
  /** The trigger shows only an icon: a square button with no ground. */
  icon?: boolean
  disabled?: boolean
  testId?: string
}) {
  const [open, setOpen] = useState(false)
  const wrap = useRef<HTMLSpanElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const style = usePopStyle(open, wrap, 'down', items.some((it) => it.hint) ? 260 : 160)
  // The list is hidden until it has a position; a hidden element cannot take focus.
  const placed = style.visibility !== 'hidden'
  useClickOutside(open, [wrap, list], () => setOpen(false))

  useEffect(() => {
    if (open && placed && !list.current?.contains(document.activeElement)) list.current?.querySelector<HTMLElement>(ROWS)?.focus()
  }, [open, placed])

  const close = () => { setOpen(false); trigger.current?.focus() }
  const move = (e: KeyboardEvent<HTMLUListElement>) => {
    const all = [...(list.current?.querySelectorAll<HTMLElement>(ROWS) ?? [])]
    const at = all.indexOf(document.activeElement as HTMLElement)
    const go = (i: number) => { e.preventDefault(); all[(i + all.length) % all.length]?.focus() }
    if (e.key === 'ArrowDown') go(at + 1)
    else if (e.key === 'ArrowUp') go(at < 0 ? -1 : at - 1)
    else if (e.key === 'Home') go(0)
    else if (e.key === 'End') go(all.length - 1)
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close() }
    // The shared list sits at the end of the workspace; Tab must go on from the trigger, not from there.
    else if (e.key === 'Tab') { trigger.current?.focus(); setOpen(false) }
  }
  const item = (it: MenuItem) => (
    <button key={it.key} type="button" role={it.checked === undefined ? 'menuitem' : 'menuitemcheckbox'} aria-checked={it.checked} tabIndex={-1} data-action={it.key}
      className={it.danger ? 'sai-menu-danger' : undefined} aria-disabled={it.disabled || undefined}
      onClick={() => { if (it.disabled) return; close(); it.onSelect() }}>
      {it.icon}
      {it.icon || it.hint || it.checked !== undefined
        ? <span className="sai-menu-label">{it.label}{it.hint && <small className="sai-menu-hint"> {it.hint}</small>}</span>
        : it.label}
      {it.checked && <Check className="sai-menu-check" size={14} strokeWidth={2} aria-hidden="true" />}
    </button>
  )

  return (
    <span ref={wrap} className={cx('sai-menu', className)}>
      <button ref={trigger} type="button" className={icon ? 'd-btn d-btn-square d-btn-ghost' : 'd-btn d-btn-secondary'} aria-label={label} aria-haspopup="menu" aria-expanded={open}
        disabled={disabled} data-testid={testId} onClick={() => setOpen(!open)}
        onKeyDown={(e) => { if (e.key === 'ArrowDown' && !open) { e.preventDefault(); setOpen(true) } }}>
        {children}
      </button>
      {open && createPortal(
        <div ref={list} className="sai-pop" style={style}>
          {/* daisyUI styles menu rows as children of <li>; role="none" keeps the menu > menuitem tree for assistive tech. */}
          <ul className="d-menu" role="menu" tabIndex={-1} aria-label={label} onKeyDown={move}>
            {items.map((it) => <li key={it.key} role="none">{item(it)}</li>)}
          </ul>
        </div>,
        layerRoot(),
      )}
    </span>
  )
}
