/**
 * Concept-to-concept links (連結) for the star map. Pure: reads the knowledge index, calls nothing.
 *
 * A link is an existing RELATION candidate whose two ends are concepts on the map. Nothing here makes a link.
 * Growth writes relations as HYPOTHESIZED, and about three in ten of its cross-region ones are right, so a link
 * the person has not confirmed is drawn apart from a confirmed one and can be rejected.
 */
import type { KConcept, KnowledgeIndex, KRelation, KSource } from '../../sai-home/knowledge/model'

export interface MapLink {
  id: string
  from: string
  to: string
  fromLabel: string
  toLabel: string
  /** The region each end is drawn in: a region both ends share, else each end's home region. */
  fromRegion: string
  toRegion: string
  /** Both ends sit in regions and share none. An end in 未歸屬 is not a region. */
  cross: boolean
  /** The person confirmed the relation candidate. Everything else is a hypothesis on the map. */
  confirmed: boolean
  type: string
  status: string
  notes: string
  sources: KSource[]
}

/** Each region's concepts. A concept placed in two regions is listed in both, its home region's list first. */
export function regionConcepts(ix: KnowledgeIndex): Map<string, KConcept[]> {
  const out = new Map(ix.domains.map((d) => [d.id, [...d.concepts]]))
  for (const c of ix.concept.values()) {
    for (const p of c.placements) {
      const list = out.get(p.domainId)
      if (list && !list.includes(c)) list.push(c)
    }
  }
  return out
}

/** The links between concepts on the map, cross-region first. A rejected id is left out. */
export function conceptLinks(ix: KnowledgeIndex, rejected: ReadonlySet<string>): MapLink[] {
  const link = (r: KRelation): MapLink[] => {
    const a = ix.concept.get(r.from), b = ix.concept.get(r.to)
    if (!a || !b || rejected.has(r.id)) return []
    const of = (c: KConcept) => (c.placements.length ? c.placements.map((p) => p.domainId) : [c.domainId])
    const shared = of(a).find((id) => of(b).includes(id))
    const placed = !ix.domain.get(a.domainId)?.unplaced && !ix.domain.get(b.domainId)?.unplaced
    return [{
      id: r.id, from: a.id, to: b.id, fromLabel: a.label, toLabel: b.label, fromRegion: shared ?? a.domainId, toRegion: shared ?? b.domainId,
      cross: placed && !shared, confirmed: r.lifecycle === 'CONFIRMED',
      type: r.type, status: r.status, notes: r.notes, sources: r.sources,
    }]
  }
  return ix.relations.flatMap(link).sort((x, y) => Number(y.cross) - Number(x.cross))
}
