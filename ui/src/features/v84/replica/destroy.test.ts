/** @vitest-environment happy-dom */
import { zhText } from './zhText.testing'
import { afterEach, expect, it, vi } from 'vitest'
import type { ReplicaAdapter } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'

const domains = [{ id: 'a', label: 'A', count: 9, concepts: [{ id: 'ca', label: 'a', n: 1 }, { id: 'cb', label: 'b', n: 1 }] }]

const adapter = (over: Partial<ReplicaAdapter>): ReplicaAdapter => ({
  dev: true, text: zhText, dateline: '', greeting: '', todayHTML: '', letter: () => ({ props: '', html: '' }),
  domains, links: [], unknowns: [], districts: null, setAutomation: async () => undefined, history: [],
  concept: () => undefined, openChat: () => undefined, newChat: () => undefined, send: () => undefined, search: () => undefined,
  openPanel: () => undefined, startTour: () => undefined, onView: () => undefined, onTheme: () => undefined,
  weekly: { load: () => Promise.reject(new Error('not used')), write: () => Promise.reject(new Error('not used')) },
  library: { mount: () => undefined, crumbs: () => [], palette: () => [], staged: () => 0, proposals: () => 0, reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null, ready: true }) },
  self: { mount: () => undefined },
  you: [],
  together: null,
  timeline: { load: () => Promise.resolve([]), resolve: () => [], text: (key) => key, lang: () => 'zh-TW' },
  ...over,
})

let root: HTMLElement
afterEach(() => root?.remove())

it('calls no adapter callback once destroyed, even with a transition in flight', async () => {
  const mountConcept = vi.fn()
  const onView = vi.fn()
  root = document.createElement('div')
  root.innerHTML = MARKUP
  document.body.append(root)
  const handle = startReplica(root, adapter({ mountConcept, onView }))
  await handle.go('topic:rc_ca')
  await handle.idle()
  void handle.go('topic:rc_cb')
  await new Promise((r) => setTimeout(r, 50))
  handle.destroy()
  const before = { mountConcept: mountConcept.mock.calls.length, onView: onView.mock.calls.length }
  await new Promise((r) => setTimeout(r, 1000))
  expect({ mountConcept: mountConcept.mock.calls.length, onView: onView.mock.calls.length }).toEqual(before)
}, 10_000)

it('drops a go() that waits on a transition when destroy() comes first', async () => {
  const openPanel = vi.fn()
  const startTour = vi.fn()
  const openChat = vi.fn()
  root = document.createElement('div')
  root.innerHTML = MARKUP
  document.body.append(root)
  const handle = startReplica(root, adapter({ openPanel, startTour, openChat }))
  await handle.go('topic:rc_ca')
  await handle.idle()
  void handle.go('city')
  await new Promise((r) => setTimeout(r, 20))
  void handle.go('panel:review')
  void handle.go('tour')
  void handle.go('chat:t1')
  await new Promise((r) => setTimeout(r, 20))
  handle.destroy()
  await new Promise((r) => setTimeout(r, 1500))
  expect({ openPanel: openPanel.mock.calls.length, startTour: startTour.mock.calls.length, openChat: openChat.mock.calls.length }).toEqual({ openPanel: 0, startTour: 0, openChat: 0 })
}, 10_000)
