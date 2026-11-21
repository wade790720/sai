/**
 * @vitest-environment happy-dom
 *
 * The shared notice and hint: closing a notice (button, Esc, swipe), the paused timer, where focus goes back,
 * the hint's first delay and warm-up, and both reduced-motion switches.
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { act, StrictMode, useEffect, useState, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import '../i18n'
import { Dialog } from './Dialog'
import { Menu } from './Menu'
import { TOAST_EDGE, TOAST_EXIT_MS, TOAST_MS, ToastProvider, useToast, type ShowToast, type ToastTone } from './Toast'
import { TOOLTIP_DELAY_MS, TOOLTIP_WARM_MS, Tooltip } from './Tooltip'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null

function draw(node: ReactNode) {
  const host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(node))
  return host
}

beforeEach(() => { vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'performance', 'Date'] }) })
afterEach(() => {
  act(() => root?.unmount())
  root = null
  document.body.innerHTML = ''
  // Let every hint go cold again, so one test's warm-up does not reach the next.
  vi.advanceTimersByTime(TOOLTIP_WARM_MS + 1)
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const q = <T extends HTMLElement = HTMLElement>(sel: string) => document.querySelector<T>(sel)
const wait = (ms: number) => act(() => { vi.advanceTimersByTime(ms) })
const escape = (el: Element = document.activeElement ?? document.body) =>
  act(() => { el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })) })
const notices = () => [...document.querySelectorAll('.sai-toast')].map((n) => n.querySelector('.sai-toast__body')!.textContent)

/** A button that shows a notice, the way every screen does it. */
function Trigger({ id, message, tone }: { id: string; message: string; tone?: ToastTone }) {
  const toast = useToast()
  return <button id={id} onClick={() => toast(message, tone)}>{id}</button>
}

function page(extra?: ReactNode) {
  draw(<ToastProvider><main><Trigger id="save" message="Saved" /><Trigger id="fail" message="Failed" tone="error" />{extra}</main></ToastProvider>)
}

/** Clicks a trigger after giving it focus, as a keyboard press does. */
function press(id: string) {
  const b = q(`#${id}`)!
  act(() => { b.focus(); b.click() })
}

