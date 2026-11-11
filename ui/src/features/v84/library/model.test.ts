import { afterEach, describe, expect, it } from 'vitest'
import { i18n, setAppLocale } from '../../../i18n'
import type { LibrarySource, LibraryTree } from '../../sai-home/knowledge/library/model'
import type { MapTopic } from './model'
import {
  catalog, crumbs, domainKey, essenceCallCeiling, essenceState, findShelf, mapSkeleton, monthDay, needs, pickConceptsForMap, recent, refIndex, searchLine, shelfKey, shelfOfSource,
  sourceIdOf, sourceKey, spines, stagedRunId, totals,
} from './model'

const t = i18n.getFixedT(null, 'saiShell')
afterEach(() => setAppLocale('zh-TW'))

const src = (over: Partial<LibrarySource> & { id: string }): LibrarySource => ({
  title: over.id, source_kind: 'FILE', imported_at: '2026-11-01T08:00:00Z', active: true, citation_count: 0, domain: '系統', topic: '邊界', ...over,
})

const tree: LibraryTree = {
  domains: [
    { domain: '跑步', count: 1, topics: [{ topic: '半馬訓練', count: 1 }] },
    { domain: '未分類', count: 1, topics: [{ topic: '網址', count: 1 }] },
    {
      domain: '系統', count: 3,
      topics: [{ topic: '測試/隔離', count: 1 }, { topic: '邊界', count: 2 }],
      direct_sources: [{ id: 'd1', title: '直接放的' }],
    },
  ],
}

const sources = [
  src({ id: 'a', citation_count: 12, imported_at: '2026-11-05T00:00:00Z' }),
  src({ id: 'source.ingest.run1', active: false, imported_at: '2026-11-06T00:00:00Z' }),
  src({ id: 'b', topic: '測試/隔離', citation_count: 3, imported_at: '2026-10-31T00:00:00Z' }),
  src({ id: 'web:x/y', domain: '未分類', topic: '網址', imported_at: null, refs: ['web:x/y', 'folder-key'] }),
  src({ id: 'r', domain: '跑步', topic: '半馬訓練', citation_count: 1 }),
]

describe('keys the engine routes by', () => {
  it('keys a shelf by its names, with no ":" or "/"', () => {
    const key = shelfKey('未分類', 'a/b:c')
    expect(key.startsWith('s.')).toBe(true)
    expect(key).not.toMatch(/[:/]/)
    expect(findShelf(tree, key)).toMatchObject({ domain: '未分類', topic: 'a/b:c' })
  })

  it('finds a shelf in the tree by key, and nothing for an unknown key', () => {
    expect(findShelf(tree, shelfKey('系統', '測試/隔離'))).toMatchObject({ domain: '系統', topic: '測試/隔離', count: 1 })
    expect(findShelf(tree, shelfKey('未分類', '網址'))).toMatchObject({ domain: '未分類', topic: '網址', count: 1 })
    expect(findShelf(tree, '99')).toBeNull()
    expect(findShelf(tree, 's.%%%.x')).toBeNull()
    expect(findShelf(null, shelfKey('系統', '邊界'))).toBeNull()
  })

  it('keys a source so that it survives the engine split and the URL round trip', () => {
    const id = 'web:x/y'
    const key = sourceKey(id)
    expect(key).not.toMatch(/[:/]/)
    // The engine writes encodeURIComponent(key) into the hash and reads it back with one decodeURIComponent.
    expect(sourceIdOf(decodeURIComponent(encodeURIComponent(key)))).toBe(id)
    expect(sourceIdOf('%E0%A4%A')).toBe('%E0%A4%A')
  })

  it('names the staging run behind a staged source only', () => {
    expect(stagedRunId('source.ingest.run1')).toBe('run1')
    expect(stagedRunId('source.ingest.')).toBeNull()
    expect(stagedRunId('a')).toBeNull()
  })

  it('keys a domain by its name', () => {
    expect(domainKey('系統')).toMatch(/^d\./)
    expect(domainKey('系統')).not.toBe(domainKey('未分類'))
  })
})

