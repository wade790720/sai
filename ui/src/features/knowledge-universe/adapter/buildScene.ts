import type {
  KnowledgeExportPayload,
  KnowledgeNavState,
  KnowledgeSceneViewModel,
  KnowledgeVisualEdge,
  KnowledgeVisualNode,
} from './types'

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

export function goBack(nav: KnowledgeNavState): KnowledgeNavState {
  if (nav.level === 'concept') {
    return { ...nav, level: 'galaxy', conceptId: null, selectedId: nav.domainId }
  }
  if (nav.level === 'galaxy') {
    return { level: 'universe', domainId: null, conceptId: null, selectedId: null }
  }
  return nav
}

export function enterSelection(nav: KnowledgeNavState): KnowledgeNavState {
  const id = nav.selectedId
  if (!id) return nav
  if (id.startsWith('domain.')) {
    return { level: 'galaxy', domainId: id, conceptId: null, selectedId: id }
  }
  if (id.startsWith('concept.') && nav.domainId) {
    return { level: 'concept', domainId: nav.domainId, conceptId: id, selectedId: id }
  }
  if (id.startsWith('concept.') && !nav.domainId) {
    // infer domain from layout via caller — keep selected only
    return nav
  }
  return nav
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

export function buildScene(payload: KnowledgeExportPayload, nav: KnowledgeNavState): KnowledgeSceneViewModel {
  const placementMethod = payload.layout.placement_method || payload.placement_method || 'CURATED'
  const conceptById = new Map(payload.bundle.concepts.map((c) => [c.id, c]))
  const claims = payload.bundle.claims
  const evidence = payload.bundle.evidence
  const sources = payload.bundle.sources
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
    // only concept–concept edges in 3D prototype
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
    // root: only a few cross-domain bridges (ghost endpoints as dim concepts? skip — show edges between domain centers via mapped concept positions but hide concept nodes)
    // Spec: at universe show very few cross-domain relations — show edges between domain centroids for bridges that exist
    const cross = payload.layout.visible_relations
      .map(makeEdge)
      .filter((e): e is KnowledgeVisualEdge => !!e && e.crossDomain)
    // Map edges to domain endpoints for universe overview
    const domainEdges: KnowledgeVisualEdge[] = cross.map((e) => {
      const a = conceptVisualByKnowledge.get(e.sourceVisualId)!
      const b = conceptVisualByKnowledge.get(e.targetVisualId)!
      return {
        ...e,
        sourceVisualId: a.cluster,
        targetVisualId: b.cluster,
        id: `${e.id}__domain`,
      }
    })
    const cam = payload.layout.cameras.universe
    return {
      level: 'universe',
      title: 'Knowledge Universe',
      nodes,
      edges: domainEdges,
      camera: { position: cam.position, target: cam.target },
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
      // include external endpoint concepts dimly
    const externalIds = new Set<string>()
    for (const e of edges) {
      if (domainOfConcept(e.sourceVisualId) !== nav.domainId) externalIds.add(e.sourceVisualId)
      if (domainOfConcept(e.targetVisualId) !== nav.domainId) externalIds.add(e.targetVisualId)
    }
    for (const eid of externalIds) {
      const lc = conceptVisualByKnowledge.get(eid)
      if (lc) nodes.push({ ...makeConceptNode(lc), importance: 0.35 })
    }
    const camKey = nav.domainId
    const cam = payload.layout.cameras[camKey] || payload.layout.cameras.universe
    return {
      level: 'galaxy',
      title: domainNode?.label || nav.domainId,
      nodes,
      edges,
      camera: { position: cam.position, target: cam.target },
      placementMethod,
    }
  }

  // concept level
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
  // also related claims as secondary nodes near focus
  const focusConcept = conceptById.get(focus)
  const claimNodes: KnowledgeVisualNode[] = []
  const claimRefs = focusConcept?.claim_refs || []
  claimRefs.slice(0, 3).forEach((cid, i) => {
    const claim = claims.find((c) => c.id === cid)
    if (!claim || !focusLayout) return
    const [x, y, z] = focusLayout.position
    claimNodes.push({
      id: cid,
      knowledgeRef: cid,
      kind: 'claim',
      label: cid.replace(/^claim\./, '').replaceAll('_', ' '),
      position: [x + 1.4 + i * 0.2, y - 1.2, z + 0.8 - i * 0.3],
      importance: 0.4,
      domains: focusConcept?.domains || [],
      relationCount: 0,
      claimCount: 0,
      sourceCount: sources.length ? 0 : 0,
      evidenceCount: evidence.filter((e) => e.claim_ref === cid).length,
    })
  })

  const nodes: KnowledgeVisualNode[] = []
  for (const nid of neighborIds) {
    const lc = conceptVisualByKnowledge.get(nid)
    if (lc) nodes.push(makeConceptNode(lc))
  }
  nodes.push(...claimNodes)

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
