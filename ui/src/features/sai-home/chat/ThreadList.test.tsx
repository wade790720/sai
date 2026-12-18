/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Conversation } from '../../home/useConversation'
import { ThreadList } from './ThreadList'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k: string) => k, i18n: { language: 'zh-TW' } }) }))
vi.mock('../highlight/useHighlights', () => ({ useHighlights: () => ({ items: [], refresh: async () => undefined }) }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
afterEach(() => {
  act(() => root?.unmount())
  root = null
  document.body.innerHTML = ''
})

const TRIP = [{ id: 't1', title: 'Trip notes', updated_at: new Date().toISOString() }]

function draw(removeThread: (id: string) => Promise<boolean>, onClose?: () => void, onPick?: (byKeyboard: boolean) => void, threads = TRIP) {
  const conv = {
    threads,
    threadsState: { kind: 'ready' },
    threadId: 't1',
    startNewThread: vi.fn(),
    openThread: vi.fn(),
    renameThread: vi.fn(),
    removeThread,
  } as unknown as Conversation
  const host = document.createElement('div')
  host.className = 'v84-workspace'
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(<ThreadList conv={conv} onClose={onClose} onPick={onPick} />))
  return conv
}

const button = (name: string) => [...document.querySelectorAll<HTMLElement>('button, [role=menuitem]')].find((b) => b.textContent === name || b.getAttribute('aria-label') === name)!

function askDelete() {
  act(() => button('list.more').click())
  act(() => button('list.delete').click())
}

describe('deleting a conversation', () => {
  it('opens a modal with the title, the focus on 取消, and Escape keeps the conversation', () => {
    const removeThread = vi.fn(async () => true)
    draw(removeThread)
    askDelete()
    const dialog = document.querySelector('[role=dialog]')!
    expect(dialog.getAttribute('aria-modal')).toBe('true')
    expect(dialog.textContent).toContain('Trip notes')
    expect(document.activeElement?.textContent).toBe('list.cancel')
    act(() => { document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    expect(document.querySelector('[role=dialog]')).toBeNull()
    expect(removeThread).not.toHaveBeenCalled()
    expect(document.activeElement?.getAttribute('aria-label')).toBe('list.more')
  })

  it('✕ and a press on the backdrop close it without deleting', () => {
    const removeThread = vi.fn(async () => true)
    draw(removeThread)
    askDelete()
    act(() => document.querySelector<HTMLElement>('[role=dialog] .sai-dialog-shell__header button')!.click())
    expect(document.querySelector('[role=dialog]')).toBeNull()
    askDelete()
    const backdrop = document.querySelector('.sai-dialog-shell__backdrop')!
    act(() => { backdrop.dispatchEvent(new MouseEvent('mousedown', { bubbles: true })) })
    expect(document.querySelector('[role=dialog]')).toBeNull()
    expect(removeThread).not.toHaveBeenCalled()
  })

  it('removes it only from the danger button in the dialog', async () => {
    const removeThread = vi.fn(async () => true)
    draw(removeThread)
    askDelete()
    const danger = document.querySelector<HTMLButtonElement>('[role=dialog] .d-btn-error')!
    expect(danger.textContent).toBe('list.delete')
    await act(async () => danger.click())
    expect(removeThread).toHaveBeenCalledWith('t1')
    expect(document.querySelector('[role=dialog]')).toBeNull()
    expect(document.activeElement?.textContent).toBe('list.new')
  })
})

describe('the list over a narrow conversation', () => {
  const escape = (el: Element) => act(() => { el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })

  it('closes on Escape and from its close button', () => {
    const onClose = vi.fn()
    draw(vi.fn(async () => true), onClose)
    escape(document.querySelector('input')!)
    act(() => button('list.close').click())
    expect(onClose).toHaveBeenCalledTimes(2)
  })

  it('lets Escape cancel a rename or the delete dialog first', () => {
    const onClose = vi.fn()
    draw(vi.fn(async () => true), onClose)
    act(() => button('list.more').click())
    act(() => button('list.rename').click())
    escape(document.querySelector('input[aria-label="list.rename"]')!)
    expect(document.querySelector('input[aria-label="list.rename"]')).toBeNull()
    askDelete()
    escape(document.activeElement!)
    expect(document.querySelector('[role=dialog]')).toBeNull()
    expect(onClose).not.toHaveBeenCalled()
  })

  it('gives the focus back to the menu button after a rename, so the next Escape closes the list', () => {
    const onClose = vi.fn()
    draw(vi.fn(async () => true), onClose)
    for (const key of ['Escape', 'Enter']) {
      act(() => button('list.more').click())
      act(() => button('list.rename').click())
      const input = document.querySelector('input[aria-label="list.rename"]')!
      act(() => { input.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true })) })
      expect(document.activeElement?.getAttribute('aria-label')).toBe('list.more')
    }
    escape(document.activeElement!)
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('keeps the focus on the menu button when the delete dialog closes from its backdrop', () => {
    draw(vi.fn(async () => true), vi.fn())
    askDelete()
    const press = new MouseEvent('mousedown', { bubbles: true, cancelable: true })
    act(() => { document.querySelector('.sai-dialog-shell__backdrop')!.dispatchEvent(press) })
    expect(press.defaultPrevented).toBe(true)
    expect(document.activeElement?.getAttribute('aria-label')).toBe('list.more')
  })

  it('moves the focus to 新對話 after a delete, even when the reload moves the next row to another group', async () => {
    const now = Date.now()
    const onClose = vi.fn()
    const conv = draw(vi.fn(async () => true), onClose, undefined, [
      { id: 't1', title: 'Trip notes', updated_at: new Date(now).toISOString() },
      { id: 't2', title: 'Recipes', updated_at: new Date(now - 400 * 86400000).toISOString() },
    ])
    act(() => document.querySelector<HTMLElement>('[data-thread="t1"] [aria-haspopup="menu"]')!.click())
    act(() => button('list.delete').click())
    await act(async () => document.querySelector<HTMLButtonElement>('[role=dialog] .d-btn-error')!.click())
    expect(document.activeElement?.textContent).toBe('list.new')
    const reloaded = { ...conv, threads: [{ id: 't2', title: 'Recipes', updated_at: new Date(now).toISOString() }] } as unknown as Conversation
    act(() => root!.render(<ThreadList conv={reloaded} onClose={onClose} />))
    expect(document.activeElement?.textContent).toBe('list.new')
    act(() => { document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('tells a keyboard pick from a pointer pick', () => {
    const onPick = vi.fn()
    draw(vi.fn(async () => true), vi.fn(), onPick)
    const row = document.querySelector('.sn-chat-item-title')!
    act(() => { row.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 1 })) })
    act(() => { row.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 0 })) })
    expect(onPick.mock.calls).toEqual([[false], [true]])
  })
})
