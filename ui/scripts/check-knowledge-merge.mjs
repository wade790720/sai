// Checks for the runtime -> 3D Knowledge merge (ui/src/features/knowledge-universe).
//
// mergeRuntimeNodes() is plain TypeScript over plain data (no React, no
// three.js), so — same approach as check-board-engine.mjs — it is transpiled
// in memory and driven directly.
//
//   npm run check:knowledge-merge
import assert from 'node:assert'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { createRequire } from 'node:module'
import ts from 'typescript'

const src = path.resolve(import.meta.dirname, '../src/features/knowledge-universe/adapter')
const out = fs.mkdtempSync(path.join(os.tmpdir(), 'sai-knowledge-merge-'))
// mergeRuntime.ts imports fitCameraDistance/fitCameraPosition/SCENE_FOV from
// camera.ts for real (not `import type`), so that one file is staged too.
for (const f of ['camera', 'mergeRuntime']) {
  const js = ts.transpileModule(fs.readFileSync(path.join(src, `${f}.ts`), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText
  fs.writeFileSync(path.join(out, `${f}.js`), js)
}
const require = createRequire(import.meta.url)
const { mergeRuntimeNodes } = require(path.join(out, 'mergeRuntime.js'))

// ---- fixtures --------------------------------------------------------------

const domainNode = {
  id: 'domain.marketing',
  knowledgeRef: 'domain.marketing',
  kind: 'domain',
  label: 'Marketing',
  position: [-9, 0.2, -1],
  importance: 1,
  radius: 4.2,
  domains: ['Marketing'],
  relationCount: 0,
  claimCount: 0,
  sourceCount: 0,
  evidenceCount: 0,
}

const universeScene = (extraNodes = []) => ({
  level: 'universe',
  title: 'Knowledge Universe',
  nodes: [domainNode, ...extraNodes],
  edges: [],
  camera: { position: [0, 12, 22], target: [0, 0, 2] },
  placementMethod: 'CURATED',
})

const galaxyScene = () => ({ ...universeScene(), level: 'galaxy' })

const nav = (level = 'universe') => ({ level, domainId: null, conceptId: null, selectedId: null })

const payload = (concepts = []) => ({
  bundle: { concepts },
  layout: {
    domains: [
      { id: 'visual.domain.marketing', knowledge_ref: 'domain.marketing', label: 'Marketing', position: [-9, 0.2, -1], radius: 4.2, importance: 1 },
    ],
  },
})

const candidate = (over = {}) => ({
  id: 'cand_a1',
  kind: 'CONCEPT',
  status: 'CONFIRMED',
  lifecycle: 'CONFIRMED',
  title: '價值閉環',
  display_title: '價值閉環',
  created_at: '2026-09-18T01:42:03+00:00',
  payload: { id: 'concept.價值閉環', canonical_name: '價值閉環', description: '一句話描述' },
  provenance: { origin: 'USER_STATEMENT', note: '值得保留的原則' },
  metadata: { approved_at: '2026-09-19T01:44:00+00:00', approved_by: 'user' },
  placement: { galaxy_id: null, method: 'unassigned' },
  growth_history: [],
  governable: true,
  ...over,
})

const universeView = (candidates, galaxies = [{ id: 'galaxy.marketing', label: 'Marketing', status: 'SEED', knowledge_ref: 'domain.marketing' }]) => ({
  universe: { id: 'universe.personal-default', title: 'Personal Universe', owner_id: 'user.default', workspace_id: 'workspace.local-default', galaxies },
  growth_enabled: true,
  totals: {},
  candidates,
})

// WORLD-001C fixtures.

const domainCandidate = (over = {}) => ({
  id: 'dom_a1',
  label: 'Design',
  lifecycle: 'CANDIDATE',
  observation_count: 2,
  explicit_user_named: true,
  formation_reason: 'explicitly user-named and tied to a durable Self item',
  origin_mix: { EXPLICIT_USER_NAMED: 1 },
  independence_groups: [],
  ...over,
})

const placement = (over = {}) => ({
  id: 'place_a1',
  knowledge_ref: 'cand_a1',
  domain_ref: 'dom_a1',
  lifecycle: 'CANDIDATE',
  observation_count: 1,
  explicit: false,
  formation_reason: 'Knowledge and Domain support both observed in conversation run run_1',
  origin_mix: { INFERRED_CONVERSATION_SIGNAL: 1 },
  independence_groups: [],
  ...over,
})

const worldGraph = (over = {}) => ({
  owner_id: 'local-user',
  workspace_id: 'workspace.local-default',
  universe_id: 'universe.personal-default',
  self_items: [],
  domains: [domainCandidate()],
  knowledge_nodes: [],
  placements: [placement()],
  metadata: { self_item_count: 0, domain_count: 1, knowledge_node_count: 0, placement_count: 1, unassigned_knowledge_count: 0 },
  ...over,
})

// ---- 1. static + runtime scene merge; static nodes preserved --------------

{
  const scene = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload())
  assert.strictEqual(scene.nodes.length, 2, 'domain + 1 runtime node')
  assert.ok(scene.nodes.some((n) => n.id === 'domain.marketing'), 'static domain preserved')
  const runtimeNode = scene.nodes.find((n) => n.id === 'cand_a1')
  assert.ok(runtimeNode, 'confirmed runtime concept became a scene node')
  assert.strictEqual(runtimeNode.kind, 'concept')
  assert.strictEqual(runtimeNode.label, '價值閉環')
}

// ---- 2. deterministic placement: same id -> same position, every call ------

{
  const a = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload())
  const b = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload())
  const pa = a.nodes.find((n) => n.id === 'cand_a1').position
  const pb = b.nodes.find((n) => n.id === 'cand_a1').position
  assert.deepStrictEqual(pa, pb, 'position must not depend on call order/time')
}

