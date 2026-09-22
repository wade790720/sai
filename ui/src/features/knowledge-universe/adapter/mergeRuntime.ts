import type { Galaxy, KnowledgeCandidate, PersonalUniverseView } from '../../../lib/runtimeApi'
import { SCENE_FOV, fitCameraDistance, fitCameraPosition } from './camera'
import type {
  KnowledgeExportPayload,
  KnowledgeNavState,
  KnowledgeSceneViewModel,
  KnowledgeVisualNode,
} from './types'

/**
 * Runtime Knowledge -> actual 3D scene nodes (LIVING-003-LIVE-002B).
 *
 * `buildScene` stays a pure function of the static bundle; this is the
 * second, separate merge step SCOPE B asked for — static scene in, runtime
 * nodes folded on top, same `KnowledgeSceneViewModel` shape out. Three/R3F
 * never reads storage; this module is the only thing that reads
 * `PersonalUniverseView` and it only ever produces plain node objects.
 *
 * Placement (SCOPE D): a governed `galaxy_id` — already threaded through
 * every capability's write path (see sai/cognition/projection.py
 * `placement_for`) — positions the node just outside that galaxy's own
 * sphere, using the *static* bundle's domain position as the anchor (the
 * one seam that actually has a 3D position for a galaxy). Anything else
 * (unset, or a `galaxy_id` `/v1/universe` didn't recognise) lands in one
 * fixed neutral region, at a position derived only from the node's own id —
 * never from list order or count, so adding or removing a sibling node
 * never moves this one, and a page refresh never reshuffles it.
 */

// Close enough to the origin that it sits inside the Universe's existing
// curated framing (so it is visible without dragging/zooming), far enough
// from every domain sphere's own reach (checked against all three, plus
// the ring radius below) that it never overlaps one.
const UNASSIGNED_ANCHOR: [number, number, number] = [0, -3.5, -6.5]
const UNASSIGNED_RADIUS_MIN = 1.2
const UNASSIGNED_RADIUS_SPAN = 1.8
const UNASSIGNED_Y_SPREAD = 1.2

const ASSIGNED_RADIUS_PAD = 1.2
const ASSIGNED_RADIUS_SPAN = 1.6
const ASSIGNED_Y_SPREAD = 1.5

/** FNV-1a-ish — small, deterministic, no dependency. Same id -> same bytes,
 *  every time, on every machine; that is the whole requirement here. */
function hash32(id: string, salt: number): number {
  let h = (salt ^ 0x811c9dc5) >>> 0
  for (let i = 0; i < id.length; i++) {
    h = Math.imul(h ^ id.charCodeAt(i), 16777619) >>> 0
  }
  return h
}

function unit(id: string, salt: number): number {
  return hash32(id, salt) / 0xffffffff
}

function neutralPosition(id: string): [number, number, number] {
  const angle = unit(id, 1) * Math.PI * 2
  const radius = UNASSIGNED_RADIUS_MIN + unit(id, 2) * UNASSIGNED_RADIUS_SPAN
  const y = (unit(id, 3) - 0.5) * UNASSIGNED_Y_SPREAD
  return [
    UNASSIGNED_ANCHOR[0] + radius * Math.cos(angle),
    UNASSIGNED_ANCHOR[1] + y,
    UNASSIGNED_ANCHOR[2] + radius * Math.sin(angle),
  ]
}

function assignedPosition(
  id: string,
  domain: { position: number[]; radius: number },
): [number, number, number] {
  const angle = unit(id, 1) * Math.PI * 2
  const dist = domain.radius + ASSIGNED_RADIUS_PAD + unit(id, 2) * ASSIGNED_RADIUS_SPAN
  const y = (unit(id, 3) - 0.5) * ASSIGNED_Y_SPREAD
  return [
    domain.position[0] + dist * Math.cos(angle),
    domain.position[1] + y,
    domain.position[2] + dist * Math.sin(angle),
  ]
}

function asRecord(v: unknown): Record<string, unknown> {
  return v && typeof v === 'object' ? (v as Record<string, unknown>) : {}
}

function runtimeInfoOf(c: KnowledgeCandidate): KnowledgeVisualNode['runtime'] {
  const provenance = asRecord(c.provenance)
  const metadata = asRecord(c.metadata)
  const placement = c.placement ?? { galaxy_id: null, method: 'unassigned' as const }
  return {
    candidateId: c.id,
    status: c.status,
    lifecycle: c.lifecycle ?? (c.status === 'CONFIRMED' ? 'CONFIRMED' : 'PROVISIONAL'),
    origin: typeof provenance.origin === 'string' ? provenance.origin : undefined,
    rationale: typeof provenance.note === 'string' ? provenance.note : undefined,
    placement: { galaxyId: placement.galaxy_id, method: placement.method },
    growthHistory: (c.growth_history || []).map((h) => ({
      kind: h.kind,
      mark: h.mark,
      created_at: h.created_at,
      note: h.note ?? h.rationale ?? null,
    })),
    confirmedAt: typeof metadata.approved_at === 'string' ? metadata.approved_at : undefined,
    confirmedBy: typeof metadata.approved_by === 'string' ? metadata.approved_by : undefined,
  }
}

