/**
 * The Library in the v8.4 workspace. Pure: runtime calls stay in runtimeApi and useLibraryData.
 *
 * The engine routes by plain strings (`shelf:<key>`, `src:<key>`, `#/library/shelf/<key>`), split on ':'
 * and '/'. So every id handed to it goes through routeKey. The engine's `shelf` route is the region page.
 */
import type { TFunction } from 'i18next'
import type { EssenceResult, LibrarySearchMeta } from '../../../lib/runtimeApi'
import type { EvidenceLabel, LibraryGroup, LibrarySource, LibraryTree, RegionRef, SourcePlace } from '../../sai-home/knowledge/library/model'

export type LibraryView = 'lib' | 'shelf' | 'src' | 'intake' | 'reorg' | 'refined'

export interface LibraryRoute {
  view: LibraryView
  /** Region page key (routeKey of a region id, or UNPLACED_KEY). */
  shelf: string | null
  source: string | null
  /** Region key to scroll to on the Library home (from the star map). */
  domain: string | null
  /** Refined document id when view is `refined`. */
  refined?: string | null
}

const STAGED_PREFIX = 'source.ingest.'

/** The 未歸屬 page key. A region id starts with `dom_`, so no region has this key. */
export const UNPLACED_KEY = 'unplaced'

/** Ids are opaque; encodeURIComponent leaves no ':' or '/' in them. */
export function routeKey(id: string): string {
  return encodeURIComponent(id)
}

export function routeId(key: string): string {
  try { return decodeURIComponent(key) } catch { return key }
}

export interface MapTopic {
  kind: 'concept'
  id: string
  label: string
  /** The concept's source count. */
  n: number
}

/** One star-map domain: a region. */
export interface MapDomain {
  id: string
  label: string
  count: number
  /** `sources` counts Library sources (份來源). `concepts` counts distilled concepts. */
  unit: 'sources' | 'concepts'
  concepts: MapTopic[]
}

export interface KnowledgeMapDomain {
  id: string
  label: string
  /** Concept count, before the concept list is trimmed for the map. */
  count: number
  concepts: { id: string; label: string; n: number }[]
}

/** The busiest concepts of one star-map domain, in their order on a tie. */
export function pickConceptsForMap<T extends { sources: readonly unknown[] }>(concepts: readonly T[], limit = 5): T[] {
  return concepts.map((concept, index) => ({ concept, index }))
    .sort((a, b) => b.concept.sources.length - a.concept.sources.length || a.index - b.index)
    .slice(0, Math.max(0, limit))
    .map((row) => row.concept)
}

/**
 * Star-map domains from the knowledge index plus the Library's regions, joined by region id.
 * A region with sources shows its source count. A region the index lacks still shows. 未歸屬 is not a domain.
 */
export function mapSkeleton(knowledge: readonly KnowledgeMapDomain[], tree: LibraryTree | null): MapDomain[] {
  const out: MapDomain[] = knowledge.map((d) => ({
    id: d.id,
    label: d.label,
    count: d.count,
    unit: 'concepts',
    concepts: d.concepts.map((c): MapTopic => ({ kind: 'concept', id: c.id, label: c.label, n: c.n })),
  }))
  const byId = new Map(out.map((row) => [row.id, row]))
  for (const group of tree?.regions ?? []) {
    if (group.count <= 0) continue
    const row = byId.get(group.region.id)
    if (row) Object.assign(row, { count: group.count, unit: 'sources' })
    else out.push({ id: group.region.id, label: group.region.name, count: group.count, unit: 'sources', concepts: [] })
  }
  return out
}

/** Changes when a region is added or renamed, or a source moves. The map restarts on a new value. */
export function regionSignature(tree: LibraryTree | null): string {
  if (!tree) return ''
  return [...tree.regions.map((g) => `${g.region.id}\u0000${g.region.name}\u0000${g.count}`), `\u0001${tree.unplaced.count}`].join('\u0002')
}

/** The staging run behind a source, for activation and growth; null for a source that has none. */
export function stagedRunId(id: string): string | null {
  return id.startsWith(STAGED_PREFIX) && id.length > STAGED_PREFIX.length ? id.slice(STAGED_PREFIX.length) : null
}

