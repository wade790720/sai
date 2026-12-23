/**
 * @vitest-environment happy-dom
 */
import { MotionGlobalConfig } from 'framer-motion'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import i18n from '../../../i18n'
import { ToastProvider } from '../../../components/Toast'
import { runtimeRateHint, runtimeRunHints, type Hint } from '../../../lib/runtimeApi'
import type { StreamMessage } from '../../home/types'
import { AnswerDetail } from './AnswerDetail'

// happy-dom rejects a cancelled animation as an unhandled error.
MotionGlobalConfig.skipAnimations = true
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
vi.mock('../../../lib/runtimeApi', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../lib/runtimeApi')>()),
  runtimeRunOutcome: vi.fn(async () => null),
  runtimeRunHints: vi.fn(),
  runtimeRunSummary: vi.fn(() => new Promise(() => undefined)),
  runtimeRateHint: vi.fn(async () => undefined),
}))

const hint = (over: Partial<Hint> = {}): Hint => ({
  id: 'hint_1', source_id: 'source.talk', segment_id: 'segment.0003', title: '談判筆記', heading: '被一句話擋下時',
  quote: '先問對方的標準，再把數字放到桌上。', shared: '', useful: null, ...over,
})
const related = { ran: true, none: false, related: [{ cite_id: 'S1', title: '談判筆記', source_id: 'source.talk' }, { cite_id: 'S2', title: '另一份筆記', source_id: 'source.other' }] }

let host: HTMLElement
let root: ReturnType<typeof createRoot>
const show = async (hints: Hint[], metadata: Record<string, unknown> = {}) => {
  vi.mocked(runtimeRunHints).mockResolvedValue(hints)
  const message = { id: 'm', role: 'ASSISTANT', content: 'x', run_id: 'run_1', metadata } as unknown as StreamMessage
  await act(async () => { root.render(<MemoryRouter><ToastProvider><AnswerDetail message={message} runId="run_1" /></ToastProvider></MemoryRouter>) })
}
const button = (name: string) => [...host.querySelectorAll<HTMLElement>('[data-testid="hints"] button[aria-pressed]')].find((b) => b.textContent === name)!

beforeEach(async () => {
  await i18n.changeLanguage('zh-TW')
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})
afterEach(() => { act(() => root.unmount()); host.remove(); vi.clearAllMocks() })

it('a hint shows its source as a link to the passage, one reason and the quote', async () => {
  await show([hint(), hint({ id: 'hint_2', source_id: 'source.sell', title: '銷售筆記', heading: '', shared: '我再想想' })])
  const box = host.querySelector('[data-testid="hints"]')!
  expect([...box.querySelectorAll('[data-go]')].map((l) => l.getAttribute('data-go'))).toEqual([
    'src:source.talk?segment.0003', 'src:source.sell?segment.0003',
  ])
  expect(box.textContent).toContain('「被一句話擋下時」這一節和你說的情況意思相近。')
  expect(box.textContent).toContain('你提到「我再想想」，這段話也提到。')
  expect(box.querySelector('q')!.textContent).toBe('先問對方的標準，再把數字放到桌上。')
})

it('the choice is saved, shown after a reload, and can change', async () => {
  await show([hint({ useful: false })])
  expect(button('沒用').getAttribute('aria-pressed')).toBe('true')
  vi.mocked(runtimeRunHints).mockResolvedValue([hint({ useful: true })])
  await act(async () => { button('有用').click() })
  expect(runtimeRateHint).toHaveBeenCalledWith('hint_1', true)
  expect([button('有用'), button('沒用')].map((b) => b.getAttribute('aria-pressed'))).toEqual(['true', 'false'])
})

it('with no hint there is no box, and an old message with stored discovery rows still shows', async () => {
  await show([], { discovery: [{ source_id: 'a', title: '舊的提示' }], relate: related })
  expect(host.querySelector('[data-testid="hints"]')).toBeNull()
  expect(host.textContent).not.toContain('也許有關')
  expect(host.textContent).toContain('跟你有關（2）')
})

it('a hint that arrives late takes nothing away from 跟你有關', async () => {
  await show([hint()], { relate: related })
  expect(host.textContent).toContain('跟你有關（2）')
  expect(host.querySelector('[data-testid="hints"]')).not.toBeNull()
})

it('沒用 under one answer takes the same passage away under the others', async () => {
  let rejected = false
  vi.mocked(runtimeRateHint).mockImplementation(async (_id, useful) => { rejected = !useful })
  vi.mocked(runtimeRunHints).mockImplementation(async (run) =>
    run === 'run_a' ? [hint({ id: 'a', useful: rejected ? false : null })] : rejected ? [] : [hint({ id: 'b' })])
  const line = (run: string) => <AnswerDetail runId={run} message={{ id: run, role: 'ASSISTANT', content: 'x', run_id: run, metadata: {} } as unknown as StreamMessage} />
  await act(async () => { root.render(<MemoryRouter><ToastProvider>{line('run_a')}{line('run_b')}</ToastProvider></MemoryRouter>) })
  expect(host.querySelectorAll('[data-testid="hints"]')).toHaveLength(2)
  await act(async () => { button('沒用').click() })
  expect(host.querySelectorAll('[data-testid="hints"]')).toHaveLength(1)
  expect(button('沒用').getAttribute('aria-pressed')).toBe('true')
})

it('an answer that failed asks for no hints', async () => {
  await show([], { status: 'error' })
  expect(runtimeRunHints).not.toHaveBeenCalled()
})