// ---- 3. position independent of sibling nodes / list order/length ---------

{
  const alone = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload())
  const withSibling = mergeRuntimeNodes(
    universeScene(),
    nav(),
    universeView([candidate({ id: 'cand_b2', title: '假性完備', payload: { id: 'concept.假性完備' } }), candidate()]),
    payload(),
  )
  const p1 = alone.nodes.find((n) => n.id === 'cand_a1').position
  const p2 = withSibling.nodes.find((n) => n.id === 'cand_a1').position
  assert.deepStrictEqual(p1, p2, 'adding a sibling must not move an existing node (no index-based placement)')
}

// ---- 4. rejected / reinforcement / challenge never become nodes -----------

{
  const rejected = candidate({ id: 'cand_rej', status: 'REJECTED', lifecycle: undefined })
  const reinforcement = { ...candidate({ id: 'cand_re' }), kind: 'REINFORCEMENT', lifecycle: 'CONFIRMED' }
  const challenge = { ...candidate({ id: 'cand_ch' }), kind: 'EVIDENCE', lifecycle: 'CONFIRMED', payload: { stance: 'CHALLENGES' } }
  const provisional = candidate({ id: 'cand_prov', status: 'CANDIDATE', lifecycle: 'PROVISIONAL' })
  const scene = mergeRuntimeNodes(
    universeScene(),
    nav(),
    universeView([rejected, reinforcement, challenge, provisional]),
    payload(),
  )
  const ids = scene.nodes.map((n) => n.id)
  assert.ok(!ids.includes('cand_rej'), 'rejected excluded even if the API had not already filtered it')
  assert.ok(!ids.includes('cand_re'), 'reinforcement never a node')
  assert.ok(!ids.includes('cand_ch'), 'challenge (evidence stance CHALLENGES) never a node')
  assert.ok(!ids.includes('cand_prov'), 'a provisional candidate is not rendered in 3D by this ticket')
}

// ---- 5. no duplicate when a static concept already represents the id ------

{
  const staticConcept = { id: 'concept.價值閉環', canonical_name: '價值閉環' }
  const scene = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload([staticConcept]))
  assert.strictEqual(scene.nodes.length, 1, 'only the static domain node — no second sphere for the same governed concept')
  assert.ok(!scene.nodes.some((n) => n.id === 'cand_a1'))
}

// ---- 6. merging is idempotent / no duplicate across repeated calls --------

{
  const once = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload())
  const twice = mergeRuntimeNodes(once, nav(), universeView([candidate()]), payload())
  const ids = twice.nodes.map((n) => n.id)
  assert.strictEqual(ids.filter((id) => id === 'cand_a1').length, 1, 'running the merge again must not duplicate an id already in the scene')
}

// ---- 7. seed/static nodes preserved exactly --------------------------------

