/** @vitest-environment happy-dom */
import { afterEach, expect, it } from 'vitest'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'
import { zhText } from './zhText.testing'

let root: HTMLElement
let handle: ReplicaHandle | null = null
afterEach(() => { handle?.destroy(); handle = null; root.remove() })

async function panel(name_from_personal: boolean) {
  const nothing = () => undefined
  const district = { sources: 0, since: '', last_seen: '', goals: [], opens: [], opens_more: 0, rejectable: false, name_from_personal }
  const adapter: ReplicaAdapter = {
    dev: false, text: zhText, dateline: '', greeting: '', todayHTML: '', letter: () => ({ props: '', html: '' }),
    domains: [{ id: 'dom_1', label: '發酵', count: 1, libraryKey: 'dom_1', concepts: [{ id: 'c1', label: '酸種', n: 1 }] }],
    links: [], unknowns: [], districts: { dom_1: district }, concept: nothing, newChat: nothing, openChat: nothing, send: nothing,
    search: nothing, startTour: nothing, onView: nothing, onTheme: nothing,
    weekly: { load: () => new Promise(() => undefined), write: () => new Promise(() => undefined) },
    library: { mount: nothing, crumbs: () => [], proposals: () => 0, reorgLabel: () => '', around: () => ({ shelf: null, first: null, refined: null, ready: true }) },
    self: { mount: nothing }, timeline: { resolve: () => [] }, together: null,
  }
  root = document.createElement('div')
  document.body.append(root)
  root.innerHTML = MARKUP
  handle = startReplica(root, adapter)
  await handle.go('district:r_0')
  await new Promise((r) => setTimeout(r, 40))
  return root.querySelector('#mapside')!
}

it('says in the region panel that the name comes from a Personal file, and leads to the page with the rename', async () => {
  const side = await panel(true)
  expect(side.textContent).toContain('這個名稱可能來自一份現在屬於個人的檔案。')
  const go = [...side.querySelectorAll('button')].find((one) => one.textContent === '去改名稱')
  expect(go?.dataset.go).toBe('shelf:dom_1')
})

it('has no such line for another region', async () => {
  expect((await panel(false)).textContent).not.toContain('個人的檔案')
})