describe('real data to shelf rows', () => {
  it('keeps the tree order, including the topic order', () => {
    const rows = catalog(tree, sources)
    expect(rows.map((d) => d.domain)).toEqual(['跑步', '未分類', '系統'])
    const system = rows[2]
    expect(system.shelves.map((s) => s.topic)).toEqual(['測試/隔離', '邊界'])
    const boundary = system.shelves[1]
    expect(boundary.spines).toEqual([{ h: 20, active: true }, { h: 6, active: false }])
    expect(system.direct).toEqual([{ id: 'd1', title: '直接放的' }])
  })

  it('caps a spine at the height of 16 citations and the row at 16 spines', () => {
    expect(spines([{ citation_count: 400, active: true }])[0].h).toBe(22)
    expect(spines(Array.from({ length: 30 }, () => ({ citation_count: 0, active: true })))).toHaveLength(16)
  })

  it('totals sources, domains, topics and citations', () => {
    expect(totals(tree, sources)).toEqual({ sources: 5, domains: 3, shelves: 4, cited: 16 })
  })

  it('lists the most recently added first and skips rows with no date', () => {
    expect(recent(sources, 3).map((s) => s.id)).toEqual(['source.ingest.run1', 'a', 'r'])
  })

  it('finds the shelf a source sits on', () => {
    expect(shelfOfSource(tree, { domain: '系統', topic: '邊界' })?.key).toBe(shelfKey('系統', '邊界'))
    expect(shelfOfSource(tree, { domain: '系統', topic: '' })).toBeNull()
    expect(shelfOfSource(tree, { domain: null, topic: null })).toBeNull()
  })

  it('maps every ref a concept may cite to the library source', () => {
    const refs = refIndex(sources)
    expect(refs.get('folder-key')).toBe('web:x/y')
    expect(refs.get('a')).toBe('a')
  })
})

describe('essence state and 需要你', () => {
  const base = { ok: true, logic: [{ text: 'x', source_ids: ['a'] }], stances: [], dropped: 0, used: [] }

  it('reads none, stale, conflict or ok from a saved essence', () => {
    expect(essenceState(null)).toBe('none')
    expect(essenceState({ ...base, logic: [] })).toBe('none')
    expect(essenceState({ ...base, stale: true })).toBe('stale')
    expect(essenceState({ ...base, conflicts: [{ about: 'x', status: 'UNCONFIRMED', basis: '', sides: [] }] })).toBe('ok')
    expect(essenceState({ ...base, conflicts: [{ about: 'x', status: 'CONFLICTED', basis: '', sides: [] }] })).toBe('conflict')
  })

  it('lists staged sources, pending proposals, conflicts and stale essences, and nothing else', () => {
    const isolation = shelfKey('系統', '測試/隔離')
    const boundary = shelfKey('系統', '邊界')
    const list = needs({
      staged: 2,
      proposals: 4,
      essences: [
        { shelf: { key: isolation, topic: '測試/隔離' }, essence: { ...base, conflicts: [{ about: 'x', status: 'CONFLICTED', basis: '', sides: [] }] } },
        { shelf: { key: boundary, topic: '邊界' }, essence: { ...base, stale: true } },
        { shelf: { key: shelfKey('跑步', '半馬訓練'), topic: '半馬訓練' }, essence: null },
      ],
    }, t)
    expect(list).toEqual([
      { tone: 'attn', text: '2 份新來源，等你決定要不要長出知識', go: 'doc:intake' },
      { tone: 'attn', text: 'Sai 有 4 筆整理提議，什麼都還沒動', go: 'doc:reorg' },
      { tone: 'red', text: '「測試/隔離」的精華裡有 1 個矛盾', go: `shelf:${isolation}` },
      { tone: 'pen', text: '「邊界」的精華過時了', go: `shelf:${boundary}` },
    ])
    expect(needs({ staged: 0, proposals: 0, essences: [] }, t)).toEqual([])
  })

  it('lists a topic name shared by two shelves once, on the first shelf', () => {
    const essence = { ...base, stale: true }
    const first = shelfKey('系統', '邊界')
    const list = needs({ staged: 0, proposals: 0, essences: [{ shelf: { key: first, topic: '邊界' }, essence }, { shelf: { key: 's.x.y', topic: '邊界' }, essence }] }, t)
    expect(list).toEqual([{ tone: 'pen', text: '「邊界」的精華過時了', go: `shelf:${first}` }])
  })
})

