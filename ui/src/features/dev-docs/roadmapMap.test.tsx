import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { buildRoadmapMap, chainOf, type RoadmapFilter, type RoadmapV2 } from './roadmapMap'
import { RoadmapMap } from './RoadmapMapView'

/** ROADMAP v3 fixture: three goals, each of the four statuses, pending, verified and prototype nodes, one chain. */
const FIXTURE: RoadmapV2 = {
  horizons: [
    { id: 'v1', title: 'v1 已出貨', proves: '迴圈是通的。' },
    { id: 'v1.5', title: 'v1.5 編者', proves: '碎片變體系。', criterion: '十題認可七題。' },
    { id: 'later', title: '擱置' },
  ],
  goals: [
    { id: 'feed', title: '丟進去就會長', question: '它會自己變成我的知識嗎？' },
    { id: 'answer', title: '問它，用我的東西答本質', question: '它的回答是真的嗎？' },
    { id: 'see', title: '一眼看見 Sai 在做什麼', question: '哪裡需要我？' },
  ],
  layers: [
    { id: 'intake', title: '入口與感知' },
    { id: 'reasoning', title: '對話與推理' },
    { id: 'knowledge', title: '知識與治理' },
    { id: 'self', title: '自我與記憶' },
    { id: 'surface', title: '介面與體驗' },
  ],
  nodes: [
    { id: 'read-now', title: 'Read-Now', layer: 'intake', status: 'shipped', horizon: 'v1', serves: ['feed'], why: '丟網址就讀。' },
    { id: 'companion', title: 'Companion', layer: 'intake', status: 'future', horizon: 'later', serves: ['see', 'feed'], why: '桌面上的球。' },
    { id: 'model-router', title: '模型路由', layer: 'reasoning', status: 'shipped', serves: ['answer'], why: 'Sai 不等於任何一家模型。' },
    { id: 'providers', title: '模型供應商', layer: 'reasoning', status: 'in_progress', maturity: 'prototype', depends_on: ['model-router'], serves: ['answer'], why: '多家供應商。', problem: '三家供應商還是原型。' },
    { id: 'model-chain', title: '模型鏈', layer: 'reasoning', status: 'in_progress', acceptance: 'owner_pending', depends_on: ['model-router'], tickets: ['MODEL-CHAIN-001'], serves: ['answer'], why: '額度用完自動換下一個模型。', problem: '免費額度用完時對話會中斷。' },
    { id: 'answer-then-relate', title: '先答本質、再說關聯', layer: 'reasoning', status: 'in_progress', acceptance: 'owner_pending', depends_on: ['model-router', 'knowledge-retrieval'], decisions: ['ADR-076'], since: '2026-10-25', serves: ['answer'], why: '回答不為了湊資料。', problem: '回答常為了引用而扭曲。' },
    { id: 'knowledge-retrieval', title: '知識檢索', layer: 'knowledge', status: 'shipped', serves: ['answer', 'feed'], why: '找到你的東西。' },
    { id: 'semantic-extraction', title: '語意抽取', layer: 'knowledge', status: 'planned', horizon: 'v1.5', depends_on: ['knowledge-retrieval'], serves: ['feed'], why: '抽出概念。', problem: '匯入的東西只是文字塊。' },
    { id: 'self-document', title: '自我文件', layer: 'self', status: 'shipped', acceptance: 'fable_verified', accepted_on: '2026-10-25', acceptance_note: '測試與沙盒通過。', serves: ['see'], why: 'Sai 說明自己。' },
    { id: 'weekly-review', title: '每週回顧', layer: 'self', status: 'future', depends_on: ['self-document'], serves: ['see'], why: '一週長了什麼。' },
    { id: 'dev-docs-portal', title: '開發用文件入口', layer: 'surface', status: 'in_progress', acceptance: 'owner_pending', tickets: [{ id: 'DEV-DOCS-PORTAL-001', url: 'https://app.notion.com/p/example' }], serves: ['see'], why: '開發時看文件。', problem: '文件散在倉庫裡。' },
  ],
}

