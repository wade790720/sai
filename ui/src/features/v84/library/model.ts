import type { TFunction } from 'i18next'
import type { EssenceResult, LibrarySearchMeta } from '../../../lib/runtimeApi'
import type { EvidenceLabel, LibraryGroup, LibraryPage, LibrarySource, LibraryTree, RegionRef, SourcePlace } from '../../sai-home/knowledge/library/model'
import { UNPLACED } from '../../sai-home/knowledge/model'
import type { CollectionItem } from '../../sai-home/collection/model'
import type { DriveRow } from '../../sai-home/collection/useCollectionImport'

export type LibraryView = 'lib' | 'shelf' | 'src' | 'reorg' | 'refined'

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

/** Whether Sai still works on this source: the page asks again until it ends. */
export const isWorking = (page: LibraryPage | null) =>
  Boolean(page?.active && page.auto_growth && Object.values(page.auto_growth).some((s) => s.state === 'pending'))

/** Ids are opaque; encodeURIComponent leaves no ':' or '/' in them. */
export function routeKey(id: string): string {
  return encodeURIComponent(id)
}

/** The id in a page key. A source key may name a quoted passage after a `?`, which is not part of the id. */
export function routeId(key: string): string {
  const id = key.split('?')[0]
  try { return decodeURIComponent(id) } catch { return id }
}

/** The page of a source, opened at one stored segment when it is given. */
export function sourceRoute(id: string, segmentId?: string | null): string {
  return `src:${routeKey(id)}${segmentId ? `?${routeKey(segmentId)}` : ''}`
}

export function routeSegment(key: string): string | null {
  const segment = key.split('?')[1]
  return segment ? routeId(segment) : null
}

/** A node inside a star-map region: a concept, or a refined document (筆記) of a source whose primary region it is. */
export type MapNode =
  | { kind: 'concept'; id: string; label: string; /** The concept's source count. */ n: number; /** The other regions it is placed in. */ alsoIn: string[]; /** This copy is in its home region. */ home?: boolean }
  | { kind: 'refined'; id: string; label: string; stale: boolean }

/** One star-map region (a `DomainCandidate`), or the 未歸屬 group. */
export interface MapDomain {
  id: string
  label: string
  /** Concepts placed in this region. */
  count: number
  /** The Library's sources here, as its region group counts them; null until the Library answers. */
  sources: number | null
  /** Of those, the sources with no valid refined document. */
  toRefine: number | null
  /** The Library page of this region: routeKey of its id, or UNPLACED_KEY. */
  libraryKey: string
  unplaced: boolean
  concepts: MapNode[]
  /** The region's other concepts: not drawn, listed in its side panel. */
  more: Extract<MapNode, { kind: 'concept' }>[]
}

export interface KnowledgeMapDomain {
  id: string
  label: string
  /** The knowledge index's 未歸屬 group: concepts with no placement. */
  unplaced?: boolean
  /** Concept count, before the concept list is trimmed for the map. */
  count: number
  concepts: { id: string; label: string; n: number; alsoIn: string[]; home?: boolean }[]
  /** The concepts past the ones drawn, in the same order. */
  more?: { id: string; label: string; n: number; alsoIn: string[]; home?: boolean }[]
}

export const REFINED_PER_REGION = 4

/** The concepts drawn for one region: highest `rank` first (2 ends a cross-region link, 1 any link), then the busiest, then their order. */
export function pickConceptsForMap<T extends { id: string; sources: readonly unknown[] }>(concepts: readonly T[], limit = 5, rank: ReadonlyMap<string, number> = new Map()): T[] {
  const r = (c: T) => rank.get(c.id) ?? 0
  return concepts.map((concept, index) => ({ concept, index }))
    .sort((a, b) => r(b.concept) - r(a.concept) || b.concept.sources.length - a.concept.sources.length || a.index - b.index)
    .slice(0, Math.max(0, limit))
    .map((row) => row.concept)
}

