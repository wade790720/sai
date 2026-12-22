/**
 * @vitest-environment happy-dom
 */
import { act, useLayoutEffect } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import '../../i18n'
import type { ChatSendOpts, ConversationThreadDetail, TurnStage } from '../../lib/runtimeApi'

type StreamHandlers = { stage: (s: TurnStage, ids?: string[]) => void; chunk: (text: string) => void; answer: (body: unknown) => void }
type Deferred<T> = { promise: Promise<T>; resolve: (value: T) => void; reject: (error: unknown) => void }

const h = vi.hoisted(() => ({
  stream: vi.fn(), open: vi.fn(), get: vi.fn(), turn: vi.fn(), list: vi.fn(), rename: vi.fn(), remove: vi.fn(), chat: vi.fn(),
}))
vi.mock('../../lib/runtimeApi', async (importOriginal) => ({
  ...await importOriginal<typeof import('../../lib/runtimeApi')>(),
  runtimeChat: h.chat,
  runtimeChatStream: h.stream,
  runtimeOpenThread: h.open,
  runtimeGetThread: h.get,
  runtimeTurn: h.turn,
  runtimeStopTurn: vi.fn(async () => undefined),
  runtimeListThreads: h.list,
  runtimeRenameThread: h.rename,
  runtimeDeleteThread: h.remove,
}))

const { PHASES } = await import('./phases')
const { useConversation } = await import('./useConversation')
const { RuntimeHttpError } = await import('../../lib/runtimeApi')

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

function defer<T>(): Deferred<T> {
  let resolve!: (value: T) => void
  let reject!: (error: unknown) => void
  const promise = new Promise<T>((a, b) => { resolve = a; reject = b })
  return { promise, resolve, reject }
}

const thread = (id: string) => ({ id, title: `title ${id}`, messages: [{ id: `m-${id}`, role: 'USER', content: `text ${id}` }] }) as unknown as ConversationThreadDetail
const answer = (id: string) => ({ response: { run_id: `run-${id}`, text: `answer ${id}`, status: 'ok', metadata: {} }, thread: { id, title: `title ${id}` } })
const turnOf = (id: string, over = {}) => ({ state: 'COMPLETE', thread_id: id, assistant_message_id: 'a1', reconciliation_needed: false, ...over })

let root: Root | null = null
type Conv = ReturnType<typeof useConversation>
function mount() {
  const result = { current: null as unknown as Conv }
  function Probe() {
    const conv = useConversation()
    useLayoutEffect(() => { result.current = conv })
    return null
  }
  root = createRoot(document.createElement('div'))
  act(() => { root?.render(<Probe />) })
  return result
}

/** One send the test settles itself. */
function heldSend() {
  const held = defer<void>()
  const on = { current: null as unknown as StreamHandlers }
  h.stream.mockImplementationOnce((_text: string, opts: ChatSendOpts, handlers: StreamHandlers) => {
    on.current = handlers
    opts.signal?.addEventListener('abort', () => held.reject(new DOMException('stopped', 'AbortError')))
    return held.promise
  })
  return { ...held, on }
}

// An async function would await the held send; the array hands it over still open.
async function start(result: { current: Conv }, text: string): Promise<[Promise<boolean>]> {
  let sent!: Promise<boolean>
  await act(async () => { sent = result.current.submit(text) })
  return [sent]
}
const open = (result: { current: Conv }, id: string) => act(async () => { await result.current.openThread(id) })

beforeEach(() => {
  h.open.mockImplementation(async (id: string) => thread(id))
  h.get.mockImplementation(async (id: string) => thread(id))
  h.list.mockResolvedValue([])
  h.chat.mockResolvedValue(undefined)
  h.remove.mockResolvedValue(undefined)
})
afterEach(() => {
  act(() => root?.unmount())
  root = null
  localStorage.clear()
  vi.useRealTimers()
  Object.values(h).forEach((fn) => fn.mockReset())
})

it('the thread opened last stays on screen when an earlier one answers later', async () => {
  const a = defer<ConversationThreadDetail>()
  h.open.mockImplementation((id: string) => (id === 'A' ? a.promise : Promise.resolve(thread(id))))
  const result = mount()
  let first!: Promise<boolean>
  await act(async () => { first = result.current.openThread('A'); await result.current.openThread('B') })
  await act(async () => { a.resolve(thread('A')); await first })
  expect(result.current.threadId).toBe('B')
  expect(localStorage.getItem('sai.lastThreadId')).toBe('B')
})

it('a failed open of a thread the person already left shows no error', async () => {
  const a = defer<ConversationThreadDetail>()
  h.open.mockImplementation((id: string) => (id === 'A' ? a.promise : Promise.resolve(thread(id))))
  const result = mount()
  let first!: Promise<boolean>
  await act(async () => { first = result.current.openThread('A'); await result.current.openThread('B') })
  await act(async () => { a.reject(new RuntimeHttpError(500, null)); await first })
  expect(result.current.error).toBeNull()
})

it('a send works in the opened thread while the old answer is still pending', async () => {
  const old = heldSend()
  const result = mount()
  const [first] = await start(result, 'one')
  await open(result, 'B')
  heldSend()
  const [second] = await start(result, 'two')
  expect(h.stream).toHaveBeenCalledTimes(2)
  expect(result.current.reasoning).toBe(true)

  await act(async () => { old.on.current.chunk('late'); old.on.current.answer(answer('A')); old.resolve(); await first })
  expect(result.current.threadId).toBe('B')
  expect(result.current.messages.map((m) => m.content)).toEqual(['text B', 'two'])
  expect(result.current.reasoning).toBe(true)

  h.turn.mockResolvedValue(turnOf('B'))
  await act(async () => { result.current.stop(); await second })
  expect(result.current.reasoning).toBe(false)
})

