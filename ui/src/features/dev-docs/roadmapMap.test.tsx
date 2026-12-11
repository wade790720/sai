import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import i18n from '../../i18n'
import { BANDS, buildRoadmapMap, chainOf, type RoadmapFilter, type RoadmapV2 } from './roadmapMap'
import { RoadmapMap } from './RoadmapMapView'

const FIXTURE: RoadmapV2 = {
  horizons: [
    { id: 'v1', title: 'v1 已出貨', proves: '迴圈是通的。' },
    { id: 'v1.5', title: 'v1.5 編者', proves: '碎片變體系。', criterion: '十題認可七題。' },
    { id: 'later', title: '擱置' },
  ],
  scenarios: [
    { id: 'S05', title: '知識結構的生長與理解', summary: '來源進來後，知識結構逐步長出來。' },
    { id: 'S01', title: '以使用者知識為本的對話', summary: '它的回答是真的嗎？' },
    { id: 'base', title: '基礎能力', summary: '支撐所有情境。' },
  ],
  layers: [
    { id: 'intake', title: '入口與感知' },
    { id: 'reasoning', title: '對話與推理' },
    { id: 'knowledge', title: '知識與治理' },
    { id: 'self', title: '自我與記憶' },
    { id: 'surface', title: '介面與體驗' },
  ],
  nodes: [
    { id: 'read-now', title: 'Read-Now', layer: 'intake', status: 'shipped', horizon: 'v1', scenarios: ['S05'], why: '丟網址就讀。' },
    { id: 'companion', title: 'Companion', layer: 'intake', status: 'future', horizon: 'later', scenarios: ['base', 'S05'], why: '桌面上的球。' },
    { id: 'model-router', title: '模型路由', layer: 'reasoning', status: 'shipped', scenarios: ['S01'], why: 'Sai 不等於任何一家模型。' },
    { id: 'providers', title: '模型供應商', layer: 'reasoning', status: 'in_progress', maturity: 'prototype', depends_on: ['model-router'], scenarios: ['S01'], why: '多家供應商。', problem: '三家供應商還是原型。' },
    { id: 'model-chain', title: '模型鏈', layer: 'reasoning', status: 'in_progress', acceptance: 'owner_pending', depends_on: ['model-router'], tickets: ['MODEL-CHAIN-001'], scenarios: ['S01'], why: '額度用完自動換下一個模型。', problem: '免費額度用完時對話會中斷。' },
    { id: 'answer-then-relate', title: '先答本質、再說關聯', layer: 'reasoning', status: 'in_progress', acceptance: 'owner_pending', depends_on: ['model-router', 'knowledge-retrieval'], decisions: ['ADR-076'], since: '2026-10-25', scenarios: ['S01'], why: '回答不為了湊資料。', problem: '回答常為了引用而扭曲。' },
    { id: 'knowledge-retrieval', title: '知識檢索', layer: 'knowledge', status: 'shipped', scenarios: ['S01', 'S05'], why: '找到你的東西。' },
    { id: 'semantic-extraction', title: '語意抽取', layer: 'knowledge', status: 'planned', horizon: 'v1.5', depends_on: ['knowledge-retrieval'], scenarios: ['S05'], why: '抽出概念。', problem: '匯入的東西只是文字塊。' },
    { id: 'self-document', title: '自我文件', layer: 'self', status: 'shipped', acceptance: 'fable_verified', accepted_on: '2026-10-25', acceptance_note: '測試與沙盒通過。', scenarios: ['base'], why: 'Sai 說明自己。' },
    { id: 'weekly-review', title: '每週回顧', layer: 'self', status: 'future', depends_on: ['self-document'], scenarios: ['base'], why: '一週長了什麼。' },
    { id: 'dev-docs-portal', title: '開發用文件入口', layer: 'surface', status: 'in_progress', acceptance: 'owner_pending', tickets: [{ id: 'DEV-DOCS-PORTAL-001', url: 'https://app.notion.com/p/example' }], scenarios: ['base'], why: '開發時看文件。', problem: '文件散在倉庫裡。' },
  ],
}