/** One Library page: a region, or 未歸屬 (region null). */
export interface Place {
  key: string
  region: RegionRef | null
  group: LibraryGroup
}

/** The place a page key names in today's tree; null when it is not there (a region rejected since). */
export function findPlace(tree: LibraryTree | null, key: string | null): Place | null {
  if (!tree || !key) return null
  if (key === UNPLACED_KEY) return { key, region: null, group: tree.unplaced }
  const group = tree.regions.find((g) => routeKey(g.region.id) === key)
  return group ? { key, region: group.region, group } : null
}

/** The place of a source: its primary region, else 未歸屬. */
export function placeOf(tree: LibraryTree | null, source: Pick<SourcePlace, 'primary_region'>): Place | null {
  return findPlace(tree, source.primary_region ? routeKey(source.primary_region.id) : UNPLACED_KEY)
}

/** The sources of one place, in arrival order. With `known`, 未歸屬 also takes a source whose region is not among them. */
export function inPlace<T extends Pick<SourcePlace, 'primary_region'>>(sources: readonly T[], region: RegionRef | null, known?: ReadonlySet<string>): T[] {
  if (region) return sources.filter((s) => s.primary_region?.id === region.id)
  return sources.filter((s) => !s.primary_region || (known !== undefined && !known.has(s.primary_region.id)))
}

/** Sources by 來源資料夾, so an imported folder still reads as one. Folders in name order; no folder last. */
export function byFolder<T extends Pick<SourcePlace, 'source_folder'>>(sources: readonly T[]): { folder: string; sources: T[] }[] {
  const groups = new Map<string, T[]>()
  for (const s of sources) {
    const list = groups.get(s.source_folder)
    if (list) list.push(s)
    else groups.set(s.source_folder, [s])
  }
  return [...groups].sort(([a], [b]) => (a ? b ? a.localeCompare(b) : -1 : b ? 1 : 0)).map(([folder, list]) => ({ folder, sources: list }))
}

export function totals(tree: LibraryTree, sources: readonly LibrarySource[]) {
  return {
    sources: sources.length,
    regions: tree.regions.length,
    // What 未歸屬 lists: no primary region, or one the tree no longer has.
    unplaced: inPlace(sources, null, new Set(tree.regions.map((g) => g.region.id))).length,
    cited: sources.reduce((n, s) => n + Math.max(0, s.citation_count || 0), 0),
  }
}

export function recent(sources: readonly LibrarySource[], n = 6): LibrarySource[] {
  return [...sources].filter((s) => s.imported_at).sort((a, b) => (b.imported_at ?? '').localeCompare(a.imported_at ?? '')).slice(0, n)
}

/** 「11/5」 from an ISO day; '' when there is none. */
export function monthDay(iso: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? '')
  return m ? `${Number(m[2])}/${Number(m[3])}` : ''
}

export type EssenceState = 'none' | 'stale' | 'conflict' | 'ok'

export function essenceState(e: EssenceResult | null | undefined): EssenceState {
  if (!e || !e.logic?.length) return 'none'
  if (e.stale) return 'stale'
  if ((e.conflicts ?? []).some((c) => c.status === 'CONFLICTED')) return 'conflict'
  return 'ok'
}

/** Same numbers as sai/runtime/essence.py call_ceiling: 8 per batch, 3 calls per batch, 30 per run. */
export function essenceCallCeiling(count: number): number {
  const n = Math.max(0, Math.floor(count) || 0)
  if (n <= 0) return 0
  const batches = Math.ceil(n / 8)
  return Math.min(30, batches * 3)
}

export const ESSENCE_TAG: Record<EssenceState, [string, string]> = {
  none: ['library.ess.tag.none', 'none'],
  stale: ['library.ess.tag.stale', 'stale'],
  conflict: ['library.ess.tag.conflict', 'conf'],
  ok: ['library.ess.tag.ok', 'ok'],
}

