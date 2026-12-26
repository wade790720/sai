/**
 * The themed dropdown. The native <select> popup is drawn by
 * the OS and cannot follow the dark theme, so every dropdown uses this list.
 *
 * The open list goes to document.body with position: fixed. An ancestor with
 * a transform, opacity or z-index makes its own stacking context, and a list
 * inside it cannot rise above a sibling of that ancestor. From body it is
 * always on top.
 */

import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { layerRoot } from './cx'
import { Input } from './Input'
import { useClickOutside, usePopStyle } from './popover'

export type SelectOption = {
  value: string
  label: string
  disabled?: boolean
  /** Rows that follow each other with the same group get one heading with their count. */
  group?: string
  /** Drawn before and after the label, in the row and in the trigger (a status dot, a tag). */
  before?: ReactNode
  after?: ReactNode
}

const SEARCH_FROM = 8

/** A themed replacement for a native <select>: same value, same onChange (only when the value changes). */
export function Select({ value, options, onChange, label, disabled, className, testId, prefer = 'down', placeholder, title, search, emptyText, foot }: {
  value: string
  options: SelectOption[]
  onChange: (value: string) => void
  /** The accessible name (the native select's aria-label). */
  label?: string
  disabled?: boolean
  /** Classes for the trigger button, for the call site's layout. */
  className?: string
  testId?: string
  prefer?: 'down' | 'up'
  /** What the trigger shows when no option has the value. */
  placeholder?: string
  /** The trigger's native hint: the whole value, when the trigger may cut it. */
  title?: string
  /** A search field over a long list; it filters by label and value. */
  search?: { label: string; placeholder?: string }
  /** Shown when the search matches no row. */
  emptyText?: string
  /** A note under the rows. */
  foot?: ReactNode
}) {
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const [query, setQuery] = useState('')
  const root = useRef<HTMLDivElement>(null)
  const pop = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const field = useRef<HTMLInputElement>(null)
  const id = useId()
  const style = usePopStyle(open, root, prefer, 0, pop)
  const close = () => {
    if (pop.current?.contains(document.activeElement)) button.current?.focus()
    setOpen(false)
    setQuery('')
  }
  useClickOutside(open, [root, pop], close)
  const current = options.find((o) => o.value === value)
  const searching = !!search && options.length > SEARCH_FROM
  const q = query.trim().toLowerCase()
  const shown = searching && q ? options.filter((o) => o.label.toLowerCase().includes(q) || o.value.toLowerCase().includes(q)) : options
  // The list is hidden until it has a place, and a hidden field cannot take the focus: focus it once it is placed.
  const placed = style.visibility !== 'hidden'
  useEffect(() => {
    if (open && searching && placed) field.current?.focus()
  }, [open, searching, placed])

  useEffect(() => {
    if (open) pop.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [active, open])

  const show = () => {
    const i = options.findIndex((o) => o.value === value)
    setActive(i >= 0 ? i : Math.max(0, options.findIndex((o) => !o.disabled)))
    setOpen(true)
  }
  const pick = (o: SelectOption) => {
    if (o.disabled) return
    close()
    if (o.value !== value) onChange(o.value)
  }
  const move = (from: number, step: number) => {
    for (let i = from + step; i >= 0 && i < shown.length; i += step) if (!shown[i].disabled) return i
    return from
  }

  const onKey = (e: React.KeyboardEvent) => {
    // While an input method composes text (注音), Enter and the arrows belong to it, not the list.
    if (disabled || e.nativeEvent.isComposing) return
    if (!open) {
      if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(e.key)) {
        e.preventDefault()
        show()
      }
      return
    }
    const keys: Record<string, () => void> = {
      Escape: close,
      Tab: close,
      ArrowDown: () => setActive((i) => move(i, 1)),
      ArrowUp: () => setActive((i) => move(i, -1)),
      Home: () => setActive(move(-1, 1)),
      End: () => setActive(move(shown.length, -1)),
      Enter: () => shown[active] && pick(shown[active]),
      ' ': () => shown[active] && pick(shown[active]),
    }
    if (!keys[e.key]) return
    if ((e.target as HTMLElement).tagName === 'INPUT' && [' ', 'Home', 'End'].includes(e.key)) return
    if (e.key !== 'Tab') {
      e.preventDefault()
      e.stopPropagation()
    }
    keys[e.key]()
  }

  // daisyUI styles list rows as children of <li>; role="none" keeps the listbox > option tree for assistive tech.
  const row = (o: SelectOption, i: number) => (
    <button
      key={o.value}
      type="button"
      tabIndex={-1}
      id={`${id}-${i}`}
      role="option"
      data-index={i}
      aria-selected={o.value === value}
      aria-disabled={o.disabled || undefined}
      className={`${i === active ? 'd-menu-focus' : ''}${o.value === value ? ' d-menu-active' : ''}`.trim()}
      onMouseEnter={() => !o.disabled && setActive(i)}
      onMouseDown={(e) => e.preventDefault()}
      onClick={() => pick(o)}
      // Assistive technology can focus a row; the keys then act on that row.
      onFocus={() => setActive(i)}
      onKeyDown={onKey}
    >
      {o.before}
      <span className="sai-listbox__label">{o.label}</span>
      {o.after}
    </button>
  )
  const runs: { group?: string; rows: [SelectOption, number][] }[] = []
  shown.forEach((o, i) => {
    const last = runs[runs.length - 1]
    if (last && last.group === o.group) last.rows.push([o, i])
    else runs.push({ group: o.group, rows: [[o, i]] })
  })
  return (
    <div className="sai-listbox" ref={root}>
      <button
        ref={button}
        type="button"
        role="combobox"
        data-testid={testId}
        className={`d-btn d-btn-secondary sai-listbox__trigger${className ? ` ${className}` : ''}`}
        disabled={disabled}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? `${id}-list` : undefined}
        aria-activedescendant={open ? `${id}-${active}` : undefined}
        aria-label={label}
        title={title}
        onClick={() => (open ? close() : show())}
        onKeyDown={onKey}
      >
        {current?.before}
        <span className="sai-listbox__value">{current?.label ?? placeholder ?? ''}</span>
        {current?.after}
        <svg className="sai-listbox__chev" viewBox="0 0 16 16" aria-hidden>
          <path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.5" />
        </svg>
      </button>
      {open && createPortal(
        <div className="sai-pop sai-listbox__pop" ref={pop} style={{ ...style, width: undefined, minWidth: style.width }}>
          {searching && (
            <div className="sai-listbox__search">
              <Input
                ref={field}
                variant="search"
                spellCheck={false}
                value={query}
                placeholder={search.placeholder ?? search.label}
                aria-label={search.label}
                aria-controls={`${id}-list`}
                aria-activedescendant={shown[active] ? `${id}-${active}` : undefined}
                onChange={(e) => { setQuery(e.target.value); setActive(0) }}
                onKeyDown={onKey}
              />
            </div>
          )}
          <ul className="d-menu" role="listbox" id={`${id}-list`} aria-label={label}>
            {runs.map((run) => {
              const items = run.rows.map(([o, i]) => <li key={o.value} role="none" className={o.disabled ? 'd-menu-disabled' : undefined}>{row(o, i)}</li>)
              if (run.group === undefined) return items
              const head = `${id}-g-${run.rows[0][1]}`
              return (
                <li key={head} role="none">
                  <ul role="group" aria-labelledby={head} className="sai-listbox__group">
                    <li role="presentation" className="d-menu-title"><span id={head}>{run.group}</span><span aria-hidden>{run.rows.length}</span></li>
                    {items}
                  </ul>
                </li>
              )
            })}
            {!shown.length && emptyText && <li role="presentation" className="sai-listbox__empty">{emptyText}</li>}
          </ul>
          {foot && <p className="sai-listbox__foot">{foot}</p>}
        </div>,
        layerRoot(),
      )}
    </div>
  )
}