describe('Toast through the provider', () => {
  it('the live regions are in the page and empty first; each notice is added to one of them, the cards have no live role', () => {
    page()
    const status = q('.sai-toast-live[role=status]')!
    const alert = q('.sai-toast-live[role=alert]')!
    expect([status.getAttribute('aria-live'), alert.getAttribute('aria-live')]).toEqual(['polite', 'assertive'])
    expect([status.textContent, alert.textContent]).toEqual(['', ''])
    press('save')
    press('fail')
    expect([status.textContent, alert.textContent]).toEqual(['Saved', 'Failed'])
    expect(document.querySelectorAll('.sai-toast-stack [role], .sai-toast-stack [aria-live]').length).toBe(0)
  })

  it('the close button closes it after the short fade', () => {
    page()
    press('save')
    const close = q('.sai-toast__close')!
    expect(close.getAttribute('aria-label')).toBeTruthy()
    act(() => close.click())
    expect(notices()).toEqual(['Saved'])
    wait(TOAST_EXIT_MS)
    expect(notices()).toEqual([])
  })

  it('Esc closes the newest notice at once and leaves focus on the control that showed it', () => {
    page()
    press('save')
    press('fail')
    escape()
    expect(notices()).toEqual(['Saved'])
    expect(document.activeElement?.id).toBe('fail')
    escape()
    expect(notices()).toEqual([])
  })

  it('closes itself after its time', () => {
    page()
    press('save')
    wait(TOAST_MS - 1)
    expect(notices()).toEqual(['Saved'])
    wait(1 + TOAST_EXIT_MS)
    expect(notices()).toEqual([])
  })

  it('closes itself after its time under StrictMode, which mounts every effect twice in development', () => {
    draw(<StrictMode><ToastProvider><main><Trigger id="save" message="Saved" /></main></ToastProvider></StrictMode>)
    press('save')
    wait(TOAST_MS - 1)
    expect(notices()).toEqual(['Saved'])
    wait(1 + TOAST_EXIT_MS)
    expect(notices()).toEqual([])
  })

  it('the timer waits while the mouse is on the notice, and runs again when it leaves', () => {
    page()
    press('save')
    const card = q('.sai-toast')!
    wait(1000)
    act(() => { card.dispatchEvent(new PointerEvent('pointerover', { bubbles: true, pointerType: 'mouse' })) })
    wait(TOAST_MS * 3)
    expect(notices()).toEqual(['Saved'])
    act(() => { card.dispatchEvent(new PointerEvent('pointerout', { bubbles: true, pointerType: 'mouse', relatedTarget: document.body })) })
    wait(TOAST_MS - 1000 - 1)
    expect(notices()).toEqual(['Saved'])
    wait(1 + TOAST_EXIT_MS)
    expect(notices()).toEqual([])
  })

  it('the timer waits while keyboard focus is in the notice', () => {
    page()
    press('save')
    act(() => q('.sai-toast__close')!.focus())
    wait(TOAST_MS * 3)
    expect(notices()).toEqual(['Saved'])
  })

  it('closed from inside by keyboard, focus goes back to the control that showed it', () => {
    page()
    press('save')
    act(() => q('.sai-toast__close')!.focus())
    escape()
    expect(notices()).toEqual([])
    expect(document.activeElement?.id).toBe('save')

    press('save')
    act(() => q('.sai-toast__close')!.focus())
    act(() => q('.sai-toast__close')!.click()) // Enter on a button is a click
    wait(TOAST_EXIT_MS)
    expect(document.activeElement?.id).toBe('save')
  })

  it('when that control is gone, focus goes to the main area, not the top of the page', () => {
    page()
    press('save')
    act(() => q('.sai-toast__close')!.focus())
    q('#save')!.remove()
    escape()
    expect(document.activeElement).toBe(q('main'))
    expect(document.activeElement).not.toBe(document.body)
  })

  it('a notice that times out leaves focus where it is and does not scroll the page', () => {
    page()
    press('save')
    const save = q('#save')!
    act(() => save.blur())
    expect(document.activeElement).toBe(document.body)
    const focus = vi.spyOn(save, 'focus')
    wait(TOAST_MS + TOAST_EXIT_MS)
    expect(notices()).toEqual([])
    expect(document.activeElement).toBe(document.body)
    expect(focus).not.toHaveBeenCalled()
  })

  it('a notice pushed out by a 4th hands its focus back like a user close', () => {
    let toast: ShowToast = () => undefined
    function Grab() { const show = useToast(); useEffect(() => { toast = show }); return null }
    page(<Grab />)
    press('save')
    act(() => q('.sai-toast__close')!.focus())
    act(() => { toast('B'); toast('C'); toast('D') })
    expect(notices()).toEqual(['B', 'C', 'D'])
    expect(document.activeElement?.id).toBe('save')
  })

  it('a swipe toward the edge closes it; a short pull or a pull away springs back', () => {
    page()
    press('save')
    expect(q('.sai-toast-stack')!.getAttribute('data-edge')).toBe(TOAST_EDGE)
    const card = q('.sai-toast')!
    // The edge the stack sits on: up for the top, down for the bottom.
    const out = TOAST_EDGE === 'top' ? -1 : 1
    const pointer = (type: string, y: number) => act(() => { card.dispatchEvent(new PointerEvent(type, { bubbles: true, button: 0, pointerId: 1, clientY: y })) })
    pointer('pointerdown', 100)
    pointer('pointermove', 100 + out * 10)
    pointer('pointerup', 100 + out * 10)
    expect(card.style.transform).toBe('')
    pointer('pointerdown', 100)
    pointer('pointermove', 100 - out * 60)
    expect(card.style.transform).toBe('')
    pointer('pointerup', 100 - out * 60)
    wait(TOAST_EXIT_MS)
    expect(notices()).toEqual(['Saved'])
    pointer('pointerdown', 100)
    pointer('pointermove', 100 + out * 60)
    pointer('pointerup', 100 + out * 60)
    wait(TOAST_EXIT_MS)
    expect(notices()).toEqual([])
  })

  it.each([
    ['Sai\'s switch (class rm on the workspace)', () => { document.body.classList.add('rm') }],
    ['the system setting', () => { vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('reduce') })) }],
  ])('with reduced motion from %s the close button closes at once, with no fade', (_name, reduce) => {
    reduce()
    page()
    press('save')
    act(() => q('.sai-toast__close')!.click())
    expect(notices()).toEqual([])
    document.body.classList.remove('rm')
  })
})

