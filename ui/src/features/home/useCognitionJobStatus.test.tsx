/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import * as api from '../../lib/runtimeApi'
import { useCognitionJobStatus } from './useCognitionJobStatus'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root
let host: HTMLElement
function Probe({ id }: { id: string }) {
  return <p>{useCognitionJobStatus(id, 'PENDING') ?? 'none'}</p>
}
const show = (id: string) => act(async () => { root.render(<Probe id={id} />) })
const pass = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

beforeEach(() => {
  vi.useFakeTimers()
  host = document.createElement('div')
  root = createRoot(host)
})
afterEach(() => {
  act(() => root.unmount())
  vi.useRealTimers()
  vi.restoreAllMocks()
})

it('stops asking for a job the runtime no longer has, and stops saying it is pending', async () => {
  const read = vi.spyOn(api, 'runtimeCognitionJob').mockRejectedValue(new api.RuntimeHttpError(404, 'not_found'))
  await show('gone')
  await pass(600_000)
  expect(read).toHaveBeenCalledTimes(1)
  expect(host.textContent).toBe('none')
})

it('asks less and less often while reads fail, and still picks up the result', async () => {
  const read = vi.spyOn(api, 'runtimeCognitionJob').mockRejectedValue(new TypeError('Failed to fetch'))
  await show('flaky')
  await pass(600_000)
  expect(read.mock.calls.length).toBeGreaterThan(5)
  expect(read.mock.calls.length).toBeLessThan(20)
  expect(host.textContent).toBe('PENDING')
  read.mockResolvedValue({ status: 'SUCCEEDED' } as api.CognitionJobSummary)
  await pass(60_000)
  expect(host.textContent).toBe('SUCCEEDED')
  const settled = read.mock.calls.length
  await pass(600_000)
  expect(read).toHaveBeenCalledTimes(settled)
})
