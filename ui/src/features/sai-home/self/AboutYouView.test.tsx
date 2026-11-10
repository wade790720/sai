/**
 * @vitest-environment happy-dom
 *
 * 「關於你」 has two tabs in a tablist; 「Sai 認識的你」 is the default and the keyboard alone can switch.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import '../../../i18n'
import { AboutYouView } from './AboutYouView'

vi.mock('./SelfModelView', () => ({ SelfModelView: () => <p>model</p> }))
vi.mock('./AboutYouNote', () => ({ AboutYouNote: () => <p>note</p> }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let host: HTMLElement | null = null
afterEach(async () => {
  await act(async () => { root?.unmount() })
  host?.remove()
  root = null; host = null
})

const tabs = () => [...document.querySelectorAll('[role="tab"]')] as HTMLButtonElement[]
const selected = () => tabs().find((t) => t.getAttribute('aria-selected') === 'true')?.textContent
const panel = (id: string) => document.getElementById(id) as HTMLElement
const key = (k: string) => act(async () => { document.activeElement?.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true })) })

describe('AboutYouView', () => {
  it('names the page 關於你 and opens on Sai 認識的你', async () => {
    host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    await act(async () => { root?.render(<AboutYouView />) })
    expect(document.querySelector('h1')?.textContent).toBe('關於你')
    expect(document.querySelector('[role="tablist"]')).not.toBeNull()
    expect(tabs().map((t) => t.textContent)).toEqual(['Sai 認識的你', '你認識的你'])
    expect(selected()).toBe('Sai 認識的你')
    expect(panel('about-panel-sai').hidden).toBe(false)
    expect(panel('about-panel-you').hidden).toBe(true)
    expect(tabs().map((t) => t.tabIndex)).toEqual([0, -1])

    tabs()[0].focus()
    await key('ArrowRight')
    expect(selected()).toBe('你認識的你')
    expect(document.activeElement?.textContent).toBe('你認識的你')
    expect(panel('about-panel-you').hidden).toBe(false)
    expect(panel('about-panel-sai').hidden).toBe(true)
    await key('ArrowRight')
    expect(selected()).toBe('Sai 認識的你')
    await key('End')
    expect(selected()).toBe('你認識的你')
    await key('Home')
    expect(selected()).toBe('Sai 認識的你')
  })
})
