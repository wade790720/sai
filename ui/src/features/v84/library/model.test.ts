import { afterEach, describe, expect, it } from 'vitest'
import { i18n, setAppLocale } from '../../../i18n'
import type { LibrarySource, LibraryTree } from '../../sai-home/knowledge/library/model'
import {
  catalog, crumbs, domainKey, essenceCallCeiling, essenceState, findShelf, mapSkeleton, monthDay, needs, recent, refIndex, searchLine, shelfKey, shelfOfSource,
  sourceIdOf, sourceKey, spines, stagedRunId, totals,
} from './model'

const t = i18n.getFixedT(null, 'saiShell')
afterEach(() => setAppLocale('zh-TW'))

const src = (over: Partial<LibrarySource> & { id: string }): LibrarySource => ({
  title: over.id, source_kind: 'FILE', imported_at: '2026-11-01T08:00:00Z', active: true, citation_count: 0, domain: '系統', topic: '邊界', ...over,
})

const tree: LibraryTree = {
  domains: [
    { domain: '跑步', code: 60, count: 1, topics: [{ topic: '半馬訓練', count: 1, code: 61 }] },
    { domain: '未分類', code: null, count: 1, topics: [{ topic: '網址', count: 1, code: null }] },
    {
      domain: '系統', code: 10, count: 3,
      topics: [{ topic: '測試/隔離', count: 1, code: 13 }, { topic: '邊界', count: 2, code: 11 }],
      direct_sources: [{ id: 'd1', title: '直接放的', code: '10.01' }],
    },
  ],
}

const sources = [
  src({ id: 'a', code: '11.01', citation_count: 12, imported_at: '2026-11-05T00:00:00Z' }),
  src({ id: 'source.ingest.run1', code: '11.02', active: false, imported_at: '2026-11-06T00:00:00Z' }),
  src({ id: 'b', topic: '測試/隔離', citation_count: 3, imported_at: '2026-10-31T00:00:00Z' }),
  src({ id: 'web:x/y', domain: '未分類', topic: '網址', imported_at: null, refs: ['web:x/y', 'folder-key'] }),
  src({ id: 'r', domain: '跑步', topic: '半馬訓練', citation_count: 1 }),
]