export const EVIDENCE: Record<EvidenceLabel, { labelKey: string; tone: 'ok' | 'pen' | 'no'; hintKey: string }> = {
  SUPPORTED: { labelKey: 'library.evidence.SUPPORTED', tone: 'ok', hintKey: 'library.evidence.hintSUPPORTED' },
  INFERRED: { labelKey: 'library.evidence.INFERRED', tone: 'pen', hintKey: 'library.ess.hintInferred' },
  INSUFFICIENT: { labelKey: 'library.evidence.INSUFFICIENT', tone: 'no', hintKey: 'library.ess.hintInsufficient' },
}

export type NeedTone = 'attn' | 'red' | 'pen'
export interface Need { tone: NeedTone; text: string; go: string }

/** 「需要你」: what waits for the Owner in the Library, and only that. */
export function needs(input: {
  staged: number
  proposals: number
  essences: { place: { key: string; name: string }; essence: EssenceResult | null }[]
}, t: TFunction): Need[] {
  const out: Need[] = []
  if (input.staged > 0) out.push({ tone: 'attn', text: t('library.need.staged', { count: input.staged }), go: 'doc:intake' })
  if (input.proposals > 0) out.push({ tone: 'attn', text: t('library.need.proposals', { count: input.proposals }), go: 'doc:reorg' })
  // A saved essence is keyed by name, so two regions with one name share it: list it once, on the first region.
  const once = new Map<string, (typeof input.essences)[number]>()
  for (const row of input.essences) if (!once.has(row.place.name)) once.set(row.place.name, row)
  for (const { place, essence } of once.values()) {
    const n = (essence?.conflicts ?? []).filter((c) => c.status === 'CONFLICTED').length
    if (n > 0) out.push({ tone: 'red', text: t('library.need.conflicts', { name: place.name, count: n }), go: `shelf:${place.key}` })
  }
  for (const { place, essence } of once.values()) {
    if (essenceState(essence) === 'stale') out.push({ tone: 'pen', text: t('library.need.stale', { name: place.name }), go: `shelf:${place.key}` })
  }
  return out
}

/** 「找到 3 份 · 已用同義詞擴展搜尋：Workspace → 工作區」 */
export function searchLine(found: number, meta: LibrarySearchMeta | null, t: TFunction): string {
  const head = t('library.searchLine.found', { count: found })
  if (!meta || (meta.fallback !== 'query_rewrite' && meta.fallback !== 'token_match')) return head
  const extra = meta.terms.filter((term) => term && term !== meta.q)
  return extra.length ? `${head} · ${t('library.searchLine.widenedWith', { q: meta.q, terms: extra.join(t('library.listSep')) })}` : `${head} · ${t('library.searchLine.widened')}`
}

/** Breadcrumb steps after 「檔案庫」. */
export function crumbs(route: LibraryRoute, ctx: {
  tree: LibraryTree | null
  source: (id: string) => ({ title: string } & Pick<SourcePlace, 'primary_region'>) | undefined
}, t: TFunction): { label: string; route: string }[] {
  const name = (place: Place) => place.region?.name ?? t('library.unplaced')
  if (route.view === 'intake') return [{ label: t('library.crumb.intake'), route: 'doc:intake' }]
  if (route.view === 'reorg') return [{ label: t('library.crumb.reorg'), route: 'doc:reorg' }]
  if (route.view === 'shelf') {
    const place = findPlace(ctx.tree, route.shelf)
    return [{ label: place ? name(place) : t('library.crumb.region'), route: `shelf:${route.shelf ?? ''}` }]
  }
  if (route.view === 'src' && route.source) {
    const found = ctx.source(routeId(route.source))
    const place = found ? placeOf(ctx.tree, found) : null
    return [
      ...(place ? [{ label: name(place), route: `shelf:${place.key}` }] : []),
      { label: found?.title ?? t('library.crumb.source'), route: `src:${route.source}` },
    ]
  }
  if (route.view === 'refined' && route.refined) {
    return [{ label: t('library.crumb.refined'), route: `refined:${route.refined}` }]
  }
  return []
}

/** Source keys (its id and, for an upload, its folder key) to the library source id. */
export function refIndex(sources: readonly Pick<LibrarySource, 'id' | 'refs'>[]): Map<string, string> {
  const out = new Map<string, string>()
  for (const s of sources) {
    out.set(s.id, s.id)
    for (const ref of s.refs ?? []) if (!out.has(ref)) out.set(ref, s.id)
  }
  return out
}