describe('search line, breadcrumb and dates', () => {
  it('says when the search was widened, and with which words', () => {
    expect(searchLine(2, null, t)).toBe('找到 2 份')
    expect(searchLine(2, { q: 'Workspace', terms: ['Workspace'], fallback: 'direct', rewritten: false }, t)).toBe('找到 2 份')
    expect(searchLine(3, { q: 'Workspace', terms: ['Workspace', '工作區'], fallback: 'query_rewrite', rewritten: true }, t))
      .toBe('找到 3 份 · 已用同義詞擴展搜尋：Workspace → 工作區')
    expect(searchLine(1, { q: 'a b', terms: ['a b'], fallback: 'token_match', rewritten: false }, t)).toBe('找到 1 份 · 已用同義詞擴展搜尋')
  })

  it('builds the steps after 「圖書館」 for each screen', () => {
    const source = (id: string) => (id === 'a' ? { title: 'SPEC.yaml', domain: '系統', topic: '邊界' } : undefined)
    const at = (view: 'lib' | 'shelf' | 'src' | 'intake' | 'reorg', shelf: string | null = null, src: string | null = null) =>
      crumbs({ view, shelf, source: src, domain: null }, { tree, source }, t)
    const boundary = shelfKey('系統', '邊界')
    expect(at('lib')).toEqual([])
    expect(at('shelf', boundary)).toEqual([{ label: '邊界', route: `shelf:${boundary}` }])
    expect(at('src', null, 'a')).toEqual([{ label: '邊界', route: `shelf:${boundary}` }, { label: 'SPEC.yaml', route: 'src:a' }])
    expect(at('src', null, 'gone')).toEqual([{ label: '來源', route: 'src:gone' }])
    expect(at('intake')).toEqual([{ label: '新進來源', route: 'doc:intake' }])
    expect(at('reorg')).toEqual([{ label: '整理提議', route: 'doc:reorg' }])
  })

  it('writes a month and day from an ISO date', () => {
    expect(monthDay('2026-11-05T08:00:00Z')).toBe('11/5')
    expect(monthDay(null)).toBe('')
    expect(monthDay('soon')).toBe('')
  })
})

describe('essence call ceiling', () => {
  it('is three calls for one batch, and never more than thirty', () => {
    expect(essenceCallCeiling(0)).toBe(0)
    expect(essenceCallCeiling(1)).toBe(3)
    expect(essenceCallCeiling(8)).toBe(3)
    expect(essenceCallCeiling(9)).toBe(6)
    expect(essenceCallCeiling(20)).toBe(9)
    expect(essenceCallCeiling(80)).toBe(30)
    expect(essenceCallCeiling(81)).toBe(30)
  })
})

describe('on a language switch', () => {
  it('words the search line, the needs and the breadcrumb in English', async () => {
    await setAppLocale('en')
    expect(searchLine(1, null, t)).toBe('Found 1 source')
    expect(searchLine(3, { q: 'Workspace', terms: ['Workspace', '工作區'], fallback: 'query_rewrite', rewritten: true }, t))
      .toBe('Found 3 sources · Search widened with synonyms: Workspace → 工作區')
    expect(needs({ staged: 2, proposals: 1, essences: [] }, t).map((n) => n.text)).toEqual([
      '2 new sources are waiting for you to decide whether to grow knowledge from them',
      'Sai has 1 organizing suggestion. Nothing has moved yet',
    ])
    expect(crumbs({ view: 'reorg', shelf: null, source: null, domain: null }, { tree, source: () => undefined }, t)).toEqual([{ label: 'Suggestions', route: 'doc:reorg' }])
  })
})

