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
    runtimeChat: vi.fn(async () => ({ response: { run_id: 'unused', text: '', metadata: {} }, events: [] })),
    runtimeChatStream: vi.fn(async (_input: string, _opts: unknown, on: { chunk?: (text: string) => void; answer: (body: unknown) => void }) => {
      n += 1
      const response = { run_id: `run-${n}`, text: 'x'.repeat(120), metadata: {}, status: 'ok', ...mock.reply }
      if (response.status !== 'error' && response.text) on.chunk?.(String(response.text))
      on.answer({ response, events: [], thread: { id: 't1', title: 'MOCK' } })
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
  it('a streamed answer is on the message at once', async () => {
    const { result, unmount } = await answered()
    expect(result.current.revealing).toBe(false)
    const last = result.current.messages.at(-1)!
    expect(last.content).toBe('x'.repeat(120))
    expect(result.current.reveal.shown(last.id)).toBeNull()
    unmount()
  })

  it('a second send keeps the first answer whole', async () => {
    const { result, unmount } = await answered()
    const first = result.current.messages.at(-1)!
    await act(async () => { await result.current.submit('MOCK second') })
    expect(result.current.messages.find((m) => m.id === first.id)?.content).toBe('x'.repeat(120))
    expect(result.current.revealing).toBe(false)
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
