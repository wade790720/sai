/**
 * @vitest-environment happy-dom
 *
 * Deleting a conversation asks first in a blocking dialog: the safe answer has the focus; Escape, ✕ and the
 * backdrop keep the conversation; only 刪除 inside the dialog removes it, and the focus never falls to the page.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Conversation } from '../../home/useConversation'
import { ThreadList } from './ThreadList'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k: string) => k }) }))
vi.mock('../highlight/HighlightStore', () => ({ useHighlights: () => ({ items: [], refresh: async () => undefined }) }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
afterEach(() => {
  act(() => root?.unmount())
  root = null
  document.body.innerHTML = ''
})

function draw(removeThread: (id: string) => Promise<boolean>) {
  const conv = {
    threads: [{ id: 't1', title: 'Trip notes', updated_at: new Date().toISOString() }],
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
  act(() => root!.render(<ThreadList conv={conv} />))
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
    // The deleted row's 「⋯」 is gone; the focus goes to 新對話, not to the page.
    expect(document.activeElement?.textContent).toBe('list.new')
  })
})
