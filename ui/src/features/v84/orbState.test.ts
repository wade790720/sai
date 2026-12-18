/** @vitest-environment happy-dom */
import { describe, expect, it } from 'vitest'
import type { DailyLetter } from '../../lib/runtimeApi'
import type { JobEnded } from '../../lib/runtimeApi'
import { canOpen, markSeen, onJobScreen, orbGo, orbLine, orbState, readSeen, unseenOf, writeSeen, type Seen } from './orbState'

const none = { letter: false, pending: 0, jobs: [] }
const letter = (status: DailyLetter['status'], date = '2026-11-16') => ({ status, date }) as DailyLetter
const fresh: Seen = { v: 1, letter: '', pending: [], jobs: [] }

describe('orb state from real events', () => {
  it('is idle when nothing happens', () => {
    expect(orbState({ revealing: false, reasoning: false, phase: -1 }, none)).toBe('idle')
  })

  it('thinks from the send until the runtime reports the answer', () => {
    for (const phase of [-1, 0, 1, 2, 3]) expect(orbState({ revealing: false, reasoning: true, phase }, none)).toBe('think')
  })

  it('answers while the runtime is writing the answer', () => {
    expect(orbState({ revealing: false, reasoning: true, phase: 4 }, none)).toBe('answer')
  })

  it('answers while the chat reveals the answer, over something new, until the reveal ends', () => {
    expect(orbState({ revealing: true, reasoning: false, phase: -1 }, { letter: true, pending: 2, jobs: [] })).toBe('answer')
    expect(orbState({ revealing: false, reasoning: false, phase: -1 }, { letter: true, pending: 0, jobs: [] })).toBe('new')
  })

  it('goes back to idle when the turn ends or fails', () => {
    expect(orbState({ revealing: false, reasoning: true, phase: -2 }, none)).toBe('idle')
    expect(orbState({ revealing: false, reasoning: false, phase: 4 }, none)).toBe('idle')
  })

  it('a running turn wins over something new', () => {
    expect(orbState({ revealing: false, reasoning: true, phase: 0 }, { letter: true, pending: 2, jobs: [] })).toBe('think')
  })

  it('shows new for an unread written letter, not for a failed or empty one', () => {
    expect(unseenOf(letter('written'), null, fresh).letter).toBe(true)
    expect(unseenOf(letter('failed'), null, fresh).letter).toBe(false)
    expect(unseenOf(letter('empty'), null, fresh).letter).toBe(false)
    expect(unseenOf('loading', null, fresh).letter).toBe(false)
    expect(orbState({ revealing: false, reasoning: false, phase: -1 }, unseenOf(letter('written'), null, fresh))).toBe('new')
  })

  it('counts pending knowledge the person has not seen listed', () => {
    expect(unseenOf('error', [{ id: 'a' }, { id: 'b' }], { v: 1, letter: '', pending: ['a'], jobs: [] }).pending).toBe(1)
    expect(unseenOf('error', null, fresh).pending).toBe(0)
    expect(orbState({ revealing: false, reasoning: false, phase: -1 }, { letter: false, pending: 1, jobs: [] })).toBe('new')
  })

  it('goes back to idle once seen', () => {
    const pending = [{ id: 'a' }]
    const seen = markSeen(fresh, { letter: letter('written'), pending })
    expect(orbState({ revealing: false, reasoning: false, phase: -1 }, unseenOf(letter('written'), pending, seen))).toBe('idle')
    expect(unseenOf(letter('written', '2026-11-17'), pending, seen).letter).toBe(true)
  })

  it('the review panel sees pending knowledge but not the letter', () => {
    const seen = markSeen(fresh, { pending: [{ id: 'a' }] })
    expect(unseenOf(letter('written'), [{ id: 'a' }], seen)).toEqual({ letter: true, pending: 0, jobs: [] })
  })

  it('names what is new in the sidebar line', () => {
    expect(orbLine('new', { letter: true, pending: 3, jobs: [] })).toEqual(['newLetter'])
    expect(orbLine('new', { letter: false, pending: 3, jobs: [] })).toEqual(['newPending', { count: 3 }])
    expect(orbLine('think', none)).toEqual(['think'])
  })

  it('stores what was seen with a version and ignores what it cannot read', () => {
    localStorage.setItem('sai-orb-seen', 'not json')
    expect(readSeen()).toEqual(fresh)
    writeSeen({ letter: letter('written'), pending: [{ id: 'a' }], jobs: [{ id: 'e1' } as JobEnded] })
    expect(readSeen()).toEqual({ v: 1, letter: '2026-11-16', pending: ['a'], jobs: ['e1'] })
    localStorage.setItem('sai-orb-seen', JSON.stringify({ v: 1, letter: 'x', pending: [] }))
    expect(readSeen()).toEqual({ v: 1, letter: 'x', pending: [], jobs: [] })
    localStorage.removeItem('sai-orb-seen')
  })

  it('a job that ended shows new and names itself until its screen is seen', () => {
    const refine: JobEnded = { id: 'e1', job: 'refine', result: 'done', open: { view: 'src', id: 's1' }, at: '2026-12-09T00:00:00+00:00' }
    const failed: JobEnded = { id: 'e2', job: 'reorganise', result: 'failed', open: { view: 'reorg' }, at: '2026-12-09T00:00:00+00:00' }
    const idle = { revealing: false, reasoning: false, phase: -1 }
    const unseen = unseenOf('error', null, fresh, [refine, failed])
    expect(orbState(idle, unseen)).toBe('new')
    expect(orbLine('new', unseen)).toEqual(['job.reorganise.failed'])
    const seen = markSeen(fresh, { jobs: [failed] })
    expect(orbLine('new', unseenOf('error', null, seen, [refine, failed]))).toEqual(['job.refine.done'])
    const both = markSeen(markSeen(seen, { jobs: [refine] }), { jobs: [refine] })
    expect(both.jobs).toEqual(['e2', 'e1'])
    expect(orbState(idle, unseenOf('error', null, both, [refine, failed]))).toBe('idle')
  })

  it('one tab writing what it saw keeps what another tab saw', () => {
    localStorage.removeItem('sai-orb-seen')
    const tabA = writeSeen({ jobs: [{ id: 'e1' } as JobEnded] })
    const tabB = writeSeen({ jobs: [{ id: 'e2' } as JobEnded] })
    expect(tabA.jobs).toEqual(['e1'])
    expect(tabB.jobs).toEqual(['e1', 'e2'])
    expect(readSeen().jobs).toEqual(['e1', 'e2'])
    writeSeen({ letter: letter('written', '2026-11-01') })
    writeSeen({ letter: letter('written', '2026-10-01') })
    expect(readSeen().letter).toBe('2026-11-01')
    localStorage.removeItem('sai-orb-seen')
  })

  it('a stale tab marking a job ending keeps the pending ids another tab saw (R2-B1)', () => {
    localStorage.removeItem('sai-orb-seen')
    writeSeen({ pending: [{ id: 'p1' }, { id: 'p2' }] })
    writeSeen({ jobs: [{ id: 'e1', job: 'refine', result: 'done', open: { view: 'src', id: 's' }, at: '2026-12-09T00:00:00+00:00' }] })
    expect(unseenOf('error', [{ id: 'p1' }, { id: 'p2' }], readSeen()).pending).toBe(0)
    localStorage.removeItem('sai-orb-seen')
  })

  it('a stale tab on Today keeps the pending ids another tab saw (R3-B1)', () => {
    localStorage.removeItem('sai-orb-seen')
    writeSeen({ pending: [{ id: 'p1' }, { id: 'p2' }, { id: 'p3' }] })
    writeSeen({ pending: [{ id: 'p1' }, { id: 'p2' }] })
    expect(unseenOf('error', [{ id: 'p1' }, { id: 'p2' }, { id: 'p3' }], readSeen()).pending).toBe(0)
    localStorage.removeItem('sai-orb-seen')
  })

  it('two visible tabs on Today with different pending lists stop writing within 2 writes (R3-B1)', () => {
    localStorage.removeItem('sai-orb-seen')
    type Tab = { seen: Seen; pending: { id: string }[] }
    const a: Tab = { seen: readSeen(), pending: [{ id: 'p1' }, { id: 'p2' }, { id: 'p3' }] }
    const b: Tab = { seen: readSeen(), pending: [{ id: 'p1' }, { id: 'p2' }] }
    let writes = 0
    const step = (me: Tab, other: Tab) => {
      if (JSON.stringify(markSeen(me.seen, { pending: me.pending })) === JSON.stringify(me.seen)) return
      me.seen = writeSeen({ pending: me.pending }); writes++
      other.seen = readSeen()
    }
    for (let i = 0; i < 10; i++) { step(a, b); step(b, a) }
    expect(writes).toBeLessThanOrEqual(2)
    localStorage.removeItem('sai-orb-seen')
  })

  it('pending ids keep their stored order, and the 500 cap drops only ids no longer listed', () => {
    const seen = markSeen({ ...fresh, pending: ['p2', 'p1'] }, { pending: [{ id: 'p1' }, { id: 'p3' }, { id: 'p2' }] })
    expect(seen.pending).toEqual(['p2', 'p1', 'p3'])
    const stored = Array.from({ length: 500 }, (_, i) => `p${i}`)
    const many = markSeen({ ...fresh, pending: stored }, { pending: [{ id: 'p0' }, { id: 'p1' }, { id: 'q0' }, { id: 'q1' }] })
    expect(many.pending.length).toBe(500)
    expect(many.pending.slice(0, 2)).toEqual(['p0', 'p1'])
    expect(many.pending).not.toContain('p2')
    expect(many.pending.slice(-2)).toEqual(['q0', 'q1'])
  })

  it('an old pending id that is still listed survives 500 later ids', () => {
    localStorage.removeItem('sai-orb-seen')
    writeSeen({ pending: [{ id: 'old' }] })
    for (let i = 0; i < 500; i++) writeSeen({ pending: [{ id: 'old' }, { id: `n${i}` }] })
    expect(unseenOf(letter('empty'), [{ id: 'old' }], readSeen()).pending).toBe(0)
    localStorage.removeItem('sai-orb-seen')
  })

  it('an ending whose source is gone does not count, once the Library has loaded', () => {
    expect(canOpen({ view: 'src', id: 's1' }, null)).toBe(true)
    expect(canOpen({ view: 'src', id: 's1' }, [{ id: 's1' }])).toBe(true)
    expect(canOpen({ view: 'src', id: 's1' }, [{ id: 's2' }])).toBe(false)
    expect(canOpen({ view: 'reorg' }, [])).toBe(true)
  })

  it('an ending whose conversation is gone does not count, once the conversations have loaded', () => {
    expect(canOpen({ view: 'chats', id: 't1' }, [], null)).toBe(true)
    expect(canOpen({ view: 'chats', id: 't1' }, [], [{ id: 't1' }])).toBe(true)
    expect(canOpen({ view: 'chats', id: 't1' }, [], [{ id: 't2' }])).toBe(false)
    expect(canOpen({ view: 'chats' }, [], [])).toBe(true)
  })

  it('a finished organise run counts only while it left proposals to decide', () => {
    expect(canOpen({ view: 'reorg' }, [], null, null)).toBe(true)
    expect(canOpen({ view: 'reorg' }, [], null, [{ id: 'p1' }])).toBe(true)
    expect(canOpen({ view: 'reorg' }, [], null, [])).toBe(false)
  })

  it('the orb line links to the screen of the latest ending, and is plain text otherwise', () => {
    const ended = (open: JobEnded['open']): JobEnded => ({ id: 'e', job: 'reorganise', result: 'done', open, at: '2026-12-09T00:00:00+00:00' })
    const unseenWith = (open: JobEnded['open']) => ({ letter: false, pending: 0, jobs: [ended(open)] })
    expect(orbGo('new', unseenWith({ view: 'reorg' }))).toBe('doc:reorg')
    expect(orbGo('new', unseenWith({ view: 'lib' }))).toBe('doc:lib')
    expect(orbGo('new', unseenWith({ view: 'src', id: 'a b' }))).toBe('src:a%20b')
    expect(orbGo('new', unseenWith({ view: 'chats', id: 't1' }))).toBe('chat:t1')
    expect(orbGo('new', unseenWith({ view: 'chats' }))).toBe('doc:chats')
    expect(orbGo('new', unseenWith({ view: 'city' }))).toBeNull()
    expect(orbGo('think', unseenWith({ view: 'reorg' }))).toBeNull()
    expect(orbGo('new', { letter: true, pending: 0, jobs: [] })).toBeNull()
  })

  it('knows when the screen that shows a job is the one on screen', () => {
    const at = { page: 'src', source: 's1', thread: null }
    expect(onJobScreen({ view: 'src', id: 's1' }, at)).toBe(true)
    expect(onJobScreen({ view: 'src', id: 's2' }, at)).toBe(false)
    expect(onJobScreen({ view: 'reorg' }, at)).toBe(false)
    expect(onJobScreen({ view: 'reorg' }, { ...at, page: 'reorg' })).toBe(true)
    expect(onJobScreen({ view: 'chats', id: 't1' }, { page: 'chats', source: null, thread: 't1' })).toBe(true)
    expect(onJobScreen({ view: 'chats', id: 't1' }, { page: 'chats', source: null, thread: 't2' })).toBe(false)
  })
})
