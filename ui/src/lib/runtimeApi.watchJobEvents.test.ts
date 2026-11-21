/**
 * @vitest-environment happy-dom
 *
 * SAI-474: a hidden tab gives back its stream, so tabs cannot use up the browser's 6 connections to the runtime.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { watchJobEvents } from './runtimeApi'

class FakeSource {
  static CLOSED = 2
  static all: FakeSource[] = []
  closed = false
  readyState = 1
  listeners = new Map<string, (e: MessageEvent) => void>()
  constructor() { FakeSource.all.push(this) }
  addEventListener(type: string, fn: (e: MessageEvent) => void) { this.listeners.set(type, fn) }
  close() { this.closed = true }
}

const show = (state: 'visible' | 'hidden') => {
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state })
  document.dispatchEvent(new Event('visibilitychange'))
}
const open = () => FakeSource.all.filter((s) => !s.closed)

afterEach(() => {
  vi.unstubAllGlobals()
  FakeSource.all = []
  show('visible')
})

describe('watchJobEvents', () => {
  it('closes the stream while the tab is hidden and opens one again when it shows', () => {
    vi.stubGlobal('EventSource', FakeSource)
    show('visible')
    const heard: string[] = []
    const stop = watchJobEvents((job) => heard.push(job.id))
    expect(open()).toHaveLength(1)

    show('hidden')
    expect(open(), 'a hidden tab holds no connection').toHaveLength(0)
    show('hidden')
    expect(FakeSource.all).toHaveLength(1)

    show('visible')
    show('visible')
    expect(open(), 'one stream again, not two').toHaveLength(1)
    const event = { event_id: 'e1', event_type: 'job.finished', safe_metadata: { job: 'refine', result: 'done', open: { view: 'src', id: 's' } } }
    open()[0].listeners.get('job')?.({ data: JSON.stringify(event) } as MessageEvent)
    expect(heard).toEqual(['e1'])

    stop()
    expect(open()).toHaveLength(0)
    show('visible')
    expect(open(), 'stopped means stopped').toHaveLength(0)
  })

  it('opens a new stream when the browser gave up on the old one (N1)', () => {
    vi.stubGlobal('EventSource', FakeSource)
    show('visible')
    const stop = watchJobEvents(() => undefined)
    FakeSource.all[0].readyState = FakeSource.CLOSED  // an HTTP error: the browser stops retrying
    show('visible')
    expect(FakeSource.all).toHaveLength(2)
    stop()
  })
})
