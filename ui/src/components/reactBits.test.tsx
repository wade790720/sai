/**
 * @vitest-environment happy-dom
 *
 * The three controls adapted from React Bits: what Sai added to the originals (keyboard, ARIA, reduced motion,
 * a way to close without a gesture).
 */
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { prefersStill } from './cx'
import { HoldButton } from './HoldButton'
import { ThoughtLine } from './ThoughtLine'
import { Toast } from './Toast'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let host: HTMLElement

function draw(node: ReactNode) {
  if (!root) {
    host = document.createElement('div')
    document.body.append(host)
    root = createRoot(host)
  }
  act(() => root!.render(node))
  return host
}

afterEach(() => {
  act(() => root?.unmount())
  root = null
  document.body.innerHTML = ''
  vi.useRealTimers()
})

const q = <T extends HTMLElement = HTMLElement>(sel: string) => document.querySelector<T>(sel)!
const tick = (ms: number) => act(() => { vi.advanceTimersByTime(ms) })
/** What Enter, Space and a screen reader send to a native button: a click with detail 0. */
const press = (el: Element) => act(() => { el.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 0 })) })
const pointer = (el: Element, type: string) => act(() => { el.dispatchEvent(new PointerEvent(type, { bubbles: true, button: 0, isPrimary: true, pointerId: 1 })) })

function hold(onConfirm = vi.fn()) {
  vi.useFakeTimers()
  draw(<HoldButton confirmLabel="Press again to delete" doneLabel="Deleted" hint="Hold, or press twice" progressLabel="Hold progress" onConfirm={onConfirm}>Hold to delete</HoldButton>)
  return { onConfirm, button: q<HTMLButtonElement>('button'), status: q('[role=status]'), meter: q('[role=progressbar]') }
}

describe('HoldButton', () => {
  it('confirms from the keyboard in two presses, and says each state', () => {
    const { onConfirm, button, status } = hold()
    expect(q(`#${CSS.escape(button.getAttribute('aria-describedby')!)}`).textContent).toBe('Hold, or press twice')
    press(button)
    expect(onConfirm).not.toHaveBeenCalled()
    expect(button.dataset.phase).toBe('confirm')
    expect(status.textContent).toBe('Press again to delete')
    press(button) // too soon: a double press is not a confirmation
    expect(onConfirm).not.toHaveBeenCalled()
    tick(500)
    press(button)
    expect(onConfirm).toHaveBeenCalledTimes(1)
    expect(status.textContent).toBe('Deleted')
  })

  it('Esc, leaving the button, or waiting cancels the question', () => {
    const { onConfirm, button } = hold()
    press(button)
    act(() => { button.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    expect(button.dataset.phase).toBe('idle')
    press(button)
    act(() => { button.dispatchEvent(new FocusEvent('focusout', { bubbles: true })) })
    expect(button.dataset.phase).toBe('idle')
    press(button)
    tick(5100)
    expect(button.dataset.phase).toBe('idle')
    expect(onConfirm).not.toHaveBeenCalled()
  })

  it('confirms after a full hold and reports the progress', () => {
    const { onConfirm, button, meter } = hold()
    pointer(button, 'pointerdown')
    tick(800)
    expect(button.dataset.phase).toBe('holding')
    expect(meter.getAttribute('aria-valuenow')).toBe('50')
    expect(onConfirm).not.toHaveBeenCalled()
    tick(800)
    expect(onConfirm).toHaveBeenCalledTimes(1)
    expect(meter.getAttribute('aria-valuenow')).toBe('100')
  })

  it('letting go early cancels, and the click that follows a failed hold does nothing', () => {
    const { onConfirm, button } = hold()
    pointer(button, 'pointerdown')
    tick(700)
    pointer(button, 'pointerup')
    act(() => { button.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 1 })) })
    tick(2000)
    expect(button.dataset.phase).toBe('idle')
    expect(onConfirm).not.toHaveBeenCalled()
  })

  it('a short tap asks the same question as the keyboard', () => {
    const { onConfirm, button } = hold()
    const tap = () => {
      pointer(button, 'pointerdown')
      tick(80)
      pointer(button, 'pointerup')
      act(() => { button.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 1 })) })
    }
    tap()
    expect(button.dataset.phase).toBe('confirm')
    tick(500)
    tap()
    expect(onConfirm).toHaveBeenCalledTimes(1)
  })
})

describe('Toast that can be closed', () => {
  const closed = async (onClose: ReturnType<typeof vi.fn>) => {
    for (let i = 0; i < 40 && !onClose.mock.calls.length; i++) await act(async () => { await new Promise((r) => setTimeout(r, 25)) })
    return onClose.mock.calls[0]?.[0]
  }

  it('has a named close button; an error is an alert', async () => {
    const onClose = vi.fn()
    draw(<Toast tone="error" onClose={onClose} closeLabel="Close">Failed</Toast>)
    expect(q('.sai-toast').getAttribute('role')).toBe('alert')
    const button = q<HTMLButtonElement>('.sai-toast button')
    expect(button.getAttribute('aria-label')).toBe('Close')
    act(() => button.click())
    expect(await closed(onClose)).toBe('close')
  })

  it('closes on Esc from inside the toast', async () => {
    const onClose = vi.fn()
    draw(<Toast onClose={onClose} closeLabel="Close">Saved</Toast>)
    expect(q('.sai-toast').getAttribute('role')).toBe('status')
    act(() => { q('.sai-toast button').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    expect(await closed(onClose)).toBe('escape')
  })
})

describe('ThoughtLine', () => {
  const line = (working: boolean) =>
    draw(<ThoughtLine working={working} label="Thinking" doneLabel="Thought for" announce={(s) => `Done after ${s.toFixed(1)} seconds`} steps={['Read', 'Write']} />)

  it('is a button that opens and closes the steps, and says when the work ends', () => {
    vi.useFakeTimers()
    line(true)
    const head = q<HTMLButtonElement>('button')
    const steps = q(`#${CSS.escape(head.getAttribute('aria-controls')!)}`)
    expect(head.getAttribute('aria-expanded')).toBe('true')
    expect(q('[role=status]').textContent).toBe('Thinking')
    tick(2300)
    line(false)
    expect(q('[role=status]').textContent).toBe('Done after 2.3 seconds')
    expect(head.getAttribute('aria-expanded')).toBe('false')
    expect(steps.hidden).toBe(true)
    act(() => head.click())
    expect(head.getAttribute('aria-expanded')).toBe('true')
    expect(steps.hidden).toBe(false)
  })

  it('without steps is plain text, not a control', () => {
    draw(<ThoughtLine working label="Thinking" doneLabel="Thought for" announce={() => ''} />)
    expect(document.querySelector('button')).toBeNull()
  })
})

describe('reduced motion', () => {
  it("follows Sai's own switch: the class rm on an ancestor", () => {
    document.body.innerHTML = '<div class="rm"><i id="in"></i></div><i id="out"></i>'
    expect(prefersStill(q('#in'))).toBe(true)
    expect(prefersStill(q('#out'))).toBe(false)
  })
})
