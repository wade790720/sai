import { afterEach, describe, expect, it } from 'vitest'
import { i18n, setAppLocale } from '../../../i18n'
import type { LibrarySource, LibraryTree, RegionRef } from '../../sai-home/knowledge/library/model'
import {
  UNPLACED_KEY, around, importOutcomes, byFolder, crumbs, essenceCallCeiling, essenceState, findPlace, inPlace, mapSkeleton, monthDay, needs, pickConceptsForMap, REFINED_PER_REGION,
  placeOf, recent, refIndex, regionSignature, routeId, routeKey, searchLine, stagedRunId, totals,
} from './model'

const t = i18n.getFixedT(null, 'saiShell')
afterEach(() => setAppLocale('zh-TW'))

const SYS: RegionRef = { id: 'dom_sys', name: '系統' }
const RUN: RegionRef = { id: 'dom_run', name: '跑步' }

const src = (over: Partial<LibrarySource> & { id: string }): LibrarySource => ({
  title: over.id, source_kind: 'FILE', imported_at: '2026-11-01T08:00:00Z', active: true, citation_count: 0,
  primary_region: SYS, also_in: [], source_folder: '', ...over,
})

const group = (count: number) => ({ count, sourceIds: [], refined: { done: 0, total: count } })
const tree: LibraryTree = { regions: [{ region: SYS, ...group(3) }, { region: RUN, ...group(1) }], unplaced: group(1) }

const sources = [
  src({ id: 'a', citation_count: 12, imported_at: '2026-11-05T00:00:00Z' }),
  src({ id: 'source.ingest.run1', active: false, imported_at: '2026-11-06T00:00:00Z' }),
  src({ id: 'b', citation_count: 3, imported_at: '2026-10-31T00:00:00Z' }),
  src({ id: 'web:x/y', primary_region: null, source_folder: '網址', imported_at: null, refs: ['web:x/y', 'folder-key'] }),
  src({ id: 'r', primary_region: RUN, citation_count: 1 }),
]

describe('keys the engine routes by', () => {
  it('keys an id so that it survives the engine split and the URL round trip', () => {
    const id = 'web:x/y'
    const key = routeKey(id)
    expect(key).not.toMatch(/[:/]/)
    expect(routeId(decodeURIComponent(encodeURIComponent(key)))).toBe(id)
    expect(routeId('%E0%A4%A')).toBe('%E0%A4%A')
  })

  it('names the staging run behind a staged source only', () => {
    expect(stagedRunId('source.ingest.run1')).toBe('run1')
    expect(stagedRunId('source.ingest.')).toBeNull()
    expect(stagedRunId('a')).toBeNull()
  })
})