describe('concepts kept for one map domain', () => {
  const concept = (id: string, label: string, sources: number) => ({
    id,
    label,
    sources: Array.from({ length: sources }, (_, i) => i),
  })

  it('keeps a same-name concept when five busier concepts would fill the cap', () => {
    const concepts = [
      concept('a', '甲', 10),
      concept('b', '乙', 9),
      concept('c', '丙', 8),
      concept('d', '丁', 7),
      concept('e', '戊', 6),
      concept('same', '檢索', 1),
    ]
    const picked = pickConceptsForMap(concepts, ['檢索'], 5)
    expect(picked.map((row) => row.id).sort()).toEqual(['a', 'b', 'c', 'd', 'same'])
    expect(concepts.map((row) => row.id)).toEqual(['a', 'b', 'c', 'd', 'e', 'same'])
  })

  it('keeps every same-name concept once they already pass the cap', () => {
    const names = ['甲', '乙', '丙', '丁', '戊', '己']
    const concepts = [
      concept('busy', '其他', 50),
      ...names.map((label, i) => concept(`r${i}`, label, 1)),
    ]
    expect(pickConceptsForMap(concepts, names, 5).map((row) => row.id).sort()).toEqual(['r0', 'r1', 'r2', 'r3', 'r4', 'r5'])
  })

  it('cannot type a concept that also carries a shelf', () => {
    const conceptShelfIsUnrepresentable: { kind: 'concept'; id: string; label: string; n: number; shelf: string } extends MapTopic ? never : true = true
    expect(conceptShelfIsUnrepresentable).toBe(true)
  })

  it('fills the cap by source count when no shelf topic shares a name', () => {
    const concepts = [
      concept('a', '甲', 1),
      concept('b', '乙', 5),
      concept('c', '丙', 4),
      concept('d', '丁', 3),
      concept('e', '戊', 2),
      concept('f', '己', 6),
    ]
    expect(pickConceptsForMap(concepts, [], 5).map((row) => row.id).sort()).toEqual(['b', 'c', 'd', 'e', 'f'])
  })
})

