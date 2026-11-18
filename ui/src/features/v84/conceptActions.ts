import type { Excerpt } from '../../lib/runtimeApi'
import type { KnowledgeIndex } from '../sai-home/knowledge/model'

/** The 區域 a concept is placed in, each with the placements a 移出 detaches (one concept can have two rows in one 區域). 未歸屬 is not a 區域 and takes no placement. */
export function conceptRegions(ix: KnowledgeIndex, cid: string): { placementIds: string[]; domainId: string; label: string }[] {
  const byDomain = new Map<string, { placementIds: string[]; domainId: string; label: string }>()
  for (const p of ix.concept.get(cid)?.placements ?? []) {
    const d = ix.domain.get(p.domainId)
    if (!d || d.unplaced) continue
    const row = byDomain.get(d.id)
    if (row) row.placementIds.push(p.id)
    else byDomain.set(d.id, { placementIds: [p.id], domainId: d.id, label: d.label })
  }
  return [...byDomain.values()]
}

/** The 區域 a concept can be added to: every 區域 it is not in yet. */
export function attachTargets(ix: KnowledgeIndex, cid: string): { id: string; label: string }[] {
  const inside = new Set(conceptRegions(ix, cid).map((r) => r.domainId))
  return ix.domains.filter((d) => !d.unplaced && !inside.has(d.id)).map((d) => ({ id: d.id, label: d.label }))
}

/** The concepts this one can merge into, by name. */
export function mergeTargets(ix: KnowledgeIndex, cid: string): { id: string; label: string }[] {
  return [...ix.concept.values()].filter((c) => c.id !== cid).map((c) => ({ id: c.id, label: c.label })).sort((a, b) => a.label.localeCompare(b.label))
}

/** The highlights filed under this concept. A highlight names a concept by its store id or its payload id; `canon` maps both to the store id. */
export function highlightsFor(items: readonly Excerpt[], canon: ReadonlyMap<string, string>, cid: string): Excerpt[] {
  return items.filter((h) => {
    const ref = h.filing.concept_ref
    return !!ref && (canon.get(ref) ?? ref) === cid
  })
}

/** The star-map route that shows a concept: its page when the map draws it, else its 區域, else the whole map. */
export function conceptRoute(ix: KnowledgeIndex | null, drawn: ReadonlySet<string>, cid: string): string {
  if (drawn.has(cid)) return `topic:rc_${cid}`
  const home = ix?.concept.get(cid)?.domainId
  const d = home ? ix?.domain.get(home) : undefined
  return d && !d.unplaced ? `district:${d.id}` : 'city'
}
