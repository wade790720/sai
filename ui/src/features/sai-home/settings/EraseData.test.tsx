/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../../../i18n'
import * as api from '../../../lib/runtimeApi'
import { EraseData } from './EraseData'
import { EraseGate } from './EraseGate'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root
let host: HTMLElement
beforeEach(async () => {
  await i18n.changeLanguage('zh-TW')
  host = document.body.appendChild(document.createElement('div'))
  root = createRoot(host)
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.restoreAllMocks()
})

const type = (value: string) => act(() => {
  const input = host.querySelector('input')!
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
})

describe('delete all data', () => {
  it('asks only after the exact phrase is typed', async () => {
    const request = vi.spyOn(api, 'runtimeRequestErase').mockRejectedValue(new Error('offline'))
    act(() => root.render(<EraseData />))
    const button = host.querySelector('button')!
    type('刪除')
    expect(button.disabled).toBe(true)
    type('刪除全部資料')
    expect(button.disabled).toBe(false)
    await act(async () => { button.click() })
    expect(request).toHaveBeenCalledOnce()
    expect(host.querySelector('[role=alert]')?.textContent).toBe('沒有完成，請再試一次。')
  })

  it('closes the app while a deletion waits, and opens it again on cancel', async () => {
    vi.spyOn(api, 'runtimeEraseStatus').mockResolvedValueOnce({ pending: false, problem: '' }).mockResolvedValue({ pending: true, problem: 'data/a.jsonl' })
    const cancel = vi.spyOn(api, 'runtimeCancelErase').mockResolvedValue({})
    await act(async () => root.render(<EraseGate><i id="app" /></EraseGate>))
    expect(host.querySelector('#app')).not.toBeNull()
    await act(async () => { window.dispatchEvent(new Event('focus')) })
    expect(host.querySelector('#app')).toBeNull()
    expect(host.querySelector('[role=alert]')?.textContent).toContain('data/a.jsonl')
    await act(async () => { host.querySelector('button')!.click() })
    expect(cancel).toHaveBeenCalledOnce()
    expect(host.querySelector('#app')).not.toBeNull()
  })
})
