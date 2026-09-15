import { fitCameraDistance, fitCameraPosition } from './camera'
import type {
  KnowledgeExportPayload,
  KnowledgeNavState,
  KnowledgeSceneViewModel,
  KnowledgeVisualEdge,
  KnowledgeVisualNode,
} from './types'

export { enterConcept, enterGalaxy, enterSelection, goBack } from './epistemics'

const DOMAIN_NAME: Record<string, string> = {
  'domain.marketing': 'Marketing',
  'domain.psychology': 'Psychology',
  'domain.anthropology': 'Anthropology',
}

export function initialNav(): KnowledgeNavState {
  return { level: 'universe', domainId: null, conceptId: null, selectedId: null }
}

export function breadcrumb(nav: KnowledgeNavState): { id: string; label: string; level: KnowledgeNavState['level'] | 'root' }[] {
  const items: { id: string; label: string; level: KnowledgeNavState['level'] | 'root' }[] = [
    { id: 'sai', label: 'SAI', level: 'root' },
    { id: 'knowledge', label: 'KNOWLEDGE', level: 'universe' },
  ]
  if (nav.domainId) {
    items.push({
      id: nav.domainId,
      label: (DOMAIN_NAME[nav.domainId] || nav.domainId).toUpperCase(),
      level: 'galaxy',
    })
  }
  if (nav.conceptId) {
    items.push({ id: nav.conceptId, label: conceptLabel(nav.conceptId), level: 'concept' })
  }
  return items
}

function conceptLabel(id: string): string {
  return id.replace(/^concept\./, '').replaceAll('_', ' ').toUpperCase()
}

export function validateLayoutAgainstBundle(payload: KnowledgeExportPayload): string[] {
  const errors: string[] = []
  const conceptIds = new Set(payload.bundle.concepts.map((c) => c.id))
  const relationIds = new Set(payload.bundle.relations.map((r) => r.id))
  const visualIds = new Set<string>()

  for (const d of payload.layout.domains) {
    if (visualIds.has(d.id)) errors.push(`duplicate visual id ${d.id}`)
    visualIds.add(d.id)
  }
  for (const c of payload.layout.concepts) {
    if (visualIds.has(c.id)) errors.push(`duplicate visual id ${c.id}`)
    visualIds.add(c.id)
    if (!conceptIds.has(c.knowledge_ref)) {
      errors.push(`layout concept ${c.id} unresolved knowledge_ref ${c.knowledge_ref}`)
    }
  }
  for (const rid of payload.layout.visible_relations) {
    if (!relationIds.has(rid)) {
      errors.push(`layout visible_relation unresolved ${rid}`)
    }
  }
  return errors
}

/** Aggregate concept-level cross-domain edges into one Domain↔Domain bridge. */
export function aggregateUniverseDomainEdges(edges: KnowledgeVisualEdge[]): KnowledgeVisualEdge[] {
  const map = new Map<string, KnowledgeVisualEdge & { members: string[] }>()
  for (const e of edges) {
    if (!e.crossDomain) continue
    const a = e.sourceVisualId
    const b = e.targetVisualId
    const key = [a, b].sort().join('::')
    const existing = map.get(key)
    if (!existing) {
      map.set(key, {
        ...e,
        id: `bridge.${key}`,
        knowledgeRef: e.knowledgeRef,
        sourceVisualId: a < b ? a : b,
        targetVisualId: a < b ? b : a,
        relationType: 'CROSS_DOMAIN',
        label: 'Relationships',
        aggregated: true,
        memberCount: 1,
        weak: e.weak,
        members: [e.knowledgeRef],
      })
    } else {
      existing.memberCount = (existing.memberCount || 1) + 1
      existing.members.push(e.knowledgeRef)
      existing.weak = existing.weak && e.weak
      existing.label = `Relationships: ${existing.memberCount}`
    }
  }
  return [...map.values()].map(({ members: _m, ...edge }) => ({
    ...edge,
    label: `Relationships: ${edge.memberCount || 1}`,
  }))
}

