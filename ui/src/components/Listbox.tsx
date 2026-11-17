/**
 * The themed dropdown. The native <select> popup is drawn by
 * the OS and cannot follow the dark theme, so every dropdown uses this list.
 *
 * The open list goes to document.body with position: fixed. An ancestor with
 * a transform, opacity or z-index makes its own stacking context, and a list
 * inside it cannot rise above a sibling of that ancestor (the Home composer
 * covered the View strip's model list this way). From body it is always on top.
 */

import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode, type Ref, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import '../features/settings/model-picker.css'
import { layerRoot } from './cx'
import { Input } from './Input'

const GAP = 6
const MARGIN = 8
/** Below this much room on the preferred side, the list opens on the other side if that side has more. */
const ROOM = 200

/** Fixed position for a list under (or over) its trigger, kept inside the viewport. */
export function placePop(r: { top: number; bottom: number; left: number; right: number; width: number }, vw: number, vh: number, prefer: 'down' | 'up', minWidth = 0): CSSProperties {
  const below = vh - r.bottom - GAP - MARGIN
  const above = r.top - GAP - MARGIN
  const up = prefer === 'up' ? !(above < ROOM && below > above) : below < ROOM && above > below
  const width = Math.min(vw - 2 * MARGIN, Math.max(r.width, minWidth))
  // A list wider than its trigger grows toward the middle of the screen.
  const left = r.left + r.width / 2 > vw / 2 ? r.right - width : r.left
  return {
    position: 'fixed',
    left: Math.max(MARGIN, Math.min(left, vw - MARGIN - width)),
    right: 'auto',
    width,
    maxHeight: Math.max(0, up ? above : below),
    top: up ? 'auto' : r.bottom + GAP,
    bottom: up ? vh - r.top + GAP : 'auto',
  }
}

/** While open: the list's fixed position next to `anchor`, updated on scroll and resize. */
export function usePopStyle(open: boolean, anchor: RefObject<HTMLElement | null>, prefer: 'down' | 'up', minWidth = 0) {
  const [style, setStyle] = useState<CSSProperties>({ visibility: 'hidden' })
  useLayoutEffect(() => {
    if (!open) return
    const update = () => {
      const el = anchor.current
      if (el) setStyle(placePop(el.getBoundingClientRect(), window.innerWidth, window.innerHeight, prefer, minWidth))
    }
    update()
    window.addEventListener('resize', update)
    window.addEventListener('scroll', update, true)
    return () => {
      window.removeEventListener('resize', update)
      window.removeEventListener('scroll', update, true)
    }
  }, [open, anchor, prefer, minWidth])
  return style
}

/**
 * A Ctrl or Meta shortcut (Ctrl+K search, Ctrl+Space hide) closes the list: else the list, on top of
 * everything, would cover the dialog the shortcut opens. The event goes on, so the shortcut still works.
 */
export function closeOnShortcut(target: EventTarget, close: () => void) {
  const onKey = (e: Event) => {
    const k = e as KeyboardEvent
    if (k.ctrlKey || k.metaKey) close()
  }
  // Capture, before a handler can stop the shortcut. An options object: Node's EventTarget (vitest) ignores a bare `true` on remove.
  const opts = { capture: true }
  target.addEventListener('keydown', onKey, opts)
  return () => target.removeEventListener('keydown', onKey, opts)
}

/** While open: a press outside both the trigger's box and the list closes it, and so does a Ctrl/Meta shortcut. */
export function useClickOutside(open: boolean, inside: RefObject<HTMLElement | null>[], close: () => void) {
  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (!inside.some((r) => r.current?.contains(e.target as Node))) close()
    }
    // Capture: a React handler that stops the press (a panel, a canvas) must not keep the list open.
    document.addEventListener('mousedown', onDown, true)
    const stopShortcut = closeOnShortcut(window, close)
    return () => {
      document.removeEventListener('mousedown', onDown, true)
      stopShortcut()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- refs and close are stable for one open
  }, [open])
}

export type SelectOption = {
  value: string
  label: string
  disabled?: boolean
  /** Shared look only. Rows that follow each other with the same group get one heading with their count. */
  group?: string
  /** Shared look only. Drawn before and after the label, in the row and in the trigger (a status dot, a tag). */
  before?: ReactNode
  after?: ReactNode
}

/** A list longer than this gets the search field, when the caller names one. */
const SEARCH_FROM = 8

