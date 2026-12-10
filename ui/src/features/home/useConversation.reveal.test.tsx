/**
 * @vitest-environment happy-dom
 */
import { act, useLayoutEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

const mock = vi.hoisted(() => ({ reply: null as null | Record<string, unknown> }))
vi.mock('../../lib/runtimeApi', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../lib/runtimeApi')>()
  let n = 0
  return {
    ...real,
    runtimeChat: vi.fn(async () => {
      n += 1
      return { response: { run_id: `run-${n}`, text: 'x'.repeat(120), metadata: {}, ...mock.reply }, events: [], thread: { id: 't1', title: 'MOCK' } }
    }),
    runtimeListThreads: vi.fn(async () => []),
    runtimeOpenThread: vi.fn(async (id: string) => ({ id, title: 'MOCK', messages: [] })),
    runtimeSearchStatus: vi.fn(async () => ({ available: false })),
    runtimeEvents: vi.fn(async () => []),
  }
})

const { useConversation } = await import('./useConversation')

afterEach(() => { localStorage.clear(); mock.reply = null })

type Conv = ReturnType<typeof useConversation>
function renderHook() {
  const result = { current: null as unknown as Conv }
  function Probe() {
    const conv = useConversation()
    useLayoutEffect(() => { result.current = conv })
    return null
  }
  const host = document.createElement('div')
  const root = createRoot(host)
  act(() => { root.render(<Probe />) })
  return { result, unmount: () => act(() => { root.unmount() }) }
}

async function answered() {
  const hook = renderHook()
  await act(async () => { await hook.result.current.submit('MOCK question') })
  return hook
}

describe('the reveal follows the conversation', () => {
  it('a new answer reveals, and only the new answer', async () => {
    const { result, unmount } = await answered()
    expect(result.current.revealing).toBe(true)
    const last = result.current.messages.at(-1)!
    expect(result.current.reveal.shown(last.id)).not.toBeNull()
    unmount()
  })

  it('sending a new message during a reveal ends it', async () => {
    const { result, unmount } = await answered()
    const first = result.current.messages.at(-1)!
    await act(async () => { await result.current.submit('MOCK second') })
    expect(result.current.reveal.shown(first.id)).toBeNull()
    expect(result.current.reveal.shown(result.current.messages.at(-1)!.id)).not.toBeNull()
    unmount()
  })

  it('switching threads or starting a new one ends it', async () => {
    const a = await answered()
    await act(async () => { await a.result.current.openThread('t2') })
    expect(a.result.current.revealing).toBe(false)
    a.unmount()

    const b = await answered()
    act(() => { b.result.current.startNewThread() })
    expect(b.result.current.revealing).toBe(false)
    b.unmount()
  })

  it('leaving the workspace during a reveal leaves no answer state behind', async () => {
    const { result, unmount } = await answered()
    const reveal = result.current.reveal
    unmount()
    expect(reveal.active()).toBe(false)
  })

  it('a failed turn is not written as a reply and never reveals', async () => {
    mock.reply = { text: '', status: 'error', errors: ['MOCK provider failed'], metadata: { error_code: 'QUOTA_EXHAUSTED' } }
    const { result, unmount } = await answered()
    expect(result.current.revealing).toBe(false)
    const last = result.current.messages.at(-1)!
    expect(last.content).toBe('')
    expect(last.metadata).toMatchObject({ status: 'error', error_code: 'QUOTA_EXHAUSTED', errors: ['MOCK provider failed'] })
    expect(result.current.reveal.shown(last.id)).toBeNull()
    unmount()
  })
})
