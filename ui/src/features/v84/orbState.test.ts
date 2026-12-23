/** @vitest-environment happy-dom */
import { describe, expect, it } from 'vitest'
import type { DailyLetter } from '../../lib/runtimeApi'
import type { JobEnded } from '../../lib/runtimeApi'
import { canOpen, markSeen, onJobScreen, orbGo, orbLine, orbState, readSeen, unseenOf, writeSeen, type Seen } from './orbState'

const none = { letter: false, jobs: [] }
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
    expect(orbState({ revealing: true, reasoning: false, phase: -1 }, { letter: true, jobs: [] })).toBe('answer')
    expect(orbState({ revealing: false, reasoning: false, phase: -1 }, { letter: true, jobs: [] })).toBe('new')
  })

  it('goes back to idle when the turn ends or fails', () => {
    expect(orbState({ revealing: false, reasoning: true, phase: -2 }, none)).toBe('idle')
    expect(orbState({ revealing: false, reasoning: false, phase: 4 }, none)).toBe('idle')
  })

  it('a running turn wins over something new', () => {
    expect(orbState({ revealing: false, reasoning: true, phase: 0 }, { letter: true, jobs: [] })).toBe('think')
  })

  it('shows new for an unread written letter, not for a failed or empty one', () => {
    expect(unseenOf(letter('written'), fresh).letter).toBe(true)
    expect(unseenOf(letter('failed'), fresh).letter).toBe(false)
    expect(unseenOf(letter('empty'), fresh).letter).toBe(false)
    expect(unseenOf('loading', fresh).letter).toBe(false)
    expect(orbState({ revealing: false, reasoning: false, phase: -1 }, unseenOf(letter('written'), fresh))).toBe('new')
  })

  it('goes back to idle once the letter is seen', () => {
    const seen = markSeen(fresh, { letter: letter('written') })
    expect(orbState({ revealing: false, reasoning: false, phase: -1 }, unseenOf(letter('written'), seen))).toBe('idle')
    expect(unseenOf(letter('written', '2026-11-17'), seen).letter).toBe(true)
  })

  it('names what is new in the sidebar line', () => {
    expect(orbLine('new', { letter: true, jobs: [] })).toEqual(['newLetter'])
    expect(orbLine('think', none)).toEqual(['think'])
  })

  it('stores what was seen with a version and ignores what it cannot read', () => {
    localStorage.setItem('sai-orb-seen', 'not json')
    expect(readSeen()).toEqual(fresh)
    writeSeen({ letter: letter('written'), jobs: [{ id: 'e1' } as JobEnded] })
    expect(readSeen()).toEqual({ v: 1, letter: '2026-11-16', pending: [], jobs: ['e1'] })
    localStorage.setItem('sai-orb-seen', JSON.stringify({ v: 1, letter: 'x', pending: [] }))
    expect(readSeen()).toEqual({ v: 1, letter: 'x', pending: [], jobs: [] })
    localStorage.removeItem('sai-orb-seen')
  })

  it('a job that ended shows new and names itself until its screen is seen', () => {
    const refine: JobEnded = { id: 'e1', job: 'refine', result: 'done', open: { view: 'src', id: 's1' }, at: '2026-12-09T00:00:00+00:00' }
    const failed: JobEnded = { id: 'e2', job: 'reorganise', result: 'failed', open: { view: 'reorg' }, at: '2026-12-09T00:00:00+00:00' }
    const idle = { revealing: false, reasoning: false, phase: -1 }
    const unseen = unseenOf('error', fresh, [refine, failed])
    expect(orbState(idle, unseen)).toBe('new')
    expect(orbLine('new', unseen)).toEqual(['job.reorganise.failed'])
    const seen = markSeen(fresh, { jobs: [failed] })
    expect(orbLine('new', unseenOf('error', seen, [refine, failed]))).toEqual(['job.refine.done'])
    const both = markSeen(markSeen(seen, { jobs: [refine] }), { jobs: [refine] })
    expect(both.jobs).toEqual(['e2', 'e1'])
    expect(orbState(idle, unseenOf('error', both, [refine, failed]))).toBe('idle')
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

  it('keeps stored pending ids when a later write does not list them', () => {
    localStorage.removeItem('sai-orb-seen')
    localStorage.setItem('sai-orb-seen', JSON.stringify({ v: 1, letter: '', pending: ['p1', 'p2'], jobs: [] }))
    writeSeen({ jobs: [{ id: 'e1', job: 'refine', result: 'done', open: { view: 'src', id: 's' }, at: '2026-12-09T00:00:00+00:00' }] })
    expect(readSeen().pending).toEqual(['p1', 'p2'])
    localStorage.removeItem('sai-orb-seen')
  })

  it('an ending whose source is gone does not count, once the Library has loaded', () => {
    expect(canOpen({ view: 'src', id: 's1' }, null)).toBe(true)
    expect(canOpen({ view: 'src', id: 's1' }, [{ id: 's1' }])).toBe(true)
    expect(canOpen({ view: 'src', id: 's1' }, [{ id: 's2' }])).toBe(false)
    expect(canOpen({ view: 'reorg' }, [])).toBe(true)
  })

  it('a handbook ending counts while its region has a source, and is seen on that region page only', () => {
    const open = { view: 'handbook', id: 'region:dom_a' }
    expect(canOpen(open, null)).toBe(true)
    expect(canOpen(open, [{ id: 's1', primary_region: { id: 'dom_a' } }])).toBe(true)
    expect(canOpen(open, [{ id: 's1', primary_region: null }])).toBe(false)
    expect(canOpen({ view: 'handbook', id: 'sources:s1,s2' }, [{ id: 's1' }])).toBe(false)
    expect(onJobScreen(open, { page: 'shelf', source: null, region: 'dom_a', thread: null })).toBe(true)
    expect(onJobScreen(open, { page: 'shelf', source: null, region: 'dom_b', thread: null })).toBe(false)
    expect(onJobScreen(open, { page: 'lib', source: null, region: null, thread: null })).toBe(false)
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
    const unseenWith = (open: JobEnded['open']) => ({ letter: false, jobs: [ended(open)] })
    expect(orbGo('new', unseenWith({ view: 'reorg' }))).toBe('doc:reorg')
    expect(orbGo('new', unseenWith({ view: 'lib' }))).toBe('doc:lib')
    expect(orbGo('new', unseenWith({ view: 'src', id: 'a b' }))).toBe('src:a%20b')
    expect(orbGo('new', unseenWith({ view: 'chats', id: 't1' }))).toBe('chat:t1')
    expect(orbGo('new', unseenWith({ view: 'chats' }))).toBe('doc:chats')
    expect(orbGo('new', unseenWith({ view: 'city' }))).toBeNull()
    expect(orbGo('new', unseenWith({ view: 'handbook', id: 'region:dom_a' }))).toBe('shelf:dom_a')
    expect(orbGo('new', unseenWith({ view: 'handbook', id: 'sources:a,b' }))).toBeNull()
    expect(orbGo('think', unseenWith({ view: 'reorg' }))).toBeNull()
    expect(orbGo('new', { letter: true, jobs: [] })).toBeNull()
  })

  it('knows when the screen that shows a job is the one on screen', () => {
    const at = { page: 'src', source: 's1', region: null, thread: null }
    expect(onJobScreen({ view: 'src', id: 's1' }, at)).toBe(true)
    expect(onJobScreen({ view: 'src', id: 's2' }, at)).toBe(false)
    expect(onJobScreen({ view: 'reorg' }, at)).toBe(false)
    expect(onJobScreen({ view: 'reorg' }, { ...at, page: 'reorg' })).toBe(true)
    expect(onJobScreen({ view: 'chats', id: 't1' }, { page: 'chats', source: null, region: null, thread: 't1' })).toBe(true)
    expect(onJobScreen({ view: 'chats', id: 't1' }, { page: 'chats', source: null, region: null, thread: 't2' })).toBe(false)
  })
})