describe('Esc with other layers open', () => {
  function WithDialog() {
    const [open, setOpen] = useState(false)
    return (
      <>
        <button id="open" onClick={() => setOpen(true)}>open</button>
        <Dialog open={open} onClose={() => setOpen(false)} title="T" closeLabel="Close"><button id="inner">x</button></Dialog>
      </>
    )
  }
  const dialog = () => q('[role=dialog]')

  it.each([1, 3])('with a dialog and %i notice(s), one Esc closes the dialog and the notices stay', (n) => {
    page(<WithDialog />)
    for (let i = 0; i < n; i += 1) press('save')
    act(() => q('#open')!.click())
    expect(dialog()).not.toBeNull()
    escape()
    expect(dialog()).toBeNull()
    expect(notices()).toEqual(Array(n).fill('Saved'))
  })

  it('with a dialog open, Esc from inside the notice stack closes the notice and not the dialog', () => {
    page(<WithDialog />)
    press('save')
    act(() => q('#open')!.click())
    act(() => q('.sai-toast__close')!.focus())
    escape()
    expect(notices()).toEqual([])
    expect(dialog()).not.toBeNull()
  })

  it('with a menu open, Esc closes the menu and the notice stays', () => {
    page(<Menu label="More" items={[{ key: 'a', label: 'A', onSelect: () => undefined }]}>More</Menu>)
    press('save')
    act(() => q<HTMLButtonElement>('[aria-haspopup=menu]')!.click())
    const menu = q('[role=menu]')!
    expect(menu).not.toBeNull()
    escape(menu.querySelector('[role=menuitem]')!)
    expect(q('[role=menu]')).toBeNull()
    expect(notices()).toEqual(['Saved'])
  })

  it('with an inline rename field focused, Esc cancels the rename and the notice stays', () => {
    function Rename() {
      const [editing, setEditing] = useState(true)
      return editing ? <input id="rename" onKeyDown={(e) => { if (e.key === 'Escape') setEditing(false) }} /> : <span id="renamed" />
    }
    page(<Rename />)
    press('save')
    act(() => q('#rename')!.focus())
    escape()
    expect(q('#rename')).toBeNull()
    expect(notices()).toEqual(['Saved'])
  })

  it('with focus in the workspace panel, Esc closes the panel and the notice stays', () => {
    function Panel() {
      const [open, setOpen] = useState(true)
      return open ? <div className="v84r-panelwrap" onKeyDown={(e) => { if (e.key === 'Escape') setOpen(false) }}><button id="inpanel">x</button></div> : null
    }
    page(<Panel />)
    press('save')
    act(() => q('#inpanel')!.focus())
    escape()
    expect(q('.v84r-panelwrap')).toBeNull()
    expect(notices()).toEqual(['Saved'])
  })

  it('a hint opened by the mouse, with focus elsewhere, does not keep Esc from the notice', () => {
    page(<Tooltip label="hint"><button id="hinted">h</button></Tooltip>)
    press('save')
    act(() => { q('.sai-tooltip-anchor')!.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })) })
    wait(TOOLTIP_DELAY_MS)
    expect(q('[role=tooltip]')).not.toBeNull()
    escape()
    expect(notices()).toEqual([])
  })

  it('a hint on the focused control takes the Esc first', () => {
    page(<Tooltip label="hint"><button id="hinted">h</button></Tooltip>)
    press('save')
    act(() => q('#hinted')!.focus())
    wait(TOOLTIP_DELAY_MS)
    escape()
    expect(q('[role=tooltip]')).toBeNull()
    expect(notices()).toEqual(['Saved'])
  })

  it('with a star-map selection, the engine gets the Esc and the notice stays', () => {
    page(<svg id="map" className="csel" />)
    press('save')
    escape(document.body)
    expect(notices()).toEqual(['Saved'])
  })

  it('a focused switch has no Esc of its own, so Esc closes the notice', () => {
    page(<input id="sw" type="checkbox" role="switch" />)
    press('save')
    act(() => q('#sw')!.focus())
    escape(q('#sw')!)
    wait(TOAST_EXIT_MS)
    expect(notices()).toEqual([])
  })

  it('with nothing else open, Esc closes the newest notice', () => {
    page()
    press('save')
    press('fail')
    escape(document.body)
    expect(notices()).toEqual(['Saved'])
  })
})