describe('map skeleton', () => {
  const shelf = {
    domains: [
      {
        domain: 'Sai', count: 23,
        topics: [
          { topic: '商業策略', count: 3 },
          { topic: '檢索', count: 2 },
        ],
        direct_sources: [{ id: 'direct', title: '直接放的檔' }],
      },
      { domain: '未分類', count: 1, topics: [{ topic: '雜', count: 1 }] },
    ],
  }

  const child = (t: { kind?: string; id: string; label: string; n: number; shelf?: string }) =>
    [t.kind ?? null, t.label, t.id, t.shelf ?? null, t.n]

  it('draws each shelf domain and its topics, and skips 未分類 and single sources', () => {
    const nodes = mapSkeleton([], shelf)
    expect(nodes.map((d) => d.label)).toEqual(['Sai'])
    expect(nodes[0]).toMatchObject({ count: 23, unit: 'sources' })
    expect(nodes[0].concepts.map(child)).toEqual([
      ['topic', '商業策略', shelfKey('Sai', '商業策略'), shelfKey('Sai', '商業策略'), 3],
      ['topic', '檢索', shelfKey('Sai', '檢索'), shelfKey('Sai', '檢索'), 2],
    ])
    expect(JSON.stringify(nodes)).not.toContain('直接放的檔')
    expect(JSON.stringify(nodes)).not.toContain('未分類')
  })

  it('keeps one domain when a shelf and a formal domain share a name, and keeps a same-name topic and concept', () => {
    const nodes = mapSkeleton([
      { id: 'dom-sai', label: 'Sai', count: 1, concepts: [{ id: 'c-old', label: '檢索', n: 4 }, { id: 'c-keep', label: '另一概念', n: 1 }] },
      { id: 'dom-other', label: '另一領域', count: 1, concepts: [{ id: 'c2', label: '一個概念', n: 1 }] },
    ], shelf)
    expect(nodes.map((d) => [d.id, d.label])).toEqual([['dom-sai', 'Sai'], ['dom-other', '另一領域']])
    const sai = nodes[0]
    expect(sai.unit).toBe('sources')
    expect(sai.count).toBe(23)
    expect(sai.concepts.map(child)).toEqual([
      ['topic', '商業策略', shelfKey('Sai', '商業策略'), shelfKey('Sai', '商業策略'), 3],
      ['topic', '檢索', shelfKey('Sai', '檢索'), shelfKey('Sai', '檢索'), 2],
      ['concept', '檢索', 'c-old', null, 4],
      ['concept', '另一概念', 'c-keep', null, 1],
    ])
    expect(nodes[1].unit).toBe('concepts')
    expect(nodes[1].concepts.map(child)).toEqual([
      ['concept', '一個概念', 'c2', null, 1],
    ])
  })

  it('projects a concept on its own id when no shelf shares the domain', () => {
    const nodes = mapSkeleton(
      [{ id: 'dom', label: '領域', count: 1, concepts: [{ id: 'c-only', label: '檢索', n: 3 }] }],
      { domains: [] },
    )
    expect(nodes.map((d) => [d.id, d.label, d.unit])).toEqual([['dom', '領域', 'concepts']])
    expect(nodes[0].concepts.map(child)).toEqual([
      ['concept', '檢索', 'c-only', null, 3],
    ])
  })

  it('keeps every same-name pair when several topics and concepts share labels', () => {
    const labels = ['甲', '乙', '丙']
    const nodes = mapSkeleton(
      [{
        id: 'dom', label: '領域', count: 3,
        concepts: labels.map((label, i) => ({ id: `c${i}`, label, n: i + 1 })),
      }],
      {
        domains: [{
          domain: '領域', count: 9,
          topics: labels.map((topic, i) => ({ topic, count: (i + 1) * 10 })),
        }],
      },
    )
    expect(nodes).toHaveLength(1)
    expect(nodes[0].id).toBe('dom')
    expect(nodes[0].concepts.map(child)).toEqual([
      ['topic', '甲', shelfKey('領域', '甲'), shelfKey('領域', '甲'), 10],
      ['topic', '乙', shelfKey('領域', '乙'), shelfKey('領域', '乙'), 20],
      ['topic', '丙', shelfKey('領域', '丙'), shelfKey('領域', '丙'), 30],
      ['concept', '甲', 'c0', null, 1],
      ['concept', '乙', 'c1', null, 2],
      ['concept', '丙', 'c2', null, 3],
    ])
  })

  it('stays empty when the library and the concepts are both empty', () => {
    expect(mapSkeleton([], null)).toEqual([])
    expect(mapSkeleton([], { domains: [] })).toEqual([])
  })
})