{
  const scene = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload())
  const domain = scene.nodes.find((n) => n.id === 'domain.marketing')
  assert.deepStrictEqual(domain, domainNode, 'the static domain node is untouched')
}

// ---- 8. unassigned runtime node is not falsely mapped to a seed galaxy ----

{
  const scene = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload())
  const node = scene.nodes.find((n) => n.id === 'cand_a1')
  assert.deepStrictEqual(node.domains, [], 'no galaxy claimed for an unassigned concept')
  assert.strictEqual(node.runtime.placement.galaxyId, null)
  assert.strictEqual(node.runtime.placement.method, 'unassigned')
  // An unrecognised galaxy_id string must not be trusted either.
  const bogus = candidate({ id: 'cand_bogus', placement: { galaxy_id: 'galaxy.nonexistent', method: 'assigned' } })
  const scene2 = mergeRuntimeNodes(universeScene(), nav(), universeView([bogus]), payload())
  const node2 = scene2.nodes.find((n) => n.id === 'cand_bogus')
  assert.deepStrictEqual(node2.domains, [])
}

// ---- 9. a real governed galaxy_id positions near that domain --------------

{
  const assigned = candidate({
    id: 'cand_assigned',
    placement: { galaxy_id: 'galaxy.marketing', method: 'assigned' },
  })
  const scene = mergeRuntimeNodes(universeScene(), nav(), universeView([assigned]), payload())
  const node = scene.nodes.find((n) => n.id === 'cand_assigned')
  assert.deepStrictEqual(node.domains, ['Marketing'])
  const [dx, dy, dz] = node.position
  const [mx, my, mz] = domainNode.position
  const dist = Math.hypot(dx - mx, dy - my, dz - mz)
  assert.ok(dist > domainNode.radius, 'sits outside the sphere, not inside it')
  assert.ok(dist < domainNode.radius + 4, 'but still close by — visibly "at" that galaxy')
}

// ---- 10. inspector lookup: the merged node carries everything Scope F needs

{
  const scene = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload())
  const node = scene.nodes.find((n) => n.id === 'cand_a1')
  assert.strictEqual(node.description, '一句話描述')
  assert.strictEqual(node.runtime.candidateId, 'cand_a1')
  assert.strictEqual(node.runtime.status, 'CONFIRMED')
  assert.strictEqual(node.runtime.lifecycle, 'CONFIRMED')
  assert.strictEqual(node.runtime.origin, 'USER_STATEMENT')
  assert.strictEqual(node.runtime.rationale, '值得保留的原則')
  assert.strictEqual(node.runtime.confirmedBy, 'user')
  assert.strictEqual(node.runtime.confirmedAt, '2026-09-19T01:44:00+00:00')
}

// ---- 11. only the universe level ever gets runtime nodes -------------------

{
  const scene = mergeRuntimeNodes(galaxyScene(), nav('galaxy'), universeView([candidate()]), payload())
  assert.strictEqual(scene.nodes.length, 1, 'no runtime node injected into a galaxy scene')
}

// ---- 12. no runtime view yet (still loading) is a safe no-op --------------

{
  const scene = mergeRuntimeNodes(universeScene(), nav(), null, payload())
  assert.strictEqual(scene.nodes.length, 1)
}


// ---- 13. camera re-framed to actually include the runtime node ------------

{
  const before = universeScene()
  const after = mergeRuntimeNodes(before, nav(), universeView([candidate()]), payload())
  assert.notDeepStrictEqual(
    after.camera, before.camera,
    'adding a node further out than the domains must push the camera back to fit it',
  )
  assert.deepStrictEqual(after.camera.target, before.camera.target, 'the curated look-at point is unchanged')
}

// ---- 14. WORLD-001C: DomainCandidate projects as its own provisional node -

{
  const scene = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload(), worldGraph())
  const node = scene.nodes.find((n) => n.id === 'dom_a1')
  assert.ok(node, 'active DomainCandidate becomes a scene node')
  assert.strictEqual(node.kind, 'domain', 'renders via DomainMesh, not ConceptMesh')
  assert.strictEqual(node.provisional, true, 'must be visually distinguishable from a static Galaxy')
  assert.notDeepStrictEqual(node.position, domainNode.position, 'own region, not a static galaxy position')
}

// ---- 15. WORLD-001C: placement edge connects Knowledge <-> Domain, one node