type MapSource = Pick<LibrarySource, 'id' | 'title' | 'refined'> & Pick<SourcePlace, 'primary_region'>

/**
 * Star-map regions: the regions of the knowledge index and of the Library, joined by region id, then 未歸屬.
 * Counts come from the Library's region groups, so the map and the Library agree. A refined document sits in its
 * source's primary region, else in 未歸屬. 未歸屬 shows only when something is in it.
 */
export function mapSkeleton(knowledge: readonly KnowledgeMapDomain[], tree: LibraryTree | null, sources: readonly MapSource[] | null, unplacedLabel: string): MapDomain[] {
  const loose = knowledge.find((d) => d.unplaced)
  const row = (id: string, label: string, unplaced: boolean, d?: KnowledgeMapDomain): MapDomain => ({
    id, label, unplaced, count: d?.count ?? 0, sources: null, toRefine: null,
    libraryKey: unplaced ? UNPLACED_KEY : routeKey(id),
    concepts: (d?.concepts ?? []).map((c): MapNode => ({ kind: 'concept', ...c })),
    more: (d?.more ?? []).map((c) => ({ kind: 'concept' as const, ...c })),
  })
  const out = knowledge.filter((d) => !d.unplaced).map((d) => row(d.id, d.label, false, d))
  const byId = new Map(out.map((r) => [r.id, r]))
  for (const g of tree?.regions ?? []) {
    if (byId.has(g.region.id)) continue
    const r = row(g.region.id, g.region.name, false)
    out.push(r)
    byId.set(r.id, r)
  }
  const rest = row(loose?.id ?? UNPLACED, unplacedLabel, true, loose)
  const groupOf = (r: MapDomain): LibraryGroup | undefined => r.unplaced ? tree?.unplaced : tree?.regions.find((g) => g.region.id === r.id)
  for (const r of [...out, rest]) {
    const g = groupOf(r)
    if (g) Object.assign(r, { sources: g.count, toRefine: Math.max(0, g.refined.total - g.refined.done) })
  }
  const refined = new Map<MapDomain, MapNode[]>()
  for (const s of sources ?? []) {
    if (!s.refined) continue
    const r = (s.primary_region && byId.get(s.primary_region.id)) || rest
    refined.set(r, [...(refined.get(r) ?? []), { kind: 'refined', id: s.refined.id, label: s.title, stale: s.refined.stale }])
  }
  for (const [r, nodes] of refined) r.concepts.push(...nodes.slice(-REFINED_PER_REGION))
  if (rest.concepts.length || rest.count || rest.sources) out.push(rest)
  return out
}

