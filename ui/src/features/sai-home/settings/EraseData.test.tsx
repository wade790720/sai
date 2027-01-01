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

  it('names the port of the Sai that already has the data open, in both languages', async () => {
    vi.spyOn(api, 'runtimeEraseStatus').mockRejectedValue(new Error('offline'))
    vi.spyOn(api, 'devServerRefusedBy').mockResolvedValue(18851)
    await act(async () => root.render(<EraseGate><i id="app" /></EraseGate>))
    expect(host.querySelector('#app')).toBeNull()
    expect(host.textContent).toContain('另一個 Sai 正在使用這份資料（連接埠 18851）')
    for (const part of ['重新啟動電腦', 'data.runtimes']) expect(host.textContent).toContain(part)
    await act(async () => { await i18n.changeLanguage('en') })
    expect(host.textContent).toContain('Another Sai is using this data (port 18851)')
    for (const part of ['restart the computer', 'data.runtimes']) expect(host.textContent).toContain(part)
  })

  it('says so when the port of the other Sai is not known', async () => {
    vi.spyOn(api, 'runtimeEraseStatus').mockRejectedValue(new Error('offline'))
    vi.spyOn(api, 'devServerRefusedBy').mockResolvedValue(0)
    await act(async () => root.render(<EraseGate><i id="app" /></EraseGate>))
    expect(host.querySelector('#app')).toBeNull()
    for (const part of ['看不出它的連接埠', '重新啟動電腦', 'data.runtimes']) expect(host.textContent).toContain(part)
    await act(async () => { await i18n.changeLanguage('en') })
    for (const part of ['its port is not known', 'restart the computer', 'data.runtimes']) expect(host.textContent).toContain(part)
  })
})