const summary = (filter: RoadmapFilter, focus: string | null = null) => {
  const { nodes, edges } = buildRoadmapMap(FIXTURE, filter, focus)
  return [
    ...nodes.map((n) => `${String(n.type).toUpperCase().padEnd(4)} ${n.id.padEnd(24)} ${String(n.className).padEnd(40)} ${n.position.x},${n.position.y}`),
    ...edges.map((e) => `edge ${e.id.padEnd(40)} ${e.className}`),
  ]
}
const caps = (filter: RoadmapFilter) => buildRoadmapMap(FIXTURE, filter).nodes.filter((n) => n.type === 'cap')
const render = () => renderToStaticMarkup(<RoadmapMap roadmap={FIXTURE} lines={[]} size={{ width: 1800, height: 900 }} />)

describe('roadmap map (ROADMAP: scenarios × progress)', () => {
  it('lays scenarios as columns and statuses as rows, shipped at the top and future at the bottom', () => {
    expect(summary('all')).toMatchSnapshot()
    const { nodes } = buildRoadmapMap(FIXTURE, 'all')
    const y = (id: string) => nodes.find((n) => n.id === id)!.position.y
    const x = (id: string) => nodes.find((n) => n.id === id)!.position.x
    expect(y('read-now')).toBeLessThan(y('model-chain'))
    expect(y('model-chain')).toBeLessThan(y('semantic-extraction'))
    expect(y('semantic-extraction')).toBeLessThan(y('companion'))
    expect(x('read-now')).toBeLessThan(x('model-router'))
    expect(x('model-router')).toBeLessThan(x('self-document'))
    expect(y('read-now')).toBe(y('model-router'))
    expect(nodes.filter((n) => n.type === 'scenario').map((n) => n.id)).toEqual(['scenario:S05', 'scenario:S01', 'scenario:base'])
    expect(nodes.filter((n) => n.type === 'band').map((n) => n.id)).toEqual(['band:shipped', 'band:in_progress', 'band:planned', 'band:future'])
  })

  it('only shipped shows how Sai works today; only future shows what has no ticket yet', () => {
    expect(summary('shipped')).toMatchSnapshot()
    const future = buildRoadmapMap(FIXTURE, 'future')
    expect(future.nodes.filter((n) => n.type === 'cap').map((n) => n.id)).toEqual(['companion', 'weekly-review'])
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

  it('renders the toolbar, legend, the scenario heads and every node with its status class', () => {
    const html = render()
    expect(html).toContain('data-testid="roadmap-map"')
    for (const label of ['只看已完善', '全部', '只看未來']) expect(html).toContain(label)
    for (const n of FIXTURE.nodes) expect(html).toContain(`data-id="${n.id}"`)
    for (const s of ['shipped', 'in_progress', 'planned', 'future']) expect(html).toMatch(new RegExp(`rm-node is-${s}`))
    expect(html.match(/rm-scenario__head/g)).toHaveLength(3)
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

  it('says what is being solved now, under the scenario it serves', () => {
    const html = render()
    const now = html.slice(html.indexOf('class="rm-now"'), html.indexOf('class="rm-body"'))
    expect(now).toContain('現在在解什麼')
    expect(now).toContain('免費額度用完時對話會中斷。')
    expect(now.indexOf('以使用者知識為本的對話')).toBeLessThan(now.indexOf('模型鏈'))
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

  it('the lead names the rows in the order the map draws them', () => {
    for (const lng of ['zh-TW', 'en']) {
      const lead = i18n.t('mapLead', { ns: 'devDocs', lng }).toLowerCase()
      const at = (s: string) => lead.indexOf(i18n.t(`status.${s}`, { ns: 'devDocs', lng }).toLowerCase())
      expect(at(BANDS[0]), lng).toBeGreaterThanOrEqual(0)
      expect(at(BANDS[0]), lng).toBeLessThan(at(BANDS[BANDS.length - 1]))
    }
  })
})
