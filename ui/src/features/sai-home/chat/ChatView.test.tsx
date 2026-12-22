/**
 * @vitest-environment happy-dom
 */
import { act, createRef } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Conversation } from '../../home/useConversation'
import { ChatView } from './ChatView'

vi.mock('react-i18next', () => ({ initReactI18next: { type: '3rdParty', init: () => {} }, useTranslation: () => ({ t: (k: string) => k, i18n: { language: 'zh-TW' } }) }))
vi.mock('./openAnswer', () => ({ useAnswerFocus: () => undefined }))
vi.mock('./answerMix', () => ({ canAskFollowUp: () => false }))
vi.mock('./ChatComposer', () => ({ ChatComposer: () => <textarea aria-label="composer" /> }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
afterEach(() => {
  act(() => root?.unmount())
  root = null
  document.body.innerHTML = ''
})

function draw(over: Record<string, unknown> = {}) {
  const conv = {
    scrollRef: createRef(),
    messages: [],
    reasoning: false,
    phase: -1,
    error: null,
    attachments: { delivery: null },
    reveal: { finish: vi.fn(), subscribe: () => () => undefined, shown: () => null },
    revealing: false,
    submit: vi.fn(),
    threads: [{ id: 't1', title: 'Trip notes', updated_at: new Date().toISOString() }],
    threadsState: { kind: 'ready' },
    threadId: null,
    threadTitle: '',
    input: '',
    setInput: vi.fn(),
    stop: vi.fn(),
    openThread: vi.fn(),
    startNewThread: vi.fn(),
    ...over,
  } as unknown as Conversation
  const host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(<ChatView conv={conv} onComposerFocusChange={() => undefined} />))
}

const toggle = () => document.querySelector<HTMLElement>('.sn-chat-listtoggle')!
const composer = () => document.querySelector<HTMLElement>('textarea')!
const isOpen = () => document.querySelector('.sn-chat')!.classList.contains('is-list-open')
const click = (el: Element, detail: number) => act(() => { el.dispatchEvent(new MouseEvent('click', { bubbles: true, detail })) })

function openList() {
  act(() => toggle().click())
  expect(isOpen()).toBe(true)
}

describe('an answer that broke off', () => {
  it('shows its text under the question, says it did not finish, and offers a retry', () => {
    const submit = vi.fn()
    draw({ input: 'MOCK question', brokenAnswer: 'MOCK half', attachments: { delivery: { kind: 'unanswered' } }, submit })
    expect(document.querySelector('.sn-chat-stream')!.textContent).toBe('MOCK questionMOCK halfphase.failedunsent.retry')
    act(() => document.querySelector<HTMLElement>('.sn-chat-unsent-state button')!.click())
    expect(submit).toHaveBeenCalledOnce()
  })
})

describe('the chat list over a narrow conversation', () => {
  it('a press outside on plain text closes it and gives the focus to the toggle', () => {
    draw()
    openList()
    ;(document.activeElement as HTMLElement).blur()
    click(document.querySelector('.sn-chat-stream')!, 1)
    expect(isOpen()).toBe(false)
    expect(document.activeElement).toBe(toggle())
  })

  it('a press outside on the composer closes it and leaves the focus there', () => {
    draw()
    openList()
    composer().focus()
    click(composer(), 1)
    expect(isOpen()).toBe(false)
    expect(document.activeElement).toBe(composer())
  })

  it('a pointer pick focuses the toggle, a keyboard pick the composer', () => {
    draw()
    openList()
    click(document.querySelector('.sn-chat-item-title')!, 1)
    expect(isOpen()).toBe(false)
    expect(document.activeElement).toBe(toggle())
    openList()
    click(document.querySelector('.sn-chat-item-title')!, 0)
    expect(document.activeElement).toBe(composer())
  })
})
