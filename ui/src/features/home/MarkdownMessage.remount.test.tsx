/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import '../../i18n'
import type { Citation } from '../../lib/runtimeApi'

vi.mock('./copyText', () => ({ copyText: vi.fn(async () => true) }))
const { MarkdownMessage } = await import('./MarkdownMessage')

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let host: HTMLElement | null = null
afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
})

const content = '看這段：\n\n```ts\nconst a = 1\n```\n\n答案 [1]'
const citations = [{ id: '1', title: '一份來源' }] as Citation[]

describe('a parent redraw', () => {
  it('keeps the code block mounted, so its copied state survives', async () => {
    host = document.createElement('div')
    document.body.append(host)
    root = createRoot(host)
    const draw = () => act(() => root!.render(<MarkdownMessage content={content} citations={citations} />))
    draw()
    const block = host.querySelector('.sai-code')
    const before = block!.textContent
    const button = host.querySelector<HTMLButtonElement>('.sai-code button')
    await act(async () => button!.click())
    const copiedText = host.querySelector('.sai-code')!.textContent
    expect(copiedText).not.toBe(before)
    draw()
    expect(host.querySelector('.sai-code')).toBe(block)
    expect(host.querySelector('.sai-code')!.textContent).toBe(copiedText)
  })
})
