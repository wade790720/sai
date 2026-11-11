/**
 * The v8.5 library in the v8.4 workspace. Pure: runtime calls stay in runtimeApi and useLibraryData.
 *
 * The engine routes by plain strings (`shelf:<key>`, `src:<key>`, `#/library/shelf/<key>`), split on ':'
 * and '/'. So every id handed to it is a key made here, with neither character in it.
 */
import type { TFunction } from 'i18next'
import type { EssenceResult, LibrarySearchMeta } from '../../../lib/runtimeApi'
import { UNCLASSIFIED, type EvidenceLabel, type LibraryDomain, type LibrarySource, type LibraryTree } from '../../sai-home/knowledge/library/model'

export type LibraryView = 'lib' | 'shelf' | 'src' | 'intake' | 'reorg' | 'refined'

export interface LibraryRoute {
  view: LibraryView
  shelf: string | null
  source: string | null
  domain: string | null
  /** Refined document id when view is `refined`. */
  refined?: string | null
}

const STAGED_PREFIX = 'source.ingest.'

function b64(text: string): string {
  const bytes = new TextEncoder().encode(text)
  let bin = ''
  for (const byte of bytes) bin += String.fromCharCode(byte)
  return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

function unb64(text: string): string | null {
  try {
    const bin = atob(text.replace(/-/g, '+').replace(/_/g, '/'))
    return new TextDecoder('utf-8', { fatal: true }).decode(Uint8Array.from(bin, (c) => c.charCodeAt(0)))
  } catch {
    return null
  }
}

/** A shelf key is its domain and topic. The route split cannot see ':' or '/'. */
export function shelfKey(domain: string, topic: string): string {
  return `s.${b64(domain)}.${b64(topic)}`
}

export function domainKey(domain: string): string {
  return `d.${b64(domain)}`
}

/** Source ids are opaque; encodeURIComponent leaves no ':' or '/' in them. */
export function sourceKey(id: string): string {
  return encodeURIComponent(id)
}

export function sourceIdOf(key: string): string {
  try { return decodeURIComponent(key) } catch { return key }
}

type MapNodeBase = {
  id: string
  label: string
  /** Source count for a shelf topic, concept's source count otherwise. */
  n: number
}

/**
 * A library topic or a cognitive-plane concept on the star map.
 * `kind` says which. Two nodes may share `label` and still be different things.
 * A topic's id is its shelf key. A concept keeps the concept id and has no shelf.
 */
export type MapTopic =
  | (MapNodeBase & {
      kind: 'topic'
      /** Opening it shows that shelf's source list. The id is this key. */
      shelf: string
      /** Refined count shown on a shelf topic (已提煉 done/total). */
      refinedDone?: number
      refinedTotal?: number
    })
  | (MapNodeBase & { kind: 'concept'; shelf?: never })

/** One star-map domain. A shelf and a formal domain with the same name are one of these. */
export interface MapDomain {
  id: string
  label: string
  /** Library domain string when `label` is a display name. Absent when they are the same string. */
  shelfLabel?: string
  count: number
  /** `sources` counts library sources (份來源). `concepts` counts distilled concepts. */
  unit: 'sources' | 'concepts'
  concepts: MapTopic[]
}

export interface KnowledgeMapDomain {
  id: string
  label: string
  /** Library domain string when `label` is a display name. The shelf merges on this, and the visible label stays. */
  shelfLabel?: string
  /** Concept count, before the topic list is trimmed for the map. */
  count: number
  concepts: { id: string; label: string; n: number }[]
}

/** The name on the map, and the library domain string when a display name replaced it. */
export function mapDomainNames(label: string, formal?: string): { label: string; shelfLabel?: string } {
  if (formal && formal !== label) return { label, shelfLabel: formal }
  return { label }
}

/**
 * Concepts for one star-map domain.
 * A label shared with a shelf topic in that domain stays even past `limit`, so the cap cannot hide the concept beside its topic.
 * Other concepts fill the remaining slots, busiest first.
 */
export function pickConceptsForMap<T extends { label: string; sources: readonly unknown[] }>(
  concepts: readonly T[],
  shelfTopicNames: readonly string[],
  limit = 5,
): T[] {
  const names = new Set(shelfTopicNames.filter((name) => name))
  const ranked = concepts.map((concept, index) => ({ concept, index, sources: concept.sources.length }))
  ranked.sort((a, b) => b.sources - a.sources || a.index - b.index)
  const reserved = ranked.filter((row) => names.has(row.concept.label))
  const rest = ranked.filter((row) => !names.has(row.concept.label)).slice(0, Math.max(0, limit - reserved.length))
  return [...reserved, ...rest].sort((a, b) => b.sources - a.sources || a.index - b.index).map((row) => row.concept)
}

/**
 * Star-map domains from the knowledge index plus the library shelves.
 * A source is never a node. 「未分類」 is not a domain.
 * A shelf domain and a knowledge domain with the same library string stay one domain.
 * A display name keeps its label and merges through `shelfLabel`.
 * Their children stay apart: a topic is not dropped because a concept uses its label.
 */
export function mapSkeleton(knowledge: readonly KnowledgeMapDomain[], tree: LibraryTree | null): MapDomain[] {
  const out: MapDomain[] = knowledge.map((d) => ({
    id: d.id,
    label: d.label,
    ...(d.shelfLabel ? { shelfLabel: d.shelfLabel } : {}),
    count: d.count,
    unit: 'concepts',
    concepts: d.concepts.map((c): MapTopic => ({ kind: 'concept', id: c.id, label: c.label, n: c.n })),
  }))
  const byShelf = new Map<string, MapDomain>()
  for (const row of out) byShelf.set(row.shelfLabel || row.label, row)
  if (!tree) return out
  for (const domain of tree.domains) {
    if (domain.domain === UNCLASSIFIED) continue
    const topics: MapTopic[] = domain.topics.filter((t) => t.topic).map((t): MapTopic => {
      const key = shelfKey(domain.domain, t.topic)
      return {
        kind: 'topic',
        id: key,
        label: t.topic,
        n: t.count,
        shelf: key,
        refinedDone: t.refined?.done ?? 0,
        refinedTotal: t.refined?.total ?? t.count,
      }
    })
    const existing = byShelf.get(domain.domain)
    if (existing) {
      existing.count = domain.count
      existing.unit = 'sources'
      existing.concepts = [...topics, ...existing.concepts]
      continue
    }
    const row: MapDomain = {
      id: domainKey(domain.domain),
      label: domain.domain,
      count: domain.count,
      unit: 'sources',
      concepts: topics,
    }
    out.push(row)
    byShelf.set(domain.domain, row)
  }
  return out
}

/** Changes when a shelf is added, renamed, or moved. The map restarts on a new value. */
export function shelfSignature(tree: LibraryTree | null): string {
  if (!tree) return ''
  return tree.domains.map((d) => `${d.domain}\u0000${d.count}\u0000${d.topics.map((t) => `${t.topic}\u0000${t.count}`).join('\u0001')}`).join('\u0002')
}

/** The staging run behind a source, for activation and growth; null for a source that has none. */
export function stagedRunId(id: string): string | null {
  return id.startsWith(STAGED_PREFIX) && id.length > STAGED_PREFIX.length ? id.slice(STAGED_PREFIX.length) : null
}

export interface Shelf {
  key: string
  domain: string
  /** '' for sources directly under the domain. */
  topic: string
  count: number
}

/** The shelf a key names, in today's tree. */
export function findShelf(tree: LibraryTree | null, key: string | null): Shelf | null {
  if (!tree || !key) return null
  for (const d of tree.domains) {
    for (const t of d.topics) {
      if (shelfKey(d.domain, t.topic) === key) return { key, domain: d.domain, topic: t.topic, count: t.count }
    }
  }
  if (key.startsWith('s.')) {
    const [, d, t] = key.split('.')
    const domain = unb64(d ?? '')
    const topic = unb64(t ?? '')
    if (domain !== null && topic !== null) return { key, domain, topic, count: 0 }
  }
  return null
}

export function shelfOfSource(tree: LibraryTree | null, source: { domain: string | null; topic: string | null }): Shelf | null {
  if (!tree || !source.domain) return null
  const d = tree.domains.find((x) => x.domain === source.domain)
  const t = d?.topics.find((x) => x.topic === (source.topic ?? ''))
  if (!d || !t) return null
  return { key: shelfKey(d.domain, t.topic), domain: d.domain, topic: t.topic, count: t.count }
}

/** One thin line per source on a shelf row: taller = cited more often, dashed = not activated. */
export interface Spine { h: number; active: boolean }

export const MAX_SPINES = 16

export function spines(sources: readonly Pick<LibrarySource, 'citation_count' | 'active'>[]): Spine[] {
  return sources.slice(0, MAX_SPINES).map((s) => ({ h: Math.round(6 + Math.min(16, Math.max(0, s.citation_count) * 1.2)), active: s.active }))
}

export interface ShelfRow extends Shelf {
  spines: Spine[]
}

export interface DomainRow {
  key: string
  domain: string
  count: number
  shelves: ShelfRow[]
  direct: { id: string; title: string }[]
}

/** The shelves in the order the library already has, each with its spines. */
export function catalog(tree: LibraryTree, sources: readonly LibrarySource[]): DomainRow[] {
  const on = new Map<string, LibrarySource[]>()
  for (const s of sources) {
    const k = `${s.domain}\u0000${s.topic}`
    const list = on.get(k)
    if (list) list.push(s)
    else on.set(k, [s])
  }
  return tree.domains.map((d: LibraryDomain) => ({
    key: domainKey(d.domain),
    domain: d.domain,
    count: d.count,
    shelves: d.topics.map((t) => ({
        key: shelfKey(d.domain, t.topic),
        domain: d.domain,
        topic: t.topic,
        count: t.count,
        spines: spines(on.get(`${d.domain}\u0000${t.topic}`) ?? []),
      })),
    direct: (d.direct_sources ?? []).map((x) => ({ id: x.id, title: x.title })),
  }))
}

export function totals(tree: LibraryTree, sources: readonly LibrarySource[]) {
  return {
    sources: sources.length,
    domains: tree.domains.length,
    shelves: tree.domains.reduce((n, d) => n + d.topics.length, 0),
    cited: sources.reduce((n, s) => n + Math.max(0, s.citation_count || 0), 0),
  }
}

export function recent(sources: readonly LibrarySource[], n = 6): LibrarySource[] {
  return [...sources].filter((s) => s.imported_at).sort((a, b) => (b.imported_at ?? '').localeCompare(a.imported_at ?? '')).slice(0, n)
}

export function onShelf(sources: readonly LibrarySource[], shelf: Pick<Shelf, 'domain' | 'topic'>): LibrarySource[] {
  return sources.filter((s) => s.domain === shelf.domain && s.topic === shelf.topic)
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

/** 「需要你」: what waits for the Owner in the library, and only that. */
export function needs(input: {
  staged: number
  proposals: number
  essences: { shelf: Pick<Shelf, 'key' | 'topic'>; essence: EssenceResult | null }[]
}, t: TFunction): Need[] {
  const out: Need[] = []
  if (input.staged > 0) out.push({ tone: 'attn', text: t('library.need.staged', { count: input.staged }), go: 'doc:intake' })
  if (input.proposals > 0) out.push({ tone: 'attn', text: t('library.need.proposals', { count: input.proposals }), go: 'doc:reorg' })
  // A saved essence is keyed by topic name, so two shelves with one name share it: list it once, on the first shelf.
  const once = new Map<string, (typeof input.essences)[number]>()
  for (const row of input.essences) if (!once.has(row.shelf.topic)) once.set(row.shelf.topic, row)
  for (const { shelf, essence } of once.values()) {
    const n = (essence?.conflicts ?? []).filter((c) => c.status === 'CONFLICTED').length
    if (n > 0) out.push({ tone: 'red', text: t('library.need.conflicts', { topic: shelf.topic, count: n }), go: `shelf:${shelf.key}` })
  }
  for (const { shelf, essence } of once.values()) {
    if (essenceState(essence) === 'stale') out.push({ tone: 'pen', text: t('library.need.stale', { topic: shelf.topic }), go: `shelf:${shelf.key}` })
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

/** Breadcrumb steps after 「圖書館」. */
export function crumbs(route: LibraryRoute, ctx: {
  tree: LibraryTree | null
  source: (id: string) => { title: string; domain: string | null; topic: string | null } | undefined
}, t: TFunction): { label: string; route: string }[] {
  if (route.view === 'intake') return [{ label: t('library.crumb.intake'), route: 'doc:intake' }]
  if (route.view === 'reorg') return [{ label: t('library.crumb.reorg'), route: 'doc:reorg' }]
  if (route.view === 'shelf') {
    const shelf = findShelf(ctx.tree, route.shelf)
    return [{ label: shelf ? (shelf.topic || shelf.domain) : t('library.crumb.shelf'), route: `shelf:${route.shelf ?? ''}` }]
  }
  if (route.view === 'src' && route.source) {
    const found = ctx.source(sourceIdOf(route.source))
    const shelf = found ? shelfOfSource(ctx.tree, found) : null
    return [
      ...(shelf ? [{ label: shelf.topic || shelf.domain, route: `shelf:${shelf.key}` }] : []),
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