describe('keys the engine routes by', () => {
  it('keys a coded shelf by its code and an uncoded one by its names, with no ":" or "/"', () => {
    expect(shelfKey('系統', '邊界', 11)).toBe('11')
    const key = shelfKey('未分類', 'a/b:c', null)
    expect(key).not.toMatch(/[:/]/)
    expect(findShelf(tree, key)).toMatchObject({ domain: '未分類', topic: 'a/b:c', code: null })
  })

  it('finds a shelf in the tree by key, and nothing for an unknown code', () => {
    expect(findShelf(tree, '13')).toMatchObject({ domain: '系統', topic: '測試/隔離', code: '13', count: 1 })
    expect(findShelf(tree, shelfKey('未分類', '網址', null))).toMatchObject({ domain: '未分類', topic: '網址', count: 1 })
    expect(findShelf(tree, '99')).toBeNull()
    expect(findShelf(tree, 's.%%%.x')).toBeNull()
    expect(findShelf(null, '11')).toBeNull()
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

  it('keys a domain by code, else by name', () => {
    expect(domainKey('系統', 10)).toBe('10')
    expect(domainKey('未分類', null)).toMatch(/^d\./)
  })
})

describe('real data to shelf rows', () => {
  it('orders domains and topics by code, uncoded last, and draws one spine per source', () => {
    const rows = catalog(tree, sources)
    expect(rows.map((d) => d.domain)).toEqual(['系統', '跑步', '未分類'])
    expect(rows[0].shelves.map((s) => s.code)).toEqual(['11', '13'])
    const boundary = rows[0].shelves[0]
    expect(boundary.spines).toEqual([{ h: 20, active: true }, { h: 6, active: false }])
    expect(rows[0].direct).toEqual([{ id: 'd1', title: '直接放的', code: '10.01' }])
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
    expect(shelfOfSource(tree, { domain: '系統', topic: '邊界' })?.key).toBe('11')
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
    const shelf = { key: '13', topic: '測試/隔離' }
    const list = needs({
      staged: 2,
      proposals: 4,
      essences: [
        { shelf, essence: { ...base, conflicts: [{ about: 'x', status: 'CONFLICTED', basis: '', sides: [] }] } },
        { shelf: { key: '11', topic: '邊界' }, essence: { ...base, stale: true } },
        { shelf: { key: '61', topic: '半馬訓練' }, essence: null },
      ],
    }, t)
    expect(list).toEqual([
      { tone: 'attn', text: '2 份新來源，等你決定要不要長出知識', go: 'doc:intake' },
      { tone: 'attn', text: 'Sai 有 4 筆整理提議，什麼都還沒動', go: 'doc:reorg' },
      { tone: 'red', text: '「測試/隔離」的精華裡有 1 個矛盾', go: 'shelf:13' },
      { tone: 'pen', text: '「邊界」的精華過時了', go: 'shelf:11' },
    ])
    expect(needs({ staged: 0, proposals: 0, essences: [] }, t)).toEqual([])
  })

  it('lists a topic name shared by two shelves once, on the first shelf', () => {
    const essence = { ...base, stale: true }
    const list = needs({ staged: 0, proposals: 0, essences: [{ shelf: { key: '11', topic: '邊界' }, essence }, { shelf: { key: 's.x.y', topic: '邊界' }, essence }] }, t)
    expect(list).toEqual([{ tone: 'pen', text: '「邊界」的精華過時了', go: 'shelf:11' }])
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
    expect(at('lib')).toEqual([])
    expect(at('shelf', '11')).toEqual([{ label: '11 邊界', route: 'shelf:11' }])
    expect(at('src', null, 'a')).toEqual([{ label: '11 邊界', route: 'shelf:11' }, { label: 'SPEC.yaml', route: 'src:a' }])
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

describe('map skeleton', () => {
  const shelf = {
    domains: [
      {
        domain: 'Sai', code: 10, count: 23,
        topics: [
          { topic: '商業策略', count: 3, code: 11 },
          { topic: '檢索', count: 2, code: 12 },
        ],
        direct_sources: [{ id: 'direct', title: '直接放的檔', code: '10.01' }],
      },
      { domain: '未分類', code: null, count: 1, topics: [{ topic: '雜', count: 1, code: null }] },
    ],
  }

  it('draws each shelf domain and its topics, and skips 未分類 and single sources', () => {
    const nodes = mapSkeleton([], shelf)
    expect(nodes.map((d) => d.label)).toEqual(['Sai'])
    expect(nodes[0]).toMatchObject({ count: 23, unit: 'sources' })
    expect(nodes[0].concepts.map((t) => [t.label, t.n, t.shelf])).toEqual([
      ['商業策略', 3, '11'],
      ['檢索', 2, '12'],
    ])
    expect(JSON.stringify(nodes)).not.toContain('直接放的檔')
    expect(JSON.stringify(nodes)).not.toContain('未分類')
  })

  it('keeps one node when a shelf domain and a formal domain share a name', () => {
    const nodes = mapSkeleton([
      { id: 'dom-sai', label: 'Sai', count: 1, concepts: [{ id: 'c-old', label: '檢索', n: 4 }, { id: 'c-keep', label: '另一概念', n: 1 }] },
      { id: 'dom-other', label: '另一領域', count: 1, concepts: [{ id: 'c2', label: '一個概念', n: 1 }] },
    ], shelf)
    expect(nodes.map((d) => d.label)).toEqual(['Sai', '另一領域'])
    const sai = nodes[0]
    expect(sai.id).toBe('dom-sai')
    expect(sai.unit).toBe('sources')
    expect(sai.count).toBe(23)
    expect(sai.concepts.map((t) => t.label)).toEqual(['商業策略', '檢索', '另一概念'])
    expect(sai.concepts.find((t) => t.label === '檢索')?.shelf).toBe('12')
    expect(sai.concepts.find((t) => t.label === '另一概念')?.shelf).toBeUndefined()
    expect(nodes[1].unit).toBe('concepts')
  })

  it('stays empty when the library and the concepts are both empty', () => {
    expect(mapSkeleton([], null)).toEqual([])
    expect(mapSkeleton([], { domains: [] })).toEqual([])
  })
})
