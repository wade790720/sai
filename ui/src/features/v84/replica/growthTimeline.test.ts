/** @vitest-environment happy-dom */
import { zhText } from './zhText.testing'
import { afterEach, describe, expect, it } from 'vitest'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'

const adapter = (): ReplicaAdapter => ({
  dev: true, text: zhText, dateline: '', greeting: '', todayHTML: '', letter: () => ({ props: '', html: '' }),
  domains: [{ id: 'a', label: 'A', count: 9, concepts: [{ id: 'ca', label: 'a', n: 1 }] }],
  links: [], unknowns: [], districts: null, setAutomation: async () => undefined,
  concept: () => undefined, openChat: () => undefined, newChat: () => undefined, send: () => undefined, search: () => undefined,
  startTour: () => undefined, onView: () => undefined, onTheme: () => undefined,
  weekly: { load: () => Promise.reject(new Error('not used')), write: () => Promise.reject(new Error('not used')) },
  library: { mount: () => undefined, crumbs: () => [], palette: () => [], staged: () => 0, proposals: () => 0, reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null, ready: true }) },
  self: { mount: () => undefined },
  you: [],
  timeline: { resolve: () => [] },
  together: null,
})

let root: HTMLElement
let handle: ReplicaHandle | null = null
afterEach(() => { handle?.destroy(); handle = null; root?.remove() })

describe('star map play controls', () => {
  it('does not draw a play bar, range, or growth label under the map', () => {
    root = document.createElement('div')
    root.innerHTML = MARKUP
    document.body.append(root)
    handle = startReplica(root, adapter())
    expect(root.querySelector('#gtl')).toBeNull()
    expect(root.querySelector('#gtlPlay')).toBeNull()
    expect(root.querySelector('#gtlRange')).toBeNull()
    expect(root.querySelector('.v84r-tl')).toBeNull()
  })
})