describe('places: a region or 未歸屬', () => {
  it('finds a region page by its id key, 未歸屬 by its own key, and nothing for a region that is gone', () => {
    expect(findPlace(tree, routeKey('dom_sys'))).toMatchObject({ region: SYS, group: { count: 3 } })
    expect(findPlace(tree, UNPLACED_KEY)).toEqual({ key: UNPLACED_KEY, region: null, group: tree.unplaced })
    expect(findPlace(tree, 'dom_gone')).toBeNull()
    expect(findPlace(null, 'dom_sys')).toBeNull()
  })

  it('places a source by its primary region, and an unplaced one in 未歸屬', () => {
    expect(placeOf(tree, { primary_region: RUN })?.key).toBe('dom_run')
    expect(placeOf(tree, { primary_region: null })?.key).toBe(UNPLACED_KEY)
    expect(placeOf(tree, { primary_region: { id: 'dom_gone', name: 'x' } })).toBeNull()
  })

  it('lists the sources of one place in arrival order', () => {
    expect(inPlace(sources, SYS).map((s) => s.id)).toEqual(['a', 'source.ingest.run1', 'b'])
    expect(inPlace(sources, null).map((s) => s.id)).toEqual(['web:x/y'])
    const lost = [...sources, src({ id: 'gone', primary_region: { id: 'dom_gone', name: '已拒絕' } })]
    expect(inPlace(lost, null, new Set(['dom_sys', 'dom_run'])).map((s) => s.id)).toEqual(['web:x/y', 'gone'])
  })

  it('groups by source folder, folders in name order and no folder last', () => {
    const rows = [src({ id: '1', source_folder: 'b' }), src({ id: '2' }), src({ id: '3', source_folder: 'a' }), src({ id: '4', source_folder: 'b' })]
    expect(byFolder(rows).map((g) => [g.folder, g.sources.map((s) => s.id)])).toEqual([['a', ['3']], ['b', ['1', '4']], ['', ['2']]])
  })

  it('totals sources, regions, unplaced and citations', () => {
    expect(totals(tree, sources)).toEqual({ sources: 5, regions: 2, unplaced: 1, cited: 16 })
  })

  it('lists the most recently added first and skips rows with no date', () => {
    expect(recent(sources, 3).map((s) => s.id)).toEqual(['source.ingest.run1', 'a', 'r'])
  })

  it('maps every ref a concept may cite to the library source', () => {
    const refs = refIndex(sources)
    expect(refs.get('folder-key')).toBe('web:x/y')
    expect(refs.get('a')).toBe('a')
  })

  it('changes its signature when a source moves or a region is renamed', () => {
    const moved: LibraryTree = { ...tree, regions: [{ region: SYS, ...group(2) }, { region: RUN, ...group(2) }] }
    const renamed: LibraryTree = { ...tree, regions: [{ region: { ...SYS, name: '架構' }, ...group(3) }, tree.regions[1]] }
    expect(new Set([regionSignature(tree), regionSignature(moved), regionSignature(renamed)]).size).toBe(3)
    expect(regionSignature(null)).toBe('')
  })

  it('changes its signature when a refined document is deleted, even when the region counts stay the same', () => {
    const withStale = [src({ id: 'a', refined: { id: 'rf_a', stale: true } }), src({ id: 'b' })]
    const deleted = [src({ id: 'a', refined: null }), src({ id: 'b' })]
    const older = [src({ id: 'a', refined: { id: 'rf_a0', stale: true } }), src({ id: 'b' })]
    expect(new Set([regionSignature(tree, withStale), regionSignature(tree, deleted), regionSignature(tree, older)]).size).toBe(3)
    expect(regionSignature(tree, deleted)).toBe(regionSignature(tree, [src({ id: 'b' })]))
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

  it('lists conflicts and stale essences, and nothing else', () => {
    const list = needs({
      essences: [
        { place: { key: 'dom_sys', name: '系統' }, essence: { ...base, conflicts: [{ about: 'x', status: 'CONFLICTED', basis: '', sides: [] }] } },
        { place: { key: 'dom_run', name: '跑步' }, essence: { ...base, stale: true } },
        { place: { key: 'dom_x', name: '其他' }, essence: null },
      ],
    }, t)
    expect(list).toEqual([
      { tone: 'red', text: '「系統」的跨書整理裡有 1 個矛盾', go: 'shelf:dom_sys', action: '看矛盾', essenceOf: 'dom_sys' },
      { tone: 'pen', text: '「跑步」的跨書整理過時了', go: 'shelf:dom_run', action: '再做一次', essenceOf: 'dom_run' },
    ])
    expect(needs({ essences: [] }, t)).toEqual([])
  })

  it('lists each region on its own, even when two share a name', () => {
    const conflicted = { ...base, conflicts: [{ about: 'x', status: 'CONFLICTED' as const, basis: '', sides: [] }] }
    const list = needs({ essences: [{ place: { key: 'dom_a', name: '同名' }, essence: base }, { place: { key: 'dom_b', name: '同名' }, essence: conflicted }] }, t)
    expect(list).toEqual([{ tone: 'red', text: '「同名」的跨書整理裡有 1 個矛盾', go: 'shelf:dom_b', action: '看矛盾', essenceOf: 'dom_b' }])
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

  it('builds the steps after 「檔案庫」 for each screen', () => {
    const source = (id: string) => (id === 'a' ? { title: 'SPEC.yaml', primary_region: SYS } : id === 'u' ? { title: '收據', primary_region: null } : undefined)
    const at = (view: 'lib' | 'shelf' | 'src' | 'reorg', shelf: string | null = null, s: string | null = null) =>
      crumbs({ view, shelf, source: s, domain: null }, { tree, sources: null, source }, t)
    expect(at('lib')).toEqual([])
    expect(at('shelf', 'dom_sys')).toEqual([{ label: '系統', route: 'shelf:dom_sys' }])
    expect(at('shelf', UNPLACED_KEY)).toEqual([{ label: '未歸屬', route: 'shelf:unplaced' }])
    expect(at('shelf', 'dom_gone')).toEqual([{ label: '區域', route: 'shelf:dom_gone' }])
    expect(at('src', null, 'a')).toEqual([{ label: '系統', route: 'shelf:dom_sys' }, { label: 'SPEC.yaml', route: 'src:a' }])
    expect(at('src', null, 'u')).toEqual([{ label: '未歸屬', route: 'shelf:unplaced' }, { label: '收據', route: 'src:u' }])
    expect(at('src', null, 'gone')).toEqual([{ label: '來源', route: 'src:gone' }])
    expect(at('reorg')).toEqual([{ label: '整理提議', route: 'doc:reorg' }])
  })

  it('names an old address of a source kept as its original by the source, right below its region', () => {
    const kept = src({ id: 'a', title: '收據', refined: null, original_only: { id: 'rf_a', stale: false, as_is: true } })
    const noted = src({ id: 'b', title: '年報', refined: { id: 'rf_b', stale: false } })
    const ctx = { tree, sources: [kept, noted], source: () => undefined }
    const route = (refined: string) => ({ view: 'refined' as const, shelf: null, source: null, domain: null, refined })
    expect(crumbs(route('rf_a'), ctx, t)).toEqual([{ label: '收據', route: 'refined:rf_a' }])
    expect(crumbs(route('rf_b'), ctx, t)).toEqual([{ label: '筆記', route: 'refined:rf_b' }])
    expect(around(route('rf_a'), ctx)).toEqual({ shelf: 'dom_sys', first: null, refined: 'rf_a', source: null, ready: true })
    expect(around(route('rf_b'), ctx).source).toBe('b')
  })

  it('gives − and + their Library targets: the region of a page, the first source of a region, the refined document of a source, the source of a refined document', () => {
    const list = [
      src({ id: 'a', refined: { id: 'rf_a', stale: false } }),
      src({ id: 'b' }),
      src({ id: 'web:x/y', primary_region: null, source_folder: '網址', refined: { id: 'rf_w', stale: true } }),
      src({ id: 'gone', primary_region: { id: 'dom_gone', name: '已拒絕' }, source_folder: '' }),
    ]
    const at = (route: Parameters<typeof around>[0]) => around(route, { tree, sources: list })
    const r = (view: 'shelf' | 'src' | 'refined', key: string) => ({ view, shelf: view === 'shelf' ? key : null, source: view === 'src' ? key : null, domain: null, refined: view === 'refined' ? key : null })
    expect(at(r('shelf', 'dom_sys'))).toEqual({ shelf: 'dom_sys', first: 'a', refined: null, source: null, ready: true })
    expect(at(r('shelf', 'dom_run'))).toEqual({ shelf: 'dom_run', first: null, refined: null, source: null, ready: true })
    expect(at(r('shelf', UNPLACED_KEY))).toEqual({ shelf: UNPLACED_KEY, first: routeKey('web:x/y'), refined: null, source: null, ready: true })
    expect(at(r('src', 'a'))).toEqual({ shelf: 'dom_sys', first: null, refined: 'rf_a', source: null, ready: true })
    expect(at(r('src', 'b'))).toEqual({ shelf: 'dom_sys', first: null, refined: null, source: null, ready: true })
    expect(at(r('src', routeKey('web:x/y')))).toEqual({ shelf: UNPLACED_KEY, first: null, refined: 'rf_w', source: null, ready: true })
    expect(at(r('src', 'gone'))).toEqual({ shelf: UNPLACED_KEY, first: null, refined: null, source: null, ready: true })
    expect(at(r('refined', 'rf_w'))).toEqual({ shelf: UNPLACED_KEY, first: null, refined: 'rf_w', source: routeKey('web:x/y'), ready: true })
    expect(at(r('shelf', 'dom_none'))).toEqual({ shelf: null, first: null, refined: null, source: null, ready: true })
    expect(around(r('src', 'a'), { tree: null, sources: list })).toEqual({ shelf: null, first: null, refined: null, source: null, ready: false })
    expect(around(r('src', 'a'), { tree: null, sources: null, failed: true })).toEqual({ shelf: null, first: null, refined: null, source: null, ready: true })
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
    expect(essenceCallCeiling(9)).toBe(7)
    expect(essenceCallCeiling(20)).toBe(10)
    expect(essenceCallCeiling(80)).toBe(30)
    expect(essenceCallCeiling(81)).toBe(30)
  })
})

describe('on a language switch', () => {
  it('words the search line and the breadcrumb in English', async () => {
    await setAppLocale('en')
    expect(searchLine(1, null, t)).toBe('Found 1 source')
    expect(searchLine(3, { q: 'Workspace', terms: ['Workspace', '工作區'], fallback: 'query_rewrite', rewritten: true }, t))
      .toBe('Found 3 sources · Search widened with synonyms: Workspace → 工作區')
    expect(crumbs({ view: 'shelf', shelf: UNPLACED_KEY, source: null, domain: null }, { tree, sources: null, source: () => undefined }, t)).toEqual([{ label: 'Unplaced', route: 'shelf:unplaced' }])
  })
})

describe('concepts kept for one map region', () => {
  const concept = (id: string, sources: number) => ({ id, sources: Array.from({ length: sources }, (_, i) => i) })

  it('keeps the busiest, in their order on a tie, and leaves the input alone', () => {
    const concepts = [concept('a', 1), concept('b', 5), concept('c', 4), concept('d', 5), concept('e', 2), concept('f', 6)]
    expect(pickConceptsForMap(concepts, 3).map((row) => row.id)).toEqual(['f', 'b', 'd'])
    expect(concepts.map((row) => row.id)).toEqual(['a', 'b', 'c', 'd', 'e', 'f'])
  })

  it('keeps the ends of a cross-region link first, then other link ends, so the links can be drawn', () => {
    const concepts = [concept('a', 1), concept('b', 5), concept('c', 4), concept('d', 0)]
    expect(pickConceptsForMap(concepts, 3, new Map([['a', 2], ['d', 1]])).map((row) => row.id)).toEqual(['a', 'd', 'b'])
  })
})

describe('map skeleton', () => {
  const k = (id: string, label: string, concepts: { id: string; label: string; n: number }[] = []) =>
    ({ id, label, count: concepts.length, concepts: concepts.map((c) => ({ ...c, alsoIn: [] })) })

  it('joins the Library to the knowledge index by region id and takes the counts from the Library', () => {
    const refinedTree: LibraryTree = { ...tree, regions: [{ region: SYS, count: 3, sourceIds: [], refined: { done: 1, total: 3 } }, { region: RUN, ...group(1) }] }
    const nodes = mapSkeleton([k('dom_sys', '顯示名', [{ id: 'c1', label: '概念', n: 4 }]), k('dom_run', '系統')], refinedTree, null, '未歸屬')
    expect(nodes.map((d) => [d.id, d.label, d.count, d.sources, d.toRefine, d.libraryKey])).toEqual([
      ['dom_sys', '顯示名', 1, 3, 2, 'dom_sys'], ['dom_run', '系統', 0, 1, 1, 'dom_run'], ['domain:unplaced', '未歸屬', 0, 1, 1, 'unplaced'],
    ])
    expect(nodes[0].concepts).toEqual([{ kind: 'concept', id: 'c1', label: '概念', n: 4, alsoIn: [] }])
  })

  it('adds every Library region the index lacks, even one with no source', () => {
    const empty: RegionRef = { id: 'dom_empty', name: '空' }
    const nodes = mapSkeleton([k('dom_c', '只有概念')], { regions: [...tree.regions, { region: empty, ...group(0) }], unplaced: group(0) }, null, '未歸屬')
    expect(nodes.map((d) => [d.id, d.sources])).toEqual([['dom_c', null], ['dom_sys', 3], ['dom_run', 1], ['dom_empty', 0]])
  })

  it('puts a refined document in its source primary region, else in 未歸屬, and marks it out of date', () => {
    const sources = [
      src({ id: 'a', title: '甲', refined: { id: 'ref_a', stale: false } }),
      src({ id: 'b', title: '乙', primary_region: null, refined: { id: 'ref_b', stale: true } }),
      src({ id: 'c', title: '丙', primary_region: { id: 'dom_gone', name: '拒絕了' }, refined: { id: 'ref_c', stale: false } }),
      src({ id: 'd', title: '丁' }),
    ]
    const nodes = mapSkeleton([], tree, sources, '未歸屬')
    expect(nodes.find((d) => d.id === 'dom_sys')?.concepts).toEqual([{ kind: 'refined', id: 'ref_a', label: '甲', stale: false }])
    expect(nodes.at(-1)?.concepts).toEqual([{ kind: 'refined', id: 'ref_b', label: '乙', stale: true }, { kind: 'refined', id: 'ref_c', label: '丙', stale: false }])
  })

  it('draws at most a few refined documents per region, the newest', () => {
    const sources = Array.from({ length: REFINED_PER_REGION + 2 }, (_, i) => src({ id: `s${i}`, refined: { id: `ref_${i}`, stale: false } }))
    const nodes = mapSkeleton([], tree, sources, '未歸屬')
    const ids = nodes[0].concepts.map((n) => n.id)
    expect(ids).toHaveLength(REFINED_PER_REGION)
    expect(ids.at(-1)).toBe(`ref_${REFINED_PER_REGION + 1}`)
  })

  it('stays empty when the library and the concepts are both empty', () => {
    expect(mapSkeleton([], null, null, '未歸屬')).toEqual([])
    expect(mapSkeleton([], { regions: [], unplaced: group(0) }, [], '未歸屬')).toEqual([])
  })
})

describe('importOutcomes', () => {
  it('lists upload failures first, then each inventoried file by its uploaded path', () => {
    expect(importOutcomes([
      { path: 'a.md', original_path: 'drop/a.md', status: 'STAGED', run_id: 'col_1-0000' },
      { path: 'b.md', status: 'STAGED', same_bytes_as: 'source.ingest.x' },
      { path: 'c.png', status: 'IMAGE' },
      { path: 'd.exe', status: 'UNSUPPORTED' },
      { path: 'e.pdf', status: 'UNREADABLE' },
      { path: 'img/fig.png', status: 'FIGURE' },
      { path: 'pic.png', status: 'UNSUPPORTED', reason: 'image_not_knowledge' },
      { path: 'z/huge.pdf', status: 'UNREADABLE', reason: 'file_too_large' },
    ], [{ path: 'big.pdf', code: 'file_too_large' }, { path: 'f.txt', code: 'network' }, { path: 'g.txt', code: 'http_500' }])).toEqual([
      { path: 'big.pdf', outcome: 'too_large' },
      { path: 'f.txt', outcome: 'offline' },
      { path: 'g.txt', outcome: 'failed', code: 'http_500' },
      { path: 'drop/a.md', outcome: 'added', sourceId: 'source.ingest.col_1-0000' },
      { path: 'b.md', outcome: 'duplicate', sourceId: 'source.ingest.x' },
      { path: 'c.png', outcome: 'image' },
      { path: 'd.exe', outcome: 'unsupported' },
      { path: 'e.pdf', outcome: 'unreadable' },
      { path: 'img/fig.png', outcome: 'figure' },
      { path: 'pic.png', outcome: 'image' },
      { path: 'z/huge.pdf', outcome: 'too_large' },
    ])
  })

  it('says why the reader gave up on a PDF, for a file from the computer as for one from Google Drive', () => {
    const codes = ['pdf_timeout', 'pdf_too_complex', 'pdf_worker_failed']
    expect(importOutcomes(codes.map((reason) => ({ path: 'a.pdf', status: 'UNREADABLE', reason })), []).map((r) => r.outcome)).toEqual(codes)
  })

  it('tells a new original, a new version of an earlier original and the same bytes again apart', () => {
    expect(importOutcomes([
      { path: 'proj/new.md', status: 'STAGED', run_id: 'col_3-0000' },
      { path: 'proj/page.md', status: 'STAGED', run_id: 'col_3-0001', revision_of: 'source.ingest.col_2-0000' },
      { path: 'proj/other.md', status: 'STAGED', run_id: 'col_3-0002', same_bytes_as: 'source.ingest.col_2-0001' },
    ], [])).toEqual([
      { path: 'proj/new.md', outcome: 'added', sourceId: 'source.ingest.col_3-0000' },
      { path: 'proj/page.md', outcome: 'revised', sourceId: 'source.ingest.col_3-0001' },
      { path: 'proj/other.md', outcome: 'duplicate', sourceId: 'source.ingest.col_2-0001' },
    ])
  })

  it('a file the person had moved to Personal is not called added or already in the library', () => {
    expect(importOutcomes([
      { path: 'a.md', status: 'STAGED', run_id: 'col_4-0000', kept_personal: true },
      { path: 'b.md', status: 'STAGED', run_id: 'col_4-0001', same_bytes_as: 'source.ingest.col_3-0000', kept_personal: true },
      { path: 'c.png', status: 'IMAGE', kept_personal: true },
      { path: 'd.pdf', status: 'UNREADABLE', reason: 'pdf_no_text_layer', kept_personal: true },
    ], []).map((r) => r.outcome)).toEqual(['personal', 'personal', 'personal', 'personal'])
  })

  it('a file the person deleted since is called deleted', () => {
    expect(importOutcomes([{ path: 'a.md', status: 'STAGED', run_id: 'col_5-0000', deleted: true }], []).map((r) => r.outcome)).toEqual(['deleted'])
  })

  it('a file that is turned off says so, with the way to the one in the library', () => {
    expect(importOutcomes([
      { path: 'a.md', status: 'STAGED', run_id: 'col_5-0000', same_bytes_as: 'source.ingest.col_3-0000', off: true },
      { path: 'b.md', status: 'STAGED', run_id: 'col_5-0001', revision_of: 'source.ingest.col_3-0001', off: true },
    ], [])).toEqual([
      { path: 'a.md', outcome: 'off', sourceId: 'source.ingest.col_3-0000' },
      { path: 'b.md', outcome: 'off_revised', sourceId: 'source.ingest.col_5-0001' },
    ])
  })

  it('an image with no text, or one a vision route failed to read, says so', () => {
    expect(importOutcomes([
      { path: 'blank.png', status: 'UNREADABLE', reason: 'image_no_text' },
      { path: 'slow.png', status: 'UNREADABLE', reason: 'vision_timeout' },
      { path: 'scan.pdf', status: 'UNREADABLE', reason: 'pdf_no_text_layer' },
      { path: 'label.png', status: 'STAGED', run_id: 'col_2-0001' },
      { path: 'style.png', status: 'IMAGE', personal_context_id: 'pc-1' },
    ], [])).toEqual([
      { path: 'blank.png', outcome: 'image_no_text' },
      { path: 'slow.png', outcome: 'read_failed', code: 'vision_timeout' },
      { path: 'scan.pdf', outcome: 'scanned' },
      { path: 'label.png', outcome: 'added', sourceId: 'source.ingest.col_2-0001' },
      { path: 'style.png', outcome: 'personal' },
    ])
  })
})