/** Changes when a region is added or renamed, a source moves, or a refined document is made, deleted or goes stale. The map restarts on a new value. */
export function regionSignature(tree: LibraryTree | null, sources?: readonly LibrarySource[] | null): string {
  if (!tree) return ''
  const sig = (g: LibraryGroup) => `${g.count}\u0000${g.refined.done}/${g.refined.total}`
  const drafts = (sources ?? []).flatMap((s) => s.refined ? [`${s.refined.id}\u0000${s.refined.stale ? 1 : 0}`] : [])
  return [...tree.regions.map((g) => `${g.region.id}\u0000${g.region.name}\u0000${sig(g)}`), `\u0001${sig(tree.unplaced)}`, ...drafts].join('\u0002')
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

export function essenceCallCeiling(count: number): number {
  const n = Math.max(0, Math.floor(count) || 0)
  if (n <= 0) return 0
  const batches = Math.ceil(n / 8)
  // More than one batch adds the call that joins their summaries (sai/runtime/essence.py call_ceiling).
  return Math.min(30, batches * 3 + (batches > 1 ? 1 : 0))
}

export const ESSENCE_TAG: Record<EssenceState, [string, string]> = {
  none: ['', 'none'],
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
/** `essenceOf`: the link opens that region's page at its essence. */
export interface Need { tone: NeedTone; text: string; go: string; action: string; essenceOf?: string }

/** 「需要你」: what waits for the Owner in the Library, and only that. */
export function needs(input: {
  essences: { place: { key: string; name: string }; essence: EssenceResult | null }[]
}, t: TFunction): Need[] {
  const out: Need[] = []
  for (const { place, essence } of input.essences) {
    const n = (essence?.conflicts ?? []).filter((c) => c.status === 'CONFLICTED').length
    if (n > 0) out.push({ tone: 'red', text: t('library.need.conflicts', { name: place.name, count: n }), go: `shelf:${place.key}`, action: t('library.need.act.conflicts'), essenceOf: place.key })
  }
  for (const { place, essence } of input.essences) {
    if (essenceState(essence) === 'stale') out.push({ tone: 'pen', text: t('library.need.stale', { name: place.name }), go: `shelf:${place.key}`, action: t('library.need.act.stale'), essenceOf: place.key })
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

/** The source of a refined document's address; one kept as its original has no note, only an old address. */
const refinedOf = <S extends Pick<LibrarySource, 'refined' | 'original_only'>>(sources: readonly S[] | null, id: string) =>
  sources?.find((s) => (s.refined ?? s.original_only)?.id === id)

/** Breadcrumb steps after 「檔案庫」. */
export function crumbs(route: LibraryRoute, ctx: {
  tree: LibraryTree | null
  sources: readonly Pick<LibrarySource, 'title' | 'refined' | 'original_only'>[] | null
  source: (id: string) => ({ title: string } & Pick<SourcePlace, 'primary_region'>) | undefined
}, t: TFunction): { label: string; route: string }[] {
  const name = (place: Place) => place.region?.name ?? t('library.unplaced')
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
    const kept = refinedOf(ctx.sources, route.refined)
    return [{ label: kept?.original_only ? kept.title : t('library.crumb.refined'), route: `refined:${route.refined}` }]
  }
  return []
}

type AroundSource = Pick<LibrarySource, 'id' | 'refined' | 'original_only'> & Pick<SourcePlace, 'primary_region' | 'source_folder'>

/**
 * What − and + need from the Library for one page, all as route keys: the region page a source or refined document
 * sits in, a region page's first source as the page lists it, a source's refined document and a refined document's
 * source. The address of a source kept as its original stands for that source, so it has no other. Null while unknown.
 * `ready` is false until the Library has loaded, so − can wait instead of skipping a level. A failed load counts as
 * ready with nothing known, so − falls back to the star map instead of waiting forever.
 */
export function around(route: LibraryRoute, ctx: { tree: LibraryTree | null; sources: readonly AroundSource[] | null; failed?: boolean }): { shelf: string | null; first: string | null; refined: string | null; source: string | null; ready: boolean } {
  const { tree, sources } = ctx
  const out = { shelf: null as string | null, first: null as string | null, refined: null as string | null, source: null as string | null, ready: !!ctx.failed || (!!tree && !!sources) }
  if (!tree || !sources) return out
  const home = (s: AroundSource) => (placeOf(tree, s) ?? findPlace(tree, UNPLACED_KEY))?.key ?? null
  if (route.view === 'shelf') {
    const place = findPlace(tree, route.shelf)
    if (!place) return out
    const list = inPlace(sources, place.region, new Set(tree.regions.map((g) => g.region.id)))
    const first = place.region ? list[0] : byFolder(list)[0]?.sources[0]
    return { ...out, shelf: place.key, first: first ? routeKey(first.id) : null }
  }
  if (route.view === 'src' && route.source) {
    const s = sources.find((x) => x.id === routeId(route.source ?? ''))
    return s ? { ...out, shelf: home(s), refined: s.refined?.id ?? null } : out
  }
  if (route.view === 'refined' && route.refined) {
    const s = refinedOf(sources, route.refined)
    return s ? { ...out, shelf: home(s), refined: route.refined, source: s.original_only ? null : routeKey(s.id) } : out
  }
  return out
}

/** A region, source or refined document page whose subject a loaded Library no longer has. */
export function gone(route: LibraryRoute, ctx: { tree: LibraryTree | null; sources: readonly AroundSource[] | null }): boolean {
  return !!ctx.tree && !!ctx.sources && ['shelf', 'src', 'refined'].includes(route.view) && around(route, ctx).shelf === null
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

/** Why the PDF reader gave up: its time limit, its memory limit, or the reader itself. Each has its own sentence. */
const PDF_STOPPED = ['pdf_timeout', 'pdf_too_complex', 'pdf_worker_failed'] as const
const RETRY_RENDER: ReadonlySet<string> = new Set(['pdf_render_timeout', 'pdf_render_failed'])

export type ImportOutcome = 'added' | 'revised' | 'duplicate' | 'off' | 'off_older' | 'off_revised' | 'off_same' | 'deleted' | 'drive_gone' | 'drive_trashed' | 'drive_no_access' | 'drive_unsupported' | 'drive_failed' | 'drive_certificate' | 'figure' | 'personal' | 'image' | 'image_no_text' | 'image_over_cap'
  | 'scanned' | 'scan_no_text' | 'scan_over_cap' | 'read_failed' | 'renderer_missing' | 'too_large' | 'unsupported'
  | 'unreadable' | 'pdf_timeout' | 'pdf_too_complex' | 'pdf_worker_failed' | 'offline' | 'busy' | 'failed'

export type ImportRow = { path: string; outcome: ImportOutcome; code?: string; maxMb?: number; sourceId?: string }

/**
 * What one 「匯入檔案」 batch did, one row per file. Upload failures come first; then each inventoried
 * file. Same bytes as an earlier import is a hidden copy, so it is shown as already in the library, with the id of the one there. A path imported
 * before with other bytes is 'revised': a new version of that original, not another original.
 * An image a page uses is saved with that page. One confirmed as a personal reference is 'personal', and
 * so is a file whose bytes the person had moved to Personal before. A file the person turned off is 'off', or 'off_revised' when this import saved
 * a new version of it, 'off_same' when only another file with its content keeps that version out, or 'off_older' when it holds an older
 * version of a file whose newest version is in use. Any other
 * image is an original once a vision route read its text; until then it is 'image', and one with no text is
 * 'image_no_text'. A PDF with no text layer is 'scanned' until its pages are read the same way, and 'scan_no_text'
 * when no page had text. More text than one reading returns is 'image_over_cap' or 'scan_over_cap'. A failed reading,
 * or a page render that failed or timed out, is 'read_failed' with its code and can be read again. No text, too much
 * text and a missing page renderer are final.
 */
export function importOutcomes(
  items: readonly Pick<
    CollectionItem, 'path' | 'original_path' | 'status' | 'same_bytes_as' | 'revision_of' | 'reason' | 'run_id' | 'personal_context_id'
    | 'kept_personal' | 'deleted' | 'off' | 'newest' | 'same_as_off'
  >[],
  failedUploads: readonly { path: string; code: string }[],
): ImportRow[] {
  const failed = failedUploads.map(({ path, code }) => (
    code === 'file_too_large' ? { path, outcome: 'too_large' as const }
      : code === 'network' ? { path, outcome: 'offline' as const }
        : code === 'collection_busy' ? { path, outcome: 'busy' as const }
          : { path, outcome: 'failed' as const, code }))
  const outcome = (i: (typeof items)[number]): ImportOutcome => {
    if (i.kept_personal) return 'personal'
    if (i.deleted) return 'deleted'
    if (i.off && i.newest) return 'off_older'
    if (i.off) return !i.revision_of || i.same_bytes_as ? 'off' : i.same_as_off ? 'off_same' : 'off_revised'
    if (i.status === 'STAGED') return i.same_bytes_as ? 'duplicate' : i.revision_of ? 'revised' : 'added'
    if (i.status === 'FIGURE') return 'figure'
    if (i.personal_context_id) return 'personal'
    if (i.status === 'IMAGE' || i.reason === 'image_not_knowledge') return 'image'
    const pdf = i.path.toLowerCase().endsWith('.pdf')
    if (i.reason === 'image_no_text') return pdf ? 'scan_no_text' : 'image_no_text'
    if (i.reason === 'vision_output_truncated') return pdf ? 'scan_over_cap' : 'image_over_cap'
    if (i.reason === 'pdf_no_text_layer') return 'scanned'
    if (i.reason === 'pdf_renderer_unavailable') return 'renderer_missing'
    if (i.reason?.startsWith('vision_') || RETRY_RENDER.has(i.reason ?? '')) return 'read_failed'
    if (i.reason === 'file_too_large') return 'too_large'
    return PDF_STOPPED.find((code) => code === i.reason) ?? (i.status === 'UNREADABLE' ? 'unreadable' : 'unsupported')
  }
  return [...failed, ...items.map((i) => {
    const o = outcome(i)
    return {
      path: i.original_path || i.path, outcome: o,
      ...(o === 'read_failed' ? { code: i.reason } : {}),
      ...((o === 'added' || o === 'revised' || o === 'off_revised' || o === 'off_same' || o === 'off_older') && i.run_id ? { sourceId: `source.ingest.${i.run_id}` } : {}),
      ...(o === 'duplicate' ? { sourceId: i.same_bytes_as } : {}),
      ...(o === 'off' ? { sourceId: i.same_bytes_as ?? `source.ingest.${i.run_id}` } : {}),
    }
  })]
}

const DRIVE_REFUSED: Readonly<Record<string, ImportOutcome>> = {
  too_large: 'too_large', network: 'offline', not_connected: 'drive_gone', unauthorized: 'drive_gone', collection_busy: 'busy',
  pdf_encrypted: 'unreadable', pdf_unreadable: 'unreadable', pdf_no_text: 'unreadable', empty: 'unreadable',
  trashed: 'drive_trashed', not_found: 'drive_no_access', forbidden: 'drive_no_access', bad_file_id: 'drive_no_access',
  unsupported_type: 'drive_unsupported', certificate_file: 'drive_certificate',
  ...Object.fromEntries(PDF_STOPPED.map((code) => [code, code])),
}

/** The same rows for files picked in Google Drive. One the person turned off, deleted or called Personal stays that way;
 * 'off_revised' says that this pick saved a new version of one that is off, and 'off_same' that the new version is out
 * because another file with its content is off. */
export function driveOutcomes(rows: readonly DriveRow[]): ImportRow[] {
  return rows.map(({ name: path, result, code = '' }) => {
    if (!result) {
      const outcome = DRIVE_REFUSED[code] ?? 'drive_failed'
      return { path, outcome, ...(outcome === 'too_large' ? { maxMb: 10 } : {}) }
    }
    const { state } = result
    if (state === 'deleted' || state === 'personal') return { path, outcome: state }
    if (state === 'staged') return { path, outcome: 'drive_failed' }
    const revised = result.status !== 'UNCHANGED' && Boolean(result.revision_of)
    const off = !revised ? 'off' : result.same_as_off ? 'off_same' : 'off_revised'
    return { path, outcome: state === 'off' ? off : result.activated ? 'added' : 'duplicate', sourceId: `source.ingest.${result.run_id}` }
  })
}

export const kindLabel = (t: TFunction, kind: string | null) =>
  t(kind ? `library.kind.${kind}` : 'library.kind.FILE', { defaultValue: t('library.kind.FILE') })

export const placeName = (t: TFunction, place: Pick<Place, 'region'>) => place.region?.name ?? t('library.unplaced')

export const regionsOf = (tree: LibraryTree) => tree.regions.map((g) => g.region)

/** The summary as plain text, for a diff or one line: the marks gone, paragraphs kept. */
export function plainEssence(text: string): string {
  return text.replace(/\*\*(.+?)\*\*/g, '$1')
}
