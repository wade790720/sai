/** @vitest-environment happy-dom */
import { zhText } from './zhText.testing'
import { afterEach, describe, expect, it } from 'vitest'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'
import type { OrbState } from '../orbState'

const adapter: ReplicaAdapter = {
  dev: true, text: zhText, dateline: '', greeting: '', todayHTML: '', letter: () => ({ props: '', html: '' }),
  domains: [{ id: 'a', label: 'A', count: 1, concepts: [{ id: 'ca', label: 'a', n: 1 }] }], links: [], unknowns: [], districts: null,
  concept: () => undefined, openChat: () => undefined, newChat: () => undefined, send: () => undefined, search: () => undefined,
  startTour: () => undefined, onView: () => undefined, onTheme: () => undefined,
  weekly: { load: () => Promise.reject(new Error('not used')), write: () => Promise.reject(new Error('not used')) },
  library: { mount: () => undefined, crumbs: () => [], palette: () => [], staged: () => 0, proposals: () => 0, reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null, ready: true }) },
  self: { mount: () => undefined }, you: [], timeline: { resolve: () => [] }, together: null,
}

let root: HTMLElement
let handle: ReplicaHandle | null = null
afterEach(() => { handle?.destroy(); handle = null; root?.remove() })

function start() {
  root = document.createElement('div')
  root.innerHTML = MARKUP
  document.body.append(root)
  handle = startReplica(root, adapter)
}

function orbs() {
  const map = root.querySelector('#map .orb')!
  return {
    side: root.dataset.orb,
    today: root.querySelector<HTMLElement>('#hstat')?.dataset.s,
    map: (['idle', 'think', 'answer', 'new'] as const).filter((s) => map.classList.contains('st-' + s)),
  }
}

describe('one orb state', () => {
  it('starts idle on all three orbs with the quiet line', () => {
    start()
    expect(orbs()).toEqual({ side: 'idle', today: 'idle', map: ['idle'] })
    expect(root.querySelector('#pstat')?.textContent).toBe('在這裡，一切都很安靜')
    expect(root.querySelector('#pstat')?.getAttribute('role')).toBe('status')
  })

  it('draws every state on all three orbs and in both lines', () => {
    start()
    for (const s of ['think', 'answer', 'new', 'idle'] as OrbState[]) {
      handle!.setOrb(s, `line ${s}`)
      expect(orbs()).toEqual({ side: s, today: s, map: [s] })
      expect(root.querySelector('#pstat')?.textContent).toBe(`line ${s}`)
      expect(root.querySelector('#hstat')?.textContent).toBe(`line ${s}`)
    }
  })

  it('a repeat leaves the status line alone, so a screen reader hears each change once', () => {
    start()
    handle!.setOrb('answer', '正在回答…')
    const text = root.querySelector('#pstat')!.firstChild
    handle!.setOrb('answer', '正在回答…')
    expect(root.querySelector('#pstat')!.firstChild).toBe(text)
  })

  it('a language change writes the status line once: only the page sends the new text', () => {
    start()
    handle!.setOrb('think', '正在想…')
    const writes = new MutationObserver(() => undefined)
    writes.observe(root.querySelector('#pstat')!, { childList: true, characterData: true, subtree: true })
    handle!.relabel()
    expect(writes.takeRecords()).toHaveLength(0)
    handle!.setOrb('think', 'Thinking…')
    expect(writes.takeRecords().length).toBeGreaterThan(0)
    expect(root.querySelector('#pstat')?.textContent).toBe('Thinking…')
    writes.disconnect()
  })

  it('a line with a route is a link to that screen, and goes back to plain text without one', () => {
    start()
    handle!.setOrb('new', '整理提議好了', 'doc:reorg')
    const link = root.querySelector<HTMLButtonElement>('#pstat button[data-go]')
    expect(link?.dataset.go).toBe('doc:reorg')
    expect(link?.textContent).toBe('整理提議好了')
    handle!.setOrb('new', '整理提議好了', 'doc:reorg')
    expect(root.querySelector('#pstat button')).toBe(link)
    handle!.setOrb('new', '今天的信寫好了')
    expect(root.querySelector('#pstat button')).toBeNull()
    expect(root.querySelector('#pstat')?.textContent).toBe('今天的信寫好了')
  })
})