{
  const scene = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload(), worldGraph())
  const edge = scene.edges.find((e) => e.id === 'place_a1')
  assert.ok(edge, 'a placement becomes a scene edge')
  assert.strictEqual(edge.sourceVisualId, 'cand_a1')
  assert.strictEqual(edge.targetVisualId, 'dom_a1')
  assert.strictEqual(edge.weak, true, 'reuses the existing tentative/dashed edge treatment, never a solid curated relation')
  const knowledgeNodes = scene.nodes.filter((n) => n.id === 'cand_a1')
  assert.strictEqual(knowledgeNodes.length, 1, 'the Knowledge node is not duplicated for having a placement')
  assert.ok(knowledgeNodes[0].domains.includes('Design'), 'placement label folded onto the existing domains[] array')
}

// ---- 16. WORLD-001C: multi-domain Knowledge renders once, two edges -------

{
  const secondDomain = domainCandidate({ id: 'dom_b2', label: 'Marketing' })
  const secondPlacement = placement({ id: 'place_b2', domain_ref: 'dom_b2' })
  const graph = worldGraph({ domains: [domainCandidate(), secondDomain], placements: [placement(), secondPlacement] })
  const scene = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload(), graph)
  assert.strictEqual(scene.nodes.filter((n) => n.id === 'cand_a1').length, 1, 'still one node')
  const edges = scene.edges.filter((e) => e.sourceVisualId === 'cand_a1')
  assert.strictEqual(edges.length, 2, 'two relational edges for two domains')
  const node = scene.nodes.find((n) => n.id === 'cand_a1')
  assert.deepStrictEqual(new Set(node.domains), new Set(['Design', 'Marketing']))
}

// ---- 17. WORLD-001C: no graph (world.enabled off) is a safe no-op ---------

{
  const withNullGraph = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload(), null)
  const withoutGraphArg = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload())
  assert.strictEqual(withNullGraph.nodes.some((n) => n.kind === 'domain' && n.provisional), false)
  assert.deepStrictEqual(withNullGraph.nodes.map((n) => n.id).sort(), withoutGraphArg.nodes.map((n) => n.id).sort())
}

// ---- 18. WORLD-001C: unassigned Knowledge (no placement) stays neutral ----

{
  const graph = worldGraph({ placements: [] })
  const scene = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload(), graph)
  const node = scene.nodes.find((n) => n.id === 'cand_a1')
  assert.strictEqual(node.domains.length, 0, 'no placement -> no domain label added')
  assert.strictEqual(scene.edges.filter((e) => e.sourceVisualId === 'cand_a1').length, 0)
  // the DomainCandidate itself still renders even with no placements yet
  assert.ok(scene.nodes.some((n) => n.id === 'dom_a1'))
}

// ---- 19. WORLD-001C: reprojection is deterministic -------------------------

{
  const a = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload(), worldGraph())
  const b = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload(), worldGraph())
  const da = a.nodes.find((n) => n.id === 'dom_a1').position
  const db = b.nodes.find((n) => n.id === 'dom_a1').position
  assert.deepStrictEqual(da, db, 'DomainCandidate position must not depend on call order/time')
  assert.strictEqual(a.edges.length, b.edges.length, 'reprocessing the same graph never duplicates edges')
}

// ---- 20. WORLD-UI-001: confirmed dynamic Domain is not drawn as forming ----

{
  const confirmed = domainCandidate({ id: 'dom_c3', label: 'Branding', lifecycle: 'CONFIRMED' })
  const graph = worldGraph({ domains: [domainCandidate(), confirmed] })
  const scene = mergeRuntimeNodes(universeScene(), nav(), universeView([candidate()]), payload(), graph)
  const forming = scene.nodes.find((n) => n.id === 'dom_a1')
  const mine = scene.nodes.find((n) => n.id === 'dom_c3')
  assert.strictEqual(forming.provisional, true, 'a CANDIDATE domain still reads as forming')
  assert.strictEqual(mine.provisional, false, 'a CONFIRMED domain must not carry the 形成中 treatment')
  assert.strictEqual(mine.dynamicDomain, true, 'but it stays distinguishable from a static seed Galaxy')
  assert.ok(!scene.nodes.find((n) => n.id === 'domain.marketing').dynamicDomain, 'seed Galaxy is never dynamic')
}

console.log('knowledge-merge checks passed')
