import { expect, it } from 'vitest'
import { createRoutes, type RouteWorld, type Snapshot } from './routes'

const world: RouteWorld = {
  text: (key) => key,
  node: (id) => (id === 'r_0' ? { id: 'r_0', l: '營養', rid: 'd0', topics: [] } : id === 'r_1' ? { id: 'r_1', l: '睡眠', rid: 'a&b/50%?', topics: [] } : undefined),
  mapId: { d0: 'r_0', 'a&b/50%?': 'r_1' },
  topics: { rc_c1: { l: '蛋白質', d: 'r_0', rf: '' } },
  library: { mount: () => undefined, crumbs: () => [], proposals: () => 0, reorgLabel: () => '', around: () => ({ shelf: null, first: null, refined: null, ready: true }) },
  focus: () => ({ d: 'r_0', t: null, selected: null }),
}
const routes = createRoutes(world)
const STAR = { kind: 'city', d: 'r_0', selected: null, mode: 'star' }

it('reads every address it writes back to the same page', () => {
  const pages: Snapshot[] = [
    ...['letter', 'chats', 'review', 'lib', 'reorg', 'self', 'settings'].map((doc): Snapshot => ({ kind: 'doc', doc })),
    { kind: 'district', d: 'r_0' },
    { kind: 'district', d: 'r_1' },
    { kind: 'topic', t: 'rc_c1' },
    { kind: 'city', d: 'r_0', selected: 'r_1', mode: 'star' },
  ]
  for (const page of pages) expect(routes.fromUrl(routes.url(page)), routes.url(page)).toEqual(page)
})

it.each(['a/b', '50%', 'what?', 'x&y=z', '研究 筆記'])('keeps the id %s whole in a Library address', (id) => {
  expect(routes.fromUrl(routes.url({ kind: 'doc', doc: 'shelf', lt: id }))).toEqual({ kind: 'doc', doc: 'shelf', lt: id })
  expect(routes.fromUrl(routes.url({ kind: 'doc', doc: 'src', ls: id }))).toEqual({ kind: 'doc', doc: 'src', ls: id })
  expect(routes.fromUrl(routes.url({ kind: 'doc', doc: 'refined', lr: id }))).toEqual({ kind: 'doc', doc: 'refined', lr: id })
})

it.each(['#/library/source/50%', '#/atlas/%E0%A4%A', '#/library/shelf/%'])('reads no page from %s, which does not decode', (address) => {
  expect(routes.fromUrl(address)).toBeNull()
})

it.each(['#/atlas/nowhere', '#/atlas/d0/constructor', '#/atlas/constructor', '#/atlas?selected=constructor'])('opens the star map for %s, which names nothing on the map', (address) => {
  expect(routes.fromUrl(address)).toEqual(address.includes('selected') ? { ...STAR, selected: 'constructor' } : STAR)
})

it('reads no page from an address outside the app', () => {
  expect(routes.fromUrl('')).toBeNull()
  expect(routes.fromUrl('#section')).toBeNull()
  expect(routes.fromUrl('#/nowhere')).toBeNull()
  expect(routes.fromUrl('#/library/shelf/')).toBeNull()
})

it('drops a page that is gone from a trail the tab kept', () => {
  expect(routes.known({ kind: 'doc', doc: 'intake' })).toBeNull()
  expect(routes.known({ kind: 'doc', doc: 'lib' })).toEqual({ kind: 'doc', doc: 'lib' })
})