/** A themed replacement for a native <select>: same value, same onChange (only when the value changes). */
export function Select({ value, options, onChange, label, disabled, className, triggerRef, testId, prefer = 'down', shared = false, placeholder, title, search, emptyText, foot }: {
  value: string
  options: SelectOption[]
  onChange: (value: string) => void
  /** The accessible name (the native select's aria-label). */
  label?: string
  disabled?: boolean
  /** Classes for the trigger button, for the call site's layout. */
  className?: string
  triggerRef?: Ref<HTMLButtonElement>
  testId?: string
  prefer?: 'down' | 'up'
  /** The shared look (components/Select). False draws the look from before the shared controls. */
  shared?: boolean
  /** What the trigger shows when no option has the value. */
  placeholder?: string
  /** The trigger's native hint: the whole value, when the trigger may cut it. */
  title?: string
  /** Shared look only. A search field over a long list; it filters by label and value. */
  search?: { label: string; placeholder?: string }
  /** Shown when the search matches no row. */
  emptyText?: string
  /** Shared look only. A note under the rows. */
  foot?: ReactNode
}) {
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const [query, setQuery] = useState('')
  const root = useRef<HTMLDivElement>(null)
  const pop = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement | null>(null)
  const field = useRef<HTMLInputElement>(null)
  const id = useId()
  const style = usePopStyle(open, root, prefer)
  const close = () => {
    // The search field is in the list; when the list goes, the focus goes back to the trigger.
    if (pop.current?.contains(document.activeElement)) button.current?.focus()
    setOpen(false)
    setQuery('')
  }
  useClickOutside(open, [root, pop], close)
  const current = options.find((o) => o.value === value)
  const searching = shared && !!search && options.length > SEARCH_FROM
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
  /** The next enabled row from `from` in direction `step`, or `from` itself. */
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
    // In the search field, Space, Home and End edit the text.
    if ((e.target as HTMLElement).tagName === 'INPUT' && [' ', 'Home', 'End'].includes(e.key)) return
    // Tab moves on as usual; the other keys belong to the list, not the page or panel around it.
    if (e.key !== 'Tab') {
      e.preventDefault()
      e.stopPropagation()
    }
    keys[e.key]()
  }

  // daisyUI styles list rows as children of <li>; role="none" keeps the listbox > option tree for assistive tech.
  const List = shared ? 'ul' : 'div'
  const row = (o: SelectOption, i: number) => (
    <div
      key={o.value}
      id={`${id}-${i}`}
      role="option"
      data-index={i}
      aria-selected={o.value === value}
      aria-disabled={o.disabled || undefined}
      className={shared
        ? `${i === active ? 'd-menu-focus' : ''}${o.value === value ? ' d-menu-active' : ''}`.trim()
        : `sai-picker__row${i === active ? ' is-active' : ''}${o.value === value ? ' is-selected' : ''}`}
      onMouseEnter={() => !o.disabled && setActive(i)}
      onMouseDown={(e) => e.preventDefault()}
      onClick={() => pick(o)}
    >
      {shared && o.before}
      <span className={shared ? 'sai-listbox__label' : 'sai-picker__id'}>{o.label}</span>
      {shared && o.after}
    </div>
  )
  // Rows that follow each other with the same group are one run; a run with a group is drawn as a named group.
  const runs: { group?: string; rows: [SelectOption, number][] }[] = []
  shown.forEach((o, i) => {
    const last = runs[runs.length - 1]
    if (last && last.group === o.group) last.rows.push([o, i])
    else runs.push({ group: o.group, rows: [[o, i]] })
  })
  return (
    <div className={shared ? 'sai-listbox' : 'sai-picker sai-select'} ref={root} onKeyDown={onKey}>
      <button
        ref={(el) => {
          button.current = el
          if (typeof triggerRef === 'function') triggerRef(el)
          else if (triggerRef) triggerRef.current = el
        }}
        type="button"
        role="combobox"
        data-testid={testId}
        className={`${shared ? 'd-btn d-btn-secondary sai-listbox__trigger' : `sai-picker__trigger${open ? ' is-open' : ''}`}${className ? ` ${className}` : ''}`}
        disabled={disabled}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? `${id}-list` : undefined}
        aria-activedescendant={open ? `${id}-${active}` : undefined}
        aria-label={label}
        title={title}
        onClick={() => (open ? close() : show())}
      >
        {shared && current?.before}
        <span className={shared ? 'sai-listbox__value' : 'sai-picker__id'}>{current?.label ?? placeholder ?? ''}</span>
        {shared && current?.after}
        <svg className={shared ? 'sai-listbox__chev' : 'sai-picker__chev'} viewBox="0 0 16 16" aria-hidden>
          <path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.5" />
        </svg>
      </button>
      {open && createPortal(
        // The shared list is at least as wide as its trigger and grows to its longest row (.sai-listbox__pop);
        // a trigger as narrow as its value would else wrap the longer rows.
        // ponytail: the left edge is placed for the trigger's width, so a much wider list next to the right
        // edge of the window can leave it; measure the list in placePop if a screen shows that.
        <div className={shared ? 'sai-pop sai-listbox__pop' : 'sai-picker__pop is-fixed sai-select__pop'} ref={pop} style={shared ? { ...style, width: undefined, minWidth: style.width } : style}>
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
              />
            </div>
          )}
          <List className={shared ? 'd-menu' : 'sai-picker__list'} role="listbox" id={`${id}-list`} aria-label={label}>
            {shared
              ? runs.map((run) => {
                  const items = run.rows.map(([o, i]) => <li key={o.value} role="none" className={o.disabled ? 'd-menu-disabled' : undefined}>{row(o, i)}</li>)
                  if (run.group === undefined) return items
                  const head = `${id}-g-${run.rows[0][1]}`
                  // The group's name is its label; the count is for the eye only.
                  return (
                    <li key={head} role="none">
                      <ul role="group" aria-labelledby={head} className="sai-listbox__group">
                        <li role="presentation" className="d-menu-title"><span id={head}>{run.group}</span><span aria-hidden>{run.rows.length}</span></li>
                        {items}
                      </ul>
                    </li>
                  )
                })
              : shown.map(row)}
            {shared && !shown.length && emptyText && <li role="presentation" className="sai-listbox__empty">{emptyText}</li>}
          </List>
          {shared && foot && <p className="sai-listbox__foot">{foot}</p>}
        </div>,
        shared ? layerRoot() : document.body,
      )}
    </div>
  )
}
