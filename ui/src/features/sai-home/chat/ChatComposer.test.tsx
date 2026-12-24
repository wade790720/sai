/**
 * @vitest-environment happy-dom
 */
import { act, useState } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ResearchProvider, type ResearchUi } from '../../home/useResearch'
import { AttachmentsProvider } from '../../home/attachments/attachmentsContext'
import type { AttachmentsApi } from '../../home/attachments/useAttachments'
import { ChatComposer } from './ChatComposer'

vi.mock('react-i18next', () => ({ initReactI18next: { type: '3rdParty', init: () => {} }, useTranslation: () => ({ t: (k: string) => k }) }))
vi.mock('../../../lib/runtimeApi', async (real) => ({ ...(await real<object>()), runtimeResearchList: async () => [] }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
afterEach(() => {
  act(() => root?.unmount())
  root = null
  document.body.innerHTML = ''
})

const att = { busy: false, ids: [], chips: [], addFiles: vi.fn() } as unknown as AttachmentsApi

function Harness({ api = att }: { api?: AttachmentsApi }) {
  const [armed, setArmed] = useState(false)
  const research: ResearchUi = { armed, setArmed, activeKey: null, searchChoice: 'existing', setSearchChoice: () => undefined, searchStatus: null }
  return (
    <ResearchProvider value={research}>
      <AttachmentsProvider value={api}>
        <ChatComposer value="" onChange={() => undefined} onSubmit={() => undefined} disabled={false} />
      </AttachmentsProvider>
    </ResearchProvider>
  )
}

function draw(api?: AttachmentsApi) {
  const host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(<Harness api={api} />))
  return host
}

const key = (k: string) =>
  act(() => { document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true })) })
const plus = () => document.querySelector<HTMLButtonElement>('[aria-label="input.tools"]')!
const focused = () => (document.activeElement as HTMLElement).dataset.action
const chip = () => [...document.querySelectorAll('button[aria-pressed=true]')].find((b) => b.textContent === 'research.mode') as HTMLButtonElement | undefined

describe('the + menu of the chat composer', () => {
  it('holds the tools at the left; the controls row has only + and send', () => {
    const host = draw()
    const buttons = [...host.querySelectorAll('.sai-composer__controls button')].map((b) => b.getAttribute('aria-label'))
    expect(buttons).toEqual(['input.tools', 'input.send'])
    act(() => plus().click())
    expect([...document.querySelectorAll('[role=menu] button')].map((b) => b.textContent)).toEqual(['attachments.add attachments.scope', 'research.mode', 'research.history'])
  })

  it('works with the keyboard alone: open, move, pick research mode, and Escape gives the focus back to +', () => {
    draw()
    act(() => plus().focus())
    key('ArrowDown')
    expect(focused()).toBe('file')
    key('ArrowDown')
    expect(focused()).toBe('research')
    expect(document.activeElement!.getAttribute('aria-checked')).toBe('false')
    // Enter on a native button is a click.
    act(() => (document.activeElement as HTMLElement).click())
    expect(document.querySelector('[role=menu]')).toBeNull()
    expect(document.activeElement).toBe(plus())
    expect(chip()).toBeTruthy()

    key('ArrowDown')
    key('ArrowDown')
    expect(document.activeElement!.getAttribute('aria-checked')).toBe('true')
    key('Escape')
    expect(document.querySelector('[role=menu]')).toBeNull()
    expect(document.activeElement).toBe(plus())
  })

  it('shows the research mark while on; pressing the mark turns research off', () => {
    draw()
    expect(chip()).toBeUndefined()
    act(() => plus().click())
    act(() => document.querySelector<HTMLElement>('[data-action=research]')!.click())
    act(() => chip()!.click())
    expect(chip()).toBeUndefined()
    expect(document.activeElement?.tagName).toBe('TEXTAREA')
  })

  it('新增檔案或相片 opens the file picker; 研究紀錄 opens the history panel', () => {
    const host = draw()
    const pick = vi.spyOn(host.querySelector<HTMLInputElement>('input[type=file]')!, 'click').mockImplementation(() => undefined)
    act(() => plus().click())
    act(() => document.querySelector<HTMLElement>('[data-action=file]')!.click())
    expect(pick).toHaveBeenCalledTimes(1)
    act(() => plus().click())
    act(() => document.querySelector<HTMLElement>('[data-action=history]')!.click())
    expect(document.querySelector('[role=dialog][aria-label="research.history"]')).toBeTruthy()
  })

  it('the mark says that pressing it turns research off', () => {
    draw()
    act(() => plus().click())
    act(() => document.querySelector<HTMLElement>('[data-action=research]')!.click())
    expect(chip()!.getAttribute('aria-label')).toBe('research.markLabel')
  })
})

it('an attached file says that it stays in this chat; without one the line is not there', () => {
  expect(draw().querySelector('.sai-att__scope')).toBeNull()
  act(() => root?.unmount())
  const chip = { key: 'k', name: 'a.txt', size: 3, family: 'text', status: 'uploaded' }
  const api = { ...att, chips: [chip], previews: {}, routes: [], approved: [] } as unknown as AttachmentsApi
  expect(draw(api).querySelector('.sai-att__scope')?.textContent).toBe('attachments.scope')
})

describe('研究紀錄 from the + menu', () => {
  const panel = () => document.querySelector<HTMLElement>('[role=dialog][aria-label="research.history"]')
  const pickHistory = () => {
    act(() => plus().click())
    act(() => document.querySelector<HTMLElement>('[data-action=history]')!.click())
  }

  it('is announced as a dialog with its name, and the focus moves into it', () => {
    draw()
    pickHistory()
    expect(panel()).toBeTruthy()
    expect(panel()!.contains(document.activeElement)).toBe(true)
    expect(document.activeElement!.getAttribute('aria-label')).toBe('research.close')
  })

  it('Escape closes it and gives the focus back to +', () => {
    draw()
    pickHistory()
    key('Escape')
    expect(panel()).toBeNull()
    expect(document.activeElement).toBe(plus())
  })

  it('its close button also gives the focus back to +', () => {
    draw()
    pickHistory()
    act(() => (document.activeElement as HTMLElement).click())
    expect(panel()).toBeNull()
    expect(document.activeElement).toBe(plus())
  })

  it('shows stop in place of send while a reply is streaming', () => {
    const host = document.createElement('div')
    document.body.append(host)
    root = createRoot(host)
    const research: ResearchUi = { armed: false, setArmed: () => undefined, activeKey: null, searchChoice: 'existing', setSearchChoice: () => undefined, searchStatus: null }
    act(() => root!.render(
      <ResearchProvider value={research}>
        <AttachmentsProvider value={att}>
          <ChatComposer value="問" onChange={() => undefined} onSubmit={() => undefined} disabled streaming onStop={() => undefined} />
        </AttachmentsProvider>
      </ResearchProvider>,
    ))
    const buttons = [...host.querySelectorAll('.sai-composer__controls button')].map((b) => b.getAttribute('aria-label'))
    expect(buttons).toEqual(['input.tools', 'input.stop'])
  })

  it('picking 研究紀錄 again while it is open closes it', () => {
    draw()
    pickHistory()
    pickHistory()
    expect(panel()).toBeNull()
    expect(document.activeElement).toBe(plus())
  })
})