describe('shelf route and topic registry id stay different jobs', () => {
  const TPC = 'tpc_keep'
  const CONCEPT = 'c-price'

  const shelfOf = (domain: string, topic: string, topicId: string | null): LibraryTree => ({
    domains: [{ domain, count: 2, topics: [{ topic, count: 2, topic_id: topicId }] }],
  })

  const project = (
    libraryDomain: string,
    topic: string,
    topicId: string | null,
    knowledge: { label: string; shelfLabel?: string },
  ) => mapSkeleton([
    {
      id: 'dom-price',
      label: knowledge.label,
      ...(knowledge.shelfLabel ? { shelfLabel: knowledge.shelfLabel } : {}),
      count: 1,
      concepts: [{ id: CONCEPT, label: '方案', n: 1 }],
    },
  ], shelfOf(libraryDomain, topic, topicId))

  const row = (nodes: ReturnType<typeof mapSkeleton>) => {
    const topics = nodes.flatMap((d) => d.concepts.filter((c) => c.kind === 'topic'))
    const concepts = nodes.flatMap((d) => d.concepts.filter((c) => c.kind === 'concept'))
    const topic = topics[0]
    return {
      domainIds: nodes.map((d) => d.id),
      labels: nodes.map((d) => d.label),
      topicId: topic?.id ?? null,
      route: topic?.kind === 'topic' ? topic.shelf : null,
      topicLabel: topic?.label ?? null,
      conceptIds: concepts.map((c) => c.id),
      sameNamePairs: nodes.flatMap((d) => d.concepts).filter((c) => c.label === '方案').map((c) => c.kind),
      mapMentionsRegistryId: JSON.stringify(nodes).includes(TPC),
    }
  }

  it('keeps tpc_ off the map while the route follows the current shelf names', () => {
    const before = row(project('定價', '方案', TPC, { label: '定價' }))
    const displayName = row(project('定價', '方案', TPC, { label: '顯示名', shelfLabel: '定價' }))
    const topicRenamed = row(project('定價', '價格', null, { label: '定價' }))
    const domainMoved = row(project('商業', '方案', TPC, { label: '定價' }))
    const pricePlan = shelfKey('定價', '方案')
    const priceNew = shelfKey('定價', '價格')
    const tradePlan = shelfKey('商業', '方案')

    expect([before, displayName, topicRenamed, domainMoved]).toEqual([
      {
        domainIds: ['dom-price'],
        labels: ['定價'],
        topicId: pricePlan,
        route: pricePlan,
        topicLabel: '方案',
        conceptIds: [CONCEPT],
        sameNamePairs: ['topic', 'concept'],
        mapMentionsRegistryId: false,
      },
      {
        domainIds: ['dom-price'],
        labels: ['顯示名'],
        topicId: pricePlan,
        route: pricePlan,
        topicLabel: '方案',
        conceptIds: [CONCEPT],
        sameNamePairs: ['topic', 'concept'],
        mapMentionsRegistryId: false,
      },
      {
        domainIds: ['dom-price'],
        labels: ['定價'],
        topicId: priceNew,
        route: priceNew,
        topicLabel: '價格',
        conceptIds: [CONCEPT],
        sameNamePairs: ['concept'],
        mapMentionsRegistryId: false,
      },
      {
        domainIds: ['dom-price', domainKey('商業')],
        labels: ['定價', '商業'],
        topicId: tradePlan,
        route: tradePlan,
        topicLabel: '方案',
        conceptIds: [CONCEPT],
        sameNamePairs: ['concept', 'topic'],
        mapMentionsRegistryId: false,
      },
    ])
    for (const key of [pricePlan, priceNew, tradePlan]) {
      expect(key.includes(':') || key.includes('/')).toBe(false)
      expect(encodeURIComponent(key).includes('/')).toBe(false)
    }
  })

  it('resolves the current shelf and still decodes a previous shelf link', () => {
    const moved = shelfOf('商業', '方案', TPC)
    expect(findShelf(moved, shelfKey('商業', '方案'))).toMatchObject({ domain: '商業', topic: '方案', count: 2 })
    expect(findShelf(moved, shelfKey('定價', '方案'))).toMatchObject({ domain: '定價', topic: '方案', count: 0 })
    const renamed = shelfOf('定價', '價格', null)
    expect(findShelf(renamed, shelfKey('定價', '價格'))).toMatchObject({ domain: '定價', topic: '價格', count: 2 })
    expect(findShelf(renamed, shelfKey('定價', '方案'))).toMatchObject({ domain: '定價', topic: '方案', count: 0 })
    const slash = '課/週:章'
    expect(findShelf(shelfOf('定價', slash, TPC), shelfKey('定價', slash))?.topic).toBe(slash)
  })

  it('draws no topic when the topic name is blank', () => {
    const nodes = mapSkeleton([], { domains: [{ domain: '定價', count: 1, topics: [{ topic: '', count: 1 }] }] })
    expect(nodes.map((d) => d.label)).toEqual(['定價'])
    expect(nodes[0].concepts).toEqual([])
  })
})