describe('Tooltip warm-up', () => {
  const hint = () => q('[role=tooltip]')?.textContent ?? null
  const over = (el: Element) => act(() => { el.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })) })
  const out = (el: Element) => act(() => { el.dispatchEvent(new MouseEvent('mouseout', { bubbles: true, relatedTarget: document.body })) })
  function row() {
    draw(<>{['A', 'B'].map((k) => <Tooltip key={k} label={`hint ${k}`}><button id={k}>{k}</button></Tooltip>)}</>)
    return [...document.querySelectorAll('.sai-tooltip-anchor')]
  }

  it('the first hint waits, the next one within the warm time shows at once', () => {
    const [a, b] = row()
    over(a)
    wait(TOOLTIP_DELAY_MS - 1)
    expect(hint()).toBeNull()
    wait(1)
    expect(hint()).toBe('hint A')
    out(a)
    over(b)
    expect(hint()).toBe('hint B')
  })

  it('after the warm time the hint waits again', () => {
    const [a, b] = row()
    over(a)
    wait(TOOLTIP_DELAY_MS)
    out(a)
    wait(TOOLTIP_WARM_MS)
    over(b)
    expect(hint()).toBeNull()
    wait(TOOLTIP_DELAY_MS)
    expect(hint()).toBe('hint B')
  })

  it('keyboard focus follows the same two delays', () => {
    row()
    act(() => q('#A')!.focus())
    expect(hint()).toBeNull()
    wait(TOOLTIP_DELAY_MS)
    expect(hint()).toBe('hint A')
    expect(q('#A')!.getAttribute('aria-describedby')).toBe(q('[role=tooltip]')!.id)
    act(() => q('#B')!.focus())
    expect(hint()).toBe('hint B')
  })

  it('leaving before the delay shows nothing', () => {
    const [a] = row()
    over(a)
    out(a)
    wait(TOOLTIP_DELAY_MS * 2)
    expect(hint()).toBeNull()
  })
})

describe('reduced motion in the shared CSS', () => {
  const css = readFileSync(join(__dirname, '../design/components.css'), 'utf8')
  it('both switches turn off the notice and hint transitions', () => {
    const flat = css.replace(/\s+/g, ' ')
    expect(flat).toContain('.rm :is(.sai-toast--closable, .sai-tooltip) { transition: none; }')
    expect(flat).toMatch(/@media \(prefers-reduced-motion: reduce\) \{ :is\(\.sai-toast--closable, \.sai-tooltip\) \{ transition: none; \} \}/)
  })

  it('the notice and hint animate only transform and opacity', () => {
    const rules = css.replace(/\s+/g, ' ').match(/\.sai-(toast|tooltip)[^{]*\{[^}]*\}/g) ?? []
    const animated = rules.flatMap((r) => [...r.matchAll(/transition: ([^;]+);/g)].map((m) => m[1])).filter((v) => v !== 'none')
    expect(animated.length).toBeGreaterThan(0)
    for (const v of animated) for (const part of v.split(',')) expect(part.trim().split(' ')[0]).toMatch(/^(opacity|transform)$/)
  })
})