/** Canvas FOV for non-compact scenes; kept in step with KnowledgeCanvas. */
const SCENE_FOV = 42

function framed(
  nodes: Array<{ position: number[]; radius?: number }>,
  cam: { position: number[]; target: number[] },
): { position: number[]; target: number[] } {
  const distance = fitCameraDistance(nodes, cam.target, SCENE_FOV)
  return { position: fitCameraPosition(cam.position, cam.target, distance), target: cam.target }
}

export function buildScene(payload: KnowledgeExportPayload, nav: KnowledgeNavState): KnowledgeSceneViewModel {
  const placementMethod = payload.layout.placement_method || payload.placement_method || 'CURATED'
  const conceptById = new Map(payload.bundle.concepts.map((c) => [c.id, c]))
  const claims = payload.bundle.claims
  const evidence = payload.bundle.evidence
  const relations = payload.bundle.relations
  const layoutConcepts = payload.layout.concepts
  const layoutDomains = payload.layout.domains
  const visibleRelIds = new Set(payload.layout.visible_relations)

  const countsForConcept = (cid: string) => {
    const concept = conceptById.get(cid)
    const claimIds = new Set(concept?.claim_refs || [])
    for (const cl of claims) {
      if (cl.subject_ref === cid || cl.object_ref === cid) claimIds.add(cl.id)
    }
    const evidenceCount = evidence.filter((e) => claimIds.has(e.claim_ref)).length
    const sourceCount = concept?.source_refs?.length || 0
    const relationCount = relations.filter(
      (r) => r.source_ref === cid || r.target_ref === cid,
    ).length
    return {
      claimCount: claimIds.size,
      evidenceCount,
      sourceCount,
      relationCount,
    }
  }

  const conceptVisualByKnowledge = new Map(
    layoutConcepts.map((c) => [c.knowledge_ref, c]),
  )

  const domainOfConcept = (cid: string): string | undefined =>
    conceptVisualByKnowledge.get(cid)?.cluster

  const makeConceptNode = (lc: (typeof layoutConcepts)[number]): KnowledgeVisualNode => {
    const concept = conceptById.get(lc.knowledge_ref)!
    const counts = countsForConcept(lc.knowledge_ref)
    return {
      id: lc.knowledge_ref,
      knowledgeRef: lc.knowledge_ref,
      kind: 'concept',
      label: concept.canonical_name,
      description: concept.description || undefined,
      position: lc.position,
      importance: lc.importance,
      cluster: lc.cluster,
      domains: concept.domains || [],
      ...counts,
      prototype: Boolean(concept.metadata?.prototype) || concept.status === 'prototype',
    }
  }

  const makeDomainNode = (d: (typeof layoutDomains)[number]): KnowledgeVisualNode => {
    const synth = payload.synthetic_domains.find((s) => s.id === d.knowledge_ref)
    return {
      id: d.knowledge_ref,
      knowledgeRef: d.knowledge_ref,
      kind: 'domain',
      label: d.label,
      description: synth?.description,
      position: d.position,
      importance: d.importance,
      radius: d.radius,
      domains: [d.label],
      relationCount: 0,
      claimCount: 0,
      sourceCount: 0,
      evidenceCount: 0,
    }
  }

  const makeEdge = (relId: string): KnowledgeVisualEdge | null => {
    const rel = relations.find((r) => r.id === relId)
    if (!rel) return null
    const a = conceptVisualByKnowledge.get(rel.source_ref)
    const b = conceptVisualByKnowledge.get(rel.target_ref)
    if (!a || !b) return null
    const crossDomain = a.cluster !== b.cluster
    const weak =
      rel.relation_type === 'ANALOGOUS_TO' ||
      rel.status === 'WEAK' ||
      rel.status === 'HYPOTHESIZED'
    return {
      id: rel.id,
      knowledgeRef: rel.id,
      sourceVisualId: rel.source_ref,
      targetVisualId: rel.target_ref,
      relationType: rel.relation_type,
      crossDomain,
      weak,
      strength: rel.strength ?? (weak ? 0.25 : 0.6),
      label: rel.relation_type.replaceAll('_', ' '),
    }
  }

  if (nav.level === 'universe') {
    const nodes = layoutDomains.map(makeDomainNode)
    const cross = payload.layout.visible_relations
      .map(makeEdge)
      .filter((e): e is KnowledgeVisualEdge => !!e && e.crossDomain)
      .map((e) => {
        const a = conceptVisualByKnowledge.get(e.sourceVisualId)!
        const b = conceptVisualByKnowledge.get(e.targetVisualId)!
        return {
          ...e,
          sourceVisualId: a.cluster,
          targetVisualId: b.cluster,
        }
      })
    const domainEdges = aggregateUniverseDomainEdges(cross)
    const cam = payload.layout.cameras.universe
    return {
      level: 'universe',
      title: 'Knowledge Universe',
      nodes,
      edges: domainEdges,
      camera: framed(nodes, cam),
      placementMethod,
    }
  }

  if (nav.level === 'galaxy' && nav.domainId) {
    const domainNode = layoutDomains.find((d) => d.knowledge_ref === nav.domainId)
    const nodes = layoutConcepts
      .filter((c) => c.cluster === nav.domainId)
      .map(makeConceptNode)
    const edges = payload.layout.visible_relations
      .map(makeEdge)
      .filter((e): e is KnowledgeVisualEdge => {
        if (!e) return false
        const a = domainOfConcept(e.sourceVisualId)
        const b = domainOfConcept(e.targetVisualId)
        return a === nav.domainId || b === nav.domainId
      })
    const externalIds = new Set<string>()
    for (const e of edges) {
      if (domainOfConcept(e.sourceVisualId) !== nav.domainId) externalIds.add(e.sourceVisualId)
      if (domainOfConcept(e.targetVisualId) !== nav.domainId) externalIds.add(e.targetVisualId)
    }
    for (const eid of externalIds) {
      const lc = conceptVisualByKnowledge.get(eid)
      if (lc) nodes.push({ ...makeConceptNode(lc), importance: Math.min(lc.importance, 0.45) })
    }
    const cam = payload.layout.cameras[nav.domainId] || payload.layout.cameras.universe
    // Frame this domain's own concepts only. External concepts are pulled in
    // to give cross-domain edges an endpoint; including them in the fit would
    // zoom out to cover the whole universe and shrink the galaxy to nothing.
    const ownNodes = nodes.filter((n) => n.cluster === nav.domainId)
    return {
      level: 'galaxy',
      title: domainNode?.label || nav.domainId,
      nodes,
      edges,
      camera: framed(ownNodes.length > 0 ? ownNodes : nodes, cam),
      placementMethod,
    }
  }

  // Concept neighborhood only — Claims/Evidence live in 2D detail panel
  const focus = nav.conceptId!
  const focusLayout = conceptVisualByKnowledge.get(focus)
  const neighborIds = new Set<string>([focus])
  const localEdges: KnowledgeVisualEdge[] = []
  for (const rid of visibleRelIds) {
    const e = makeEdge(rid)
    if (!e) continue
    if (e.sourceVisualId === focus || e.targetVisualId === focus) {
      localEdges.push(e)
      neighborIds.add(e.sourceVisualId)
      neighborIds.add(e.targetVisualId)
    }
  }

  const focusConcept = conceptById.get(focus)
  const nodes: KnowledgeVisualNode[] = []
  for (const nid of neighborIds) {
    const lc = conceptVisualByKnowledge.get(nid)
    if (lc) nodes.push(makeConceptNode(lc))
  }

  const [fx, fy, fz] = focusLayout?.position || [0, 0, 0]
  return {
    level: 'concept',
    title: focusConcept?.canonical_name || focus,
    nodes,
    edges: localEdges,
    camera: {
      position: [fx + 4.5, fy + 3.2, fz + 5.5],
      target: [fx, fy, fz],
    },
    placementMethod,
  }
}

export function findNode(
  scene: KnowledgeSceneViewModel,
  id: string | null,
): KnowledgeVisualNode | undefined {
  if (!id) return undefined
  return scene.nodes.find((n) => n.id === id)
}
