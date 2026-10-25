import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { buildRoadmapMap, type RoadmapFilter, type RoadmapV2 } from './roadmapMap'
import { RoadmapMap } from './RoadmapMapView'

/** §4 test 6 fixture: the seven layers, each of the four statuses, a pending and a prototype node. */
const FIXTURE: RoadmapV2 = {
  layers: [
    { id: 'intake', title: '入口與感知' },
    { id: 'reasoning', title: '對話與推理' },
    { id: 'knowledge', title: '知識與治理' },
    { id: 'self', title: '自我與記憶' },
    { id: 'growth', title: '成長與行動' },
    { id: 'platform', title: '平台與 SaaS' },
    { id: 'surface', title: '介面與體驗' },
  ],
  nodes: [
    { id: 'read-now', title: 'Read-Now', layer: 'intake', status: 'shipped' },
    { id: 'companion', title: 'Companion', layer: 'intake', status: 'future' },
    { id: 'model-router', title: '模型路由', layer: 'reasoning', status: 'shipped' },
    { id: 'providers', title: '模型供應商', layer: 'reasoning', status: 'in_progress', maturity: 'prototype', depends_on: ['model-router'] },
    { id: 'model-chain', title: '模型鏈', layer: 'reasoning', status: 'in_progress', acceptance: 'owner_pending', depends_on: ['model-router'], tickets: ['MODEL-CHAIN-001'] },
    { id: 'answer-then-relate', title: '先答本質、再說關聯', layer: 'reasoning', status: 'in_progress', acceptance: 'owner_pending', depends_on: ['model-router', 'knowledge-retrieval'], decisions: ['ADR-076'], since: '2026-10-25' },
    { id: 'knowledge-retrieval', title: '知識檢索', layer: 'knowledge', status: 'shipped' },
    { id: 'semantic-extraction', title: '語意抽取', layer: 'knowledge', status: 'planned', depends_on: ['knowledge-retrieval'] },
    { id: 'self-document', title: '自我文件', layer: 'self', status: 'shipped' },
    { id: 'weekly-review', title: '每週回顧', layer: 'self', status: 'future', depends_on: ['self-document'] },
    { id: 'skills', title: '技能', layer: 'growth', status: 'in_progress' },
    { id: 'saas-alpha', title: 'SaaS alpha', layer: 'platform', status: 'future' },
    { id: 'dev-docs-portal', title: '開發用文件入口', layer: 'surface', status: 'in_progress', acceptance: 'owner_pending', tickets: [{ id: 'DEV-DOCS-PORTAL-001', url: 'https://app.notion.com/p/example' }] },
  ],
}

/** One line per node: what the snapshot pins (layer band, id, class, position). */
const summary = (filter: RoadmapFilter, direction: 'down' | 'right') => {
  const { nodes, edges } = buildRoadmapMap(FIXTURE, filter, direction)
  return [
    ...nodes.map((n) => `${n.type === 'layer' ? 'LAYER' : 'node '} ${n.id.padEnd(22)} ${String(n.className).padEnd(30)} ${n.position.x},${n.position.y}`),
    ...edges.map((e) => `edge  ${e.id}`),
  ]
}
const render = () => renderToStaticMarkup(<RoadmapMap roadmap={FIXTURE} lines={[]} direction="down" size={{ width: 1800, height: 900 }} />)

describe('roadmap map (DEV-DOCS-PORTAL-001 §4 test 6)', () => {
  it('lays seven layers top to bottom with every status coloured', () => {
    expect(summary('all', 'down')).toMatchSnapshot()
  })

  it('lays the layers left to right on a wide window', () => {
    expect(summary('all', 'right')).toMatchSnapshot()
  })

  it('only shipped shows how Sai works today; only future shows what has no ticket yet', () => {
    expect(summary('shipped', 'down')).toMatchSnapshot()
    const future = buildRoadmapMap(FIXTURE, 'future', 'down')
    expect(future.nodes.filter((n) => n.type !== 'layer').map((n) => n.id)).toEqual(['companion', 'weekly-review', 'saas-alpha'])
    // An edge needs both ends on the map: self-document is not future, so weekly-review has none.
    expect(future.edges).toEqual([])
    expect(future.nodes.filter((n) => n.type === 'layer')).toHaveLength(7)
  })

  it('is read-only: no node can be dragged or connected', () => {
    for (const n of buildRoadmapMap(FIXTURE, 'all', 'down').nodes) expect(n.draggable).toBe(false)
    expect(buildRoadmapMap(FIXTURE, 'all', 'down').nodes.filter((n) => n.type !== 'layer').every((n) => n.connectable === false)).toBe(true)
  })

  it('renders the toolbar, legend and every node with its status class', () => {
    const html = render()
    expect(html).toContain('data-testid="roadmap-map"')
    for (const label of ['只看已完善', '全部', '只看未來']) expect(html).toContain(label)
    for (const n of FIXTURE.nodes) expect(html).toContain(`data-id="${n.id}"`)
    for (const s of ['shipped', 'in_progress', 'planned', 'future']) expect(html).toMatch(new RegExp(`rm-node is-${s}`))
    expect(html.match(/rm-layer__label/g)).toHaveLength(7)
  })

  it('draws built-but-not-accepted nodes blue with an outline and 「待驗收」, prototypes with 「原型」', () => {
    const html = render()
    expect(html.match(/rm-node is-in_progress is-pending/g)).toHaveLength(3)
    expect(html).toMatch(/data-id="model-chain"[^>]*>.*?待驗收/)
    expect(html).toMatch(/rm-node is-in_progress is-prototype[^>]*data-id="providers"|data-id="providers"[^>]*rm-node is-in_progress is-prototype/)
    expect(html).toMatch(/data-id="providers"[^>]*>.*?原型/)
  })

  it('lists the in-progress nodes with their tickets under the map, linking a ticket that has a url', () => {
    const table = render().slice(render().indexOf('class="rm-dev"'))
    expect(table).toContain('模型鏈')
    expect(table).toContain('MODEL-CHAIN-001')
    expect(table).toContain('<a class="rm-ticket" href="https://app.notion.com/p/example" target="_blank" rel="noreferrer">DEV-DOCS-PORTAL-001</a>')
    expect(table).not.toContain('Read-Now')
    expect(table).not.toContain('分支')
  })
})