/** One line per node: what the snapshot pins (kind, id, class, position). */
const summary = (filter: RoadmapFilter, focus: string | null = null) => {
  const { nodes, edges } = buildRoadmapMap(FIXTURE, filter, focus)
  return [
    ...nodes.map((n) => `${String(n.type).toUpperCase().padEnd(4)} ${n.id.padEnd(24)} ${String(n.className).padEnd(40)} ${n.position.x},${n.position.y}`),
    ...edges.map((e) => `edge ${e.id.padEnd(40)} ${e.className}`),
  ]
}
const caps = (filter: RoadmapFilter) => buildRoadmapMap(FIXTURE, filter).nodes.filter((n) => n.type === 'cap')
const render = () => renderToStaticMarkup(<RoadmapMap roadmap={FIXTURE} lines={[]} size={{ width: 1800, height: 900 }} />)

describe('roadmap map (ROADMAP v3: goals × progress)', () => {
  it('lays goals as columns and statuses as rows, shipped at the top and future at the bottom', () => {
    expect(summary('all')).toMatchSnapshot()
    const { nodes } = buildRoadmapMap(FIXTURE, 'all')
    const y = (id: string) => nodes.find((n) => n.id === id)!.position.y
    const x = (id: string) => nodes.find((n) => n.id === id)!.position.x
    expect(y('read-now')).toBeLessThan(y('model-chain'))
    expect(y('model-chain')).toBeLessThan(y('semantic-extraction'))
    expect(y('semantic-extraction')).toBeLessThan(y('companion'))
    // A node sits under the first goal it serves; the bands line up across columns.
    expect(x('read-now')).toBeLessThan(x('model-router'))
    expect(x('model-router')).toBeLessThan(x('self-document'))
    expect(y('read-now')).toBe(y('model-router'))
    expect(nodes.filter((n) => n.type === 'goal').map((n) => n.id)).toEqual(['goal:feed', 'goal:answer', 'goal:see'])
    expect(nodes.filter((n) => n.type === 'band').map((n) => n.id)).toEqual(['band:shipped', 'band:in_progress', 'band:planned', 'band:future'])
  })

  it('only shipped shows how Sai works today; only future shows what has no ticket yet', () => {
    expect(summary('shipped')).toMatchSnapshot()
    const future = buildRoadmapMap(FIXTURE, 'future')
    expect(future.nodes.filter((n) => n.type === 'cap').map((n) => n.id)).toEqual(['companion', 'weekly-review'])
    // An edge needs both ends on the map: self-document is not future, so weekly-review has none.
    expect(future.edges).toEqual([])
    expect(future.nodes.filter((n) => n.type === 'band').map((n) => n.id)).toEqual(['band:future'])
  })

  it('lights the chain of the selected node: what it builds on (up) and what it paves the way for (down)', () => {
    expect(chainOf(FIXTURE, 'model-router')).toEqual({ up: new Set(), down: new Set(['providers', 'model-chain', 'answer-then-relate']) })
    expect(chainOf(FIXTURE, 'answer-then-relate').up).toEqual(new Set(['model-router', 'knowledge-retrieval']))
    const { nodes, edges } = buildRoadmapMap(FIXTURE, 'all', 'answer-then-relate')
    const cls = (id: string) => String(nodes.find((n) => n.id === id)!.className)
    expect(cls('answer-then-relate')).toContain('is-focus')
    expect(cls('model-router')).toContain('is-up')
    expect(cls('knowledge-retrieval')).toContain('is-up')
    expect(cls('read-now')).toContain('is-dim')
    expect(edges.find((e) => e.id === 'model-router->answer-then-relate')!.className).toBe('rm-edge is-lit')
    expect(edges.find((e) => e.id === 'model-router->providers')!.className).toBe('rm-edge is-dim')
    const down = buildRoadmapMap(FIXTURE, 'all', 'model-router').nodes
    expect(String(down.find((n) => n.id === 'model-chain')!.className)).toContain('is-down')
    // Without a selection nothing is dimmed.
    expect(summary('all').some((l) => l.includes('is-dim'))).toBe(false)
  })

  it('a chosen version lights its nodes and dims the rest; a selected chain still wins', () => {
    const v15 = buildRoadmapMap(FIXTURE, 'all', null, 'v1.5')
    const cls = (id: string) => String(v15.nodes.find((n) => n.id === id)!.className)
    expect(cls('semantic-extraction')).not.toContain('is-dim')
    expect(cls('read-now')).toContain('is-dim')
    expect(cls('model-chain')).toContain('is-dim')
    expect(v15.edges.find((e) => e.id === 'knowledge-retrieval->semantic-extraction')!.className).toBe('rm-edge is-dim')
    const chained = buildRoadmapMap(FIXTURE, 'all', 'semantic-extraction', 'v1.5')
    expect(String(chained.nodes.find((n) => n.id === 'knowledge-retrieval')!.className)).toContain('is-up')
    const html = render()
    expect(html).toContain('全部版本')
    expect(html).toContain('v1.5 編者')
  })

  it('is read-only: no node can be dragged or connected', () => {
    for (const n of buildRoadmapMap(FIXTURE, 'all').nodes) expect(n.draggable).toBe(false)
    expect(caps('all').every((n) => n.connectable === false)).toBe(true)
  })

  it('renders the toolbar, legend, the goal questions and every node with its status class', () => {
    const html = render()
    expect(html).toContain('data-testid="roadmap-map"')
    for (const label of ['只看已完善', '全部', '只看未來']) expect(html).toContain(label)
    for (const n of FIXTURE.nodes) expect(html).toContain(`data-id="${n.id}"`)
    for (const s of ['shipped', 'in_progress', 'planned', 'future']) expect(html).toMatch(new RegExp(`rm-node is-${s}`))
    expect(html.match(/rm-goal__head/g)).toHaveLength(3)
    expect(html).toContain('它的回答是真的嗎？')
    expect(html.match(/rm-band__label/g)).toHaveLength(4)
  })

  it('badges: 「待驗收」 for built-but-not-accepted, 「代驗」 for Fable-verified, 「原型」 for prototypes', () => {
    const html = render()
    expect(html.match(/rm-node is-in_progress is-pending/g)).toHaveLength(3)
    expect(html).toMatch(/data-id="model-chain"[^>]*>.*?待驗收/)
    expect(html).toMatch(/data-id="self-document"[^>]*>.*?代驗/)
    expect(html).toMatch(/data-id="providers"[^>]*>.*?原型/)
  })

  it('says what is being solved now, under the goal it serves', () => {
    const html = render()
    const now = html.slice(html.indexOf('class="rm-now"'), html.indexOf('class="rm-body"'))
    expect(now).toContain('現在在解什麼')
    expect(now).toContain('免費額度用完時對話會中斷。')
    expect(now.indexOf('問它，用我的東西答本質')).toBeLessThan(now.indexOf('模型鏈'))
    expect(now).not.toContain('Read-Now')
  })

  it('lists the in-progress nodes with their problem and tickets under the map, linking a ticket that has a url', () => {
    const html = render()
    const table = html.slice(html.indexOf('class="rm-dev"'))
    expect(table).toContain('模型鏈')
    expect(table).toContain('MODEL-CHAIN-001')
    expect(table).toContain('三家供應商還是原型。')
    expect(table).toContain('<a class="rm-ticket" href="https://app.notion.com/p/example" target="_blank" rel="noreferrer">DEV-DOCS-PORTAL-001</a>')
    expect(table).not.toContain('Read-Now')
  })
})