it('leaving a conversation keeps its turn running and lists it once it is answered', async () => {
  const held = heldSend()
  const result = mount()
  const [first] = await start(result, 'one')
  const signal = (h.stream.mock.calls[0][1] as ChatSendOpts).signal
  act(() => { result.current.startNewThread() })
  expect(signal?.aborted).toBe(false)
  const before = h.list.mock.calls.length
  await act(async () => { held.on.current.answer(answer('A')); held.resolve(); await first })
  expect(result.current.threadId).toBeNull()
  expect(h.list.mock.calls.length).toBeGreaterThan(before)
})

it('a refused send does not put its text in another conversation', async () => {
  const held = heldSend()
  const result = mount()
  const [first] = await start(result, 'text of thread A')
  await open(result, 'B')
  await act(async () => { held.reject(new RuntimeHttpError(400, 'bad')); await first })
  expect(result.current.input).toBe('')
  expect(result.current.attachments.delivery).toBeNull()
})

it('checking a failed send does not bring the person back to its conversation', async () => {
  const held = heldSend()
  h.turn.mockResolvedValue(turnOf('A', { reconciliation_needed: true }))
  const result = mount()
  const [first] = await start(result, 'one')
  await open(result, 'B')
  await act(async () => { held.reject(new Error('network')); await first })
  await vi.waitFor(() => expect(h.chat).toHaveBeenCalledTimes(1))
  expect(result.current.threadId).toBe('B')
  expect(result.current.error).toBeNull()
  expect(result.current.attachments.delivery).toBeNull()
})

it('a staged context and its draft stay behind when another thread opens', async () => {
  const result = mount()
  act(() => { result.current.askAbout({ type: 'source', id: 's1', label: 'Memo' }, 'Memo') })
  expect(result.current.input).toBe('Memo')
  await open(result, 'B')
  expect(result.current.input).toBe('')
  expect(result.current.contextStaged).toBe(false)
  h.stream.mockRejectedValueOnce(new RuntimeHttpError(400, 'bad'))
  await act(async () => { await result.current.submit('unrelated') })
  expect((h.stream.mock.calls[0][1] as ChatSendOpts).selected_context).toBeUndefined()
})

it('text the person typed moves with them', async () => {
  const result = mount()
  act(() => { result.current.setInput('half a thought') })
  await open(result, 'B')
  expect(result.current.input).toBe('half a thought')
})

it('a rename or a delete that ends late leaves the opened thread alone', async () => {
  const renamed = defer<{ title: string }>()
  const removed = defer<void>()
  h.rename.mockReturnValue(renamed.promise)
  h.remove.mockReturnValue(removed.promise)
  const result = mount()
  await open(result, 'A')
  let pending!: Promise<boolean[]>
  await act(async () => { pending = Promise.all([result.current.renameThread('A', 'new A'), result.current.removeThread('A')]) })
  await open(result, 'B')
  await act(async () => { renamed.resolve({ title: 'new A' }); removed.resolve(); await pending })
  expect(result.current.threadId).toBe('B')
  expect(result.current.threadTitle).toBe('title B')
})

it('the phase says responding from the first chunk to the end of the answer', async () => {
  vi.useFakeTimers()
  const held = heldSend()
  const result = mount()
  const [sent] = await start(result, 'one')
  expect(result.current.phase).toBe(-1)
  await act(async () => { held.on.current.stage('preparing', []); held.on.current.chunk('a') })
  expect(PHASES[result.current.phase].key).toBe('responding')
  await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
  expect(PHASES[result.current.phase].key).toBe('responding')
  await act(async () => { held.on.current.answer(answer('A')); held.resolve(); await sent })
  expect(result.current.reasoning).toBe(false)
})

it('a first turn that is stopped appears in the thread list', async () => {
  heldSend()
  h.turn.mockResolvedValue(turnOf('N'))
  const result = mount()
  const [sent] = await start(result, 'one')
  const before = h.list.mock.calls.length
  await act(async () => { result.current.stop(); await sent })
  expect(result.current.threadId).toBe('N')
  expect(result.current.input).toBe('')
  expect(h.list.mock.calls.length).toBeGreaterThan(before)
})

it('a stopped turn with no saved answer offers the text again instead of staying pending', async () => {
  vi.useFakeTimers()
  heldSend()
  h.turn.mockResolvedValue(turnOf('N', { state: 'USER_PERSISTED', assistant_message_id: null }))
  const result = mount()
  const [sent] = await start(result, 'one')
  await act(async () => { result.current.stop(); await vi.advanceTimersByTimeAsync(2000); await sent })
  expect(result.current.attachments.delivery).toEqual({ kind: 'unanswered' })
  expect(result.current.input).toBe('one')
  expect(result.current.messages).toEqual([])
  expect(result.current.error).toBeNull()
  expect(result.current.reasoning).toBe(false)

  h.stream.mockResolvedValueOnce(undefined)
  await act(async () => { await result.current.submit() })
  const keys = h.stream.mock.calls.map((call) => (call[1] as ChatSendOpts).client_turn_id)
  expect(keys[1]).toBe(keys[0])
})