function toSceneNode(
  candidate: KnowledgeCandidate,
  domainByGalaxyId: Map<string, { position: number[]; radius: number; label: string }>,
): KnowledgeVisualNode {
  const payload = asRecord(candidate.payload)
  const galaxyId = candidate.placement?.galaxy_id ?? null
  const domain = galaxyId ? domainByGalaxyId.get(galaxyId) : undefined
  const position = domain ? assignedPosition(candidate.id, domain) : neutralPosition(candidate.id)

  return {
    id: candidate.id,
    knowledgeRef: candidate.id,
    kind: 'concept',
    label: candidate.display_title || candidate.title,
    description: typeof payload.description === 'string' ? payload.description : undefined,
    position,
    // Neutral by design: no bundle counts exist yet to earn a curated
    // concept's 0.28-0.95 range, and a runtime node must not compete with
    // or be mistaken for one that was actually reasoned through.
    importance: 0.5,
    domains: domain ? [domain.label] : [],
    relationCount: 0,
    claimCount: 0,
    sourceCount: 0,
    evidenceCount: 0,
    runtime: runtimeInfoOf(candidate),
  }
}

/**
 * `/v1/universe` galaxies carry no 3D position (LIVING-003-LIVE-002 only
 * added `{id,label,status,knowledge_ref,description}`). Their position is
 * looked up from the *static* bundle's own domain layout via the
 * `knowledge_ref` seam that already links them (`galaxy.marketing` ->
 * `domain.marketing`) — no new coordinate system, no guessing.
 */
function domainLookup(
  galaxies: Galaxy[],
  payload: KnowledgeExportPayload,
): Map<string, { position: number[]; radius: number; label: string }> {
  const byKnowledgeRef = new Map(payload.layout.domains.map((d) => [d.knowledge_ref, d]))
  const out = new Map<string, { position: number[]; radius: number; label: string }>()
  for (const g of galaxies) {
    const d = g.knowledge_ref ? byKnowledgeRef.get(g.knowledge_ref) : undefined
    if (d) out.set(g.id, { position: d.position, radius: d.radius, label: g.label })
  }
  return out
}

export function mergeRuntimeNodes(
  scene: KnowledgeSceneViewModel,
  nav: KnowledgeNavState,
  universe: PersonalUniverseView | null,
  payload: KnowledgeExportPayload,
): KnowledgeSceneViewModel {
  // Runtime Knowledge renders at the root only. It has no curated cluster
  // membership, so "inside a galaxy scene" is not a place it can honestly
  // appear; the Universe view — the one screen that already holds galaxies
  // AND an unassigned region — is where it belongs.
  if (nav.level !== 'universe' || !universe) return scene

  const staticConceptIds = new Set(payload.bundle.concepts.map((c) => c.id))
  const existingIds = new Set(scene.nodes.map((n) => n.id))
  const domainByGalaxyId = domainLookup(universe.universe.galaxies, payload)

  const runtimeNodes: KnowledgeVisualNode[] = []
  for (const c of universe.candidates) {
    if (c.kind !== 'CONCEPT') continue
    if ((c.lifecycle ?? c.status) !== 'CONFIRMED') continue // candidates: a future ticket's call
    if (existingIds.has(c.id)) continue
    const payloadId = asRecord(c.payload).id
    // The same governed Concept already has a curated static representation
    // — do not draw a second sphere for one idea (SCOPE B).
    if (typeof payloadId === 'string' && staticConceptIds.has(payloadId)) continue
    runtimeNodes.push(toSceneNode(c, domainByGalaxyId))
  }

  if (runtimeNodes.length === 0) return scene

  const nodes = [...scene.nodes, ...runtimeNodes]
  // The static camera was framed for the domain spheres alone; a node in the
  // neutral region can sit further out than any of them. Re-frame the same
  // way `buildScene` does (same FOV, same margin) so it is not merely *in*
  // the scene but actually inside the shot.
  const distance = fitCameraDistance(nodes, scene.camera.target, SCENE_FOV)
  const camera = {
    position: fitCameraPosition(scene.camera.position, scene.camera.target, distance),
    target: scene.camera.target,
  }
  return { ...scene, nodes, camera }
}
