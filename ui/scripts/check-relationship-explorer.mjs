// Pure Knowledge Relationship Explorer checks; all mutations are cloned MOCK
// inputs. The existing seed is read once and never written or regenerated.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { createRequire } from 'node:module'
import ts from 'typescript'

const sourceDir = path.resolve(import.meta.dirname, '../src/features/knowledge-universe/adapter')
const temporaryRoot = path.resolve(os.tmpdir())
const out = fs.mkdtempSync(path.join(temporaryRoot, 'sai-relationship-check-'))
const require = createRequire(import.meta.url)
let checks = 0
const check = (condition, message) => { assert.ok(condition, message); checks++ }
const equal = (actual, expected, message) => { assert.deepEqual(actual, expected, message); checks++ }
function freeze(value) {
  if (value && typeof value === 'object' && !Object.isFrozen(value)) {
    Object.freeze(value)
    for (const item of Object.values(value)) freeze(item)
  }
  return value
}
const clone = (value) => structuredClone(value)
const idSet = (rows) => rows.map((row) => row.id).sort()
const originalFetch = globalThis.fetch
globalThis.fetch = () => { throw new Error('Pure adapter attempted a forbidden runtime/network request') }

try {
  for (const name of ['relationshipExplorer', 'relationshipDemo']) {
    const content = fs.readFileSync(path.join(sourceDir, `${name}.ts`), 'utf8')
    const compiled = ts.transpileModule(content, {
      compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
    }).outputText
    fs.writeFileSync(path.join(out, `${name}.js`), compiled)
  }
  const adapter = require(path.join(out, 'relationshipExplorer.js'))
  const demo = require(path.join(out, 'relationshipDemo.js'))
  const bundle = freeze(demo.relationshipDemoBundle)
  const before = JSON.stringify(bundle)
  const center = 'concept.mock.scarcity'
  const trust = 'concept.mock.trust'
  const first = adapter.neighborhood(bundle, center, { hops: 1 })
  const second = adapter.neighborhood(bundle, center, { hops: 2 })

  equal(idSet(first.concepts), [center, 'concept.mock.purchase_intention'].sort(), 'one hop hides second-hop trust')
  equal(idSet(second.concepts), [center, 'concept.mock.purchase_intention', trust].sort(), 'explicit two hops includes trust')
  equal(first.relations.length, 1, 'one-hop edge count')
  equal(second.relations.length, 2, 'two-hop edge count')
  check(!second.relations.some((row) => row.id === 'relation.mock.candidate'), 'candidate proposal never enters ordinary graph')
  check(second.issues.some((row) => row.code === 'UNCONFIRMED_CONCEPT' && row.recordId === 'relation.mock.candidate'), 'excluded candidate Relation record remains inspectable through issue')
  equal(first.relations[0].source_ref, center, 'recorded direction retained')
  equal(first.relations[0].status, 'HYPOTHESIZED', 'raw status remains independent')
  equal(first.relations[0].strength, 0.72, 'recorded strength retained')
  equal(first.relations[0].confidence, undefined, 'absent confidence never supplied by strength')
  equal(second.relations[1].confidence, null, 'explicit null confidence remains unknown')
  equal(second.relations[1].notes, null, 'missing explanation not generated')
  equal(bundle.beliefs, undefined, 'no Belief invented')

  const common = adapter.evidenceForClaim(bundle, 'claim.mock.common')
  equal(common.length, 2, 'common view has two recorded Evidence rows')
  check(common.every((row) => row.validProof && row.evidence.stance === 'SUPPORTS'), 'both common rows are complete SUPPORTS attributions')
  equal(common.map((row) => row.source.id).sort(), ['source.mock.article', 'source.mock.video'], 'sources reached by recorded refs')
  const disputed = adapter.evidenceForClaim(bundle, 'claim.mock.disputed')
  equal(disputed.map((row) => row.evidence.stance).sort(), ['CHALLENGES', 'SUPPORTS'], 'opposed stances not flattened')
  check(disputed.every((row) => row.validProof), 'challenge is a valid attribution, not truth consensus')
  equal(adapter.claimsForConcept(bundle, center).length, 3, 'explicit and endpoint Claims deduplicate')
  equal(adapter.claimsForConcept(bundle, 'concept.mock.purchase_intention').length, 1, 'Claim object_ref is discoverable')
  equal(adapter.conceptsForSource(bundle, 'source.mock.unavailable_video'), [], 'unavailable source invents no Concepts')
  equal(adapter.neighborhood(bundle, center, { hops: 2, sourceId: 'source.mock.unavailable_video' }).concepts, [], 'unavailable source filter does not retain unrelated focus')
  const missingSource = adapter.evidenceForClaim(bundle, 'claim.mock.missing_source')[0]
  equal(missingSource.validProof, false, 'UI fixture missing-source row excluded from proof')
  check(missingSource.issues.some((item) => item.code === 'MISSING_SOURCE'), 'missing-source row has visible diagnostic')
  equal(missingSource.source, null, 'missing source not fabricated')
  check(adapter.neighborhood(bundle, 'concept.mock.candidate', { hops: 1 }).issues.some((item) => item.code === 'UNCONFIRMED_CONCEPT'), 'candidate focus is explicitly diagnosed')
  equal(adapter.claimsForConcept(bundle, 'concept.mock.candidate'), [], 'candidate contributes no confirmed Claims')
  check(!adapter.searchConcepts(bundle, '').some((item) => item.id === 'concept.mock.candidate'), 'candidate excluded from ordinary Concept discovery')

  const association = clone(bundle)
  association.claims = []; association.evidence = []
  equal(idSet(adapter.conceptsForSource(association, 'source.mock.video')), [center], 'source_refs preserve association without Evidence')
  equal(adapter.claimsForConcept(association, center), [], 'association does not invent supporting Claim')
  equal(adapter.evidenceForClaim(association, 'claim.mock.common')[0].validProof, false, 'missing Claim provides no proof')

  equal(adapter.searchConcepts(bundle, 'ＬＩＭＩＴＥＤ　ＡＶＡＩＬＡＢＩＬＩＴＹ')[0].id, center, 'Unicode width/case aliases search')
  equal(adapter.searchConcepts(bundle, '有限供應', demo.relationshipDemoLabels('zh-TW'))[0].id, center, 'presentation overlay searchable without canonical translation fields')
  equal(adapter.searchConcepts(bundle, '稀缺', demo.relationshipDemoLabels('en'))[0].id, center, 'English UI can search explicitly recorded Chinese alias')
  equal(adapter.searchConcepts(bundle, 'scarcity', demo.relationshipDemoLabels('zh-TW'))[0].id, center, 'Chinese UI can search original English expression')
  const metadataAlias = clone(bundle)
  metadataAlias.concepts[0].metadata.aliases = ['inventory pressure']
  equal(adapter.searchConcepts(metadataAlias, 'Inventory Pressure')[0].id, center, 'recorded metadata aliases supported')
  equal(adapter.searchConcepts(bundle, 'no matching expression'), [], 'search absence does not invent a Concept')
  const other = clone(bundle); other.scope.id = 'workspace.mock-other'
  check(adapter.scopeEntityKey(bundle, center) !== adapter.scopeEntityKey(other, center), 'identical IDs in separate scopes remain separate')
  const otherBundle = clone(bundle); otherBundle.id = 'bundle.mock.other'
  check(adapter.scopeEntityKey(bundle, center) !== adapter.scopeEntityKey(otherBundle, center), 'bundle boundary is part of key')
  const colliding = clone(bundle); colliding.scope.id = 'a:b'; colliding.id = 'c'
  const collidingOther = clone(bundle); collidingOther.scope.id = 'a'; collidingOther.id = 'b:c'
  check(adapter.scopeEntityKey(colliding, center) !== adapter.scopeEntityKey(collidingOther, center), 'tuple encoding avoids separator collisions')
  const noScope = clone(bundle); delete noScope.scope
  equal(JSON.parse(adapter.scopeEntityKey(noScope, center)).slice(0, 2), [null, null], 'unknown ownership stays unknown')
  check(adapter.neighborhood(noScope, center, { hops: 1 }).issues.some((item) => item.code === 'MISSING_SCOPE'), 'missing scope is visible')
  check(adapter.evidenceForClaim(noScope, 'claim.mock.common').every((row) => !row.validProof), 'unscoped paths cannot claim complete attribution')
  const kernelScope = clone(bundle); kernelScope.scope.kind = 'kernel'
  check(adapter.evidenceForClaim(kernelScope, 'claim.mock.common').every((row) => !row.validProof), 'Kernel cannot silently own Knowledge content')
  const emptyScope = clone(bundle); emptyScope.scope.id = '   '
  check(adapter.evidenceForClaim(emptyScope, 'claim.mock.common').every((row) => !row.validProof), 'whitespace ownership is unavailable, not default Workspace')
  const emptyBundleId = clone(bundle); emptyBundleId.id = ' '
  check(adapter.evidenceForClaim(emptyBundleId, 'claim.mock.common').every((row) => !row.validProof), 'blank bundle identity cannot supply complete attribution')
  const crossScope = clone(bundle)
  crossScope.relations.push({ id: 'relation.mock.cross_scope', source_ref: center, target_ref: adapter.scopeEntityKey(other, trust), relation_type: 'RELATED_TO', status: 'UNKNOWN' })
  check(!adapter.neighborhood(crossScope, center, { hops: 2 }).relations.some((item) => item.id === 'relation.mock.cross_scope'), 'no cross-scope ref resolver invented')

  const malformed = clone(bundle)
  malformed.claims[0].evidence_refs.push('evidence.mock.absent')
  malformed.concepts[0].source_refs.push('source.mock.absent')
  malformed.concepts[0].claim_refs.push('claim.mock.absent')
  malformed.evidence[0].stance = 'UNRECOGNIZED'
  malformed.relations[0].status = 'UNRECOGNIZED'
  malformed.relations.push({ id: 'relation.mock.dangling', source_ref: center, target_ref: 'concept.mock.absent', relation_type: 'RELATED_TO' })
  const badRows = adapter.evidenceForClaim(malformed, 'claim.mock.common')
  check(badRows.some((row) => row.issues.some((item) => item.code === 'MISSING_EVIDENCE') && !row.validProof), 'missing Evidence remains a diagnostic row')
  check(badRows.some((row) => row.issues.some((item) => item.code === 'UNKNOWN_STANCE') && !row.validProof), 'unknown stance not normalized to SUPPORTS')
  equal(badRows[0].evidence.stance, 'UNRECOGNIZED', 'raw unknown stance preserved')
  const malformedView = adapter.neighborhood(malformed, center, { hops: 2 })
  for (const code of ['MISSING_SOURCE', 'MISSING_CLAIM', 'UNKNOWN_RELATION_STATUS', 'MISSING_RELATION_ENDPOINT']) {
    check(malformedView.issues.some((item) => item.code === code), `${code} visible`)
  }
  check(!malformedView.relations.some((item) => item.id === 'relation.mock.dangling'), 'no dangling drawn edge')
  equal(malformedView.relations[0].status, 'UNRECOGNIZED', 'unknown status remains raw, not confirmation')
  const candidateProof = clone(bundle); candidateProof.concepts[0].metadata.candidate = true
  check(adapter.evidenceForClaim(candidateProof, 'claim.mock.common').every((row) => !row.validProof && row.issues.some((item) => item.code === 'UNCONFIRMED_CONCEPT')), 'candidate endpoint cannot provide confirmed proof')
  equal(adapter.conceptsForSource(candidateProof, 'source.mock.video').some((item) => item.id === center), false, 'candidate source association excluded from ordinary graph')
  const missingClaimConcept = clone(bundle); missingClaimConcept.claims[0].subject_ref = 'concept.mock.absent'
  check(adapter.evidenceForClaim(missingClaimConcept, 'claim.mock.common').every((row) => !row.validProof && row.issues.some((item) => item.code === 'MISSING_ENDPOINT')), 'missing Claim Concept endpoint is not complete proof')

  // Prefixes are conventions, and undecided lifecycle comes from recorded status.
  for (const status of ['CANDIDATE', 'OBSERVED', 'UNCONFIRMED', 'PROPOSED', 'PROVISIONAL', 'REJECTED']) {
    const undecided = clone(bundle)
    undecided.concepts[0].status = status
    delete undecided.concepts[0].metadata.candidate
    freeze(undecided)
    check(!adapter.searchConcepts(undecided, '').some((item) => item.id === center), `${status} Concept excluded from ordinary search`)
    check(!adapter.conceptsForSource(undecided, 'source.mock.video').some((item) => item.id === center), `${status} Concept excluded from source association`)
    equal(adapter.neighborhood(undecided, center, { hops: 2 }).concepts, [], `${status} Concept excluded from neighborhood`)
    check(adapter.evidenceForClaim(undecided, 'claim.mock.common').every((row) => !row.validProof && row.issues.some((item) => item.code === 'UNCONFIRMED_CONCEPT')), `${status} endpoint excluded from complete attribution`)
    const undecidedClaim = clone(bundle)
    undecidedClaim.claims[0].status = status
    freeze(undecidedClaim)
    check(adapter.evidenceForClaim(undecidedClaim, 'claim.mock.common').every((row) => !row.validProof && row.issues.some((item) => item.code === 'UNCONFIRMED_CLAIM')), `${status} Claim excluded from complete attribution`)
  }
  const adopted = clone(bundle); adopted.concepts[0].status = 'CONFIRMED'; adopted.claims[0].status = 'CONFIRMED'
  check(adapter.evidenceForClaim(adopted, 'claim.mock.common').every((row) => row.validProof), 'CONFIRMED allows matching attribution without authority upgrade')
  equal(adopted.sources[0].metadata.authority, 'UNKNOWN', 'human adoption is not verification')

  for (const ref of ['not-an-existing-object', adapter.scopeEntityKey(other, trust)]) {
    const unresolved = clone(bundle); unresolved.claims[0].subject_ref = ref
    freeze(unresolved)
    check(adapter.evidenceForClaim(unresolved, 'claim.mock.common').every((row) => !row.validProof && row.issues.some((item) => item.code === 'MISSING_ENDPOINT' && item.ref === ref)), 'unresolved arbitrary or cross-scope Claim endpoint excluded')
  }
  const arbitraryDuplicate = clone(bundle)
  arbitraryDuplicate.concepts[0].id = 'scarcity'
  arbitraryDuplicate.claims[0].subject_ref = 'scarcity'
  arbitraryDuplicate.concepts.push(clone(arbitraryDuplicate.concepts[0]))
  check(adapter.evidenceForClaim(arbitraryDuplicate, 'claim.mock.common').every((row) => !row.validProof && row.issues.some((item) => item.code === 'MISSING_ENDPOINT' && item.ref === 'scarcity')), 'duplicate non-prefixed endpoint is ambiguous, not first-match resolved')
  const arbitraryValid = clone(bundle)
  arbitraryValid.concepts[0].id = 'scarcity'
  arbitraryValid.claims[0].subject_ref = 'scarcity'
  check(adapter.evidenceForClaim(arbitraryValid, 'claim.mock.common').every((row) => row.validProof), 'legitimate unique arbitrary Concept ID remains valid')
  const nonConceptEndpoint = clone(bundle)
  nonConceptEndpoint.claims[0].object_ref = 'source.mock.article'
  check(adapter.evidenceForClaim(nonConceptEndpoint, 'claim.mock.common').every((row) => row.validProof), 'legitimate non-Concept endpoint resolves globally within bundle')
  const misleadingPrefix = clone(bundle)
  misleadingPrefix.sources[0].id = 'concept.mock.actually_source'
  misleadingPrefix.claims[0].object_ref = misleadingPrefix.sources[0].id
  misleadingPrefix.evidence[0].source_ref = misleadingPrefix.sources[0].id
  check(adapter.evidenceForClaim(misleadingPrefix, 'claim.mock.common').every((row) => row.validProof), 'prefix does not impose a new endpoint type contract')

  const duplicate = clone(bundle); duplicate.concepts.push(clone(duplicate.concepts[1]))
  const duplicateView = adapter.neighborhood(duplicate, center, { hops: 2 })
  check(duplicateView.issues.some((item) => item.code === 'DUPLICATE_ID'), 'duplicate ID is ambiguity')
  check(!duplicateView.concepts.some((item) => item.id === 'concept.mock.purchase_intention'), 'duplicate ID not resolved by first match')
  const numeric = clone(bundle); numeric.relations[0].confidence = 0.25
  const numericRow = adapter.neighborhood(numeric, center, { hops: 1 }).relations[0]
  equal([numericRow.status, numericRow.strength, numericRow.confidence], ['HYPOTHESIZED', 0.72, 0.25], 'explicit numeric confidence remains separate from strength/status')

  const cyclic = clone(bundle)
  cyclic.relations.push({ id: 'relation.mock.cycle', source_ref: trust, target_ref: center, relation_type: 'RELATED_TO', status: 'UNKNOWN' })
  const cyclicView = adapter.neighborhood(cyclic, center, { hops: 2 })
  equal(new Set(cyclicView.concepts.map((item) => item.id)).size, cyclicView.concepts.length, 'cycle does not duplicate nodes')
  equal(new Set(cyclicView.relations.map((item) => item.id)).size, cyclicView.relations.length, 'cycle does not duplicate edges')
  const reversed = adapter.neighborhood(bundle, trust, { hops: 2 })
  equal(reversed.concepts.length, 3, 'undirected discovery traverses incoming relations')
  equal(reversed.relations[0].source_ref, center, 'undirected discovery never reverses recorded edges')
  const capped = adapter.neighborhood(bundle, center, { hops: 2, limit: 1 })
  equal([capped.concepts.length, capped.totalConcepts, capped.hiddenConcepts, capped.truncated], [1, 3, 2, true], 'cap discloses omitted nodes')
  equal([capped.relations.length, capped.totalRelations, capped.hiddenRelations], [0, 2, 2], 'hidden edges disclosed, never drawn dangling')
  const large = clone(bundle)
  for (let n = 0; n < 22; n++) {
    const id = `concept.mock.large_${n}`
    large.concepts.push({ id, canonical_name: `MOCK ${n}`, domains: ['MOCK Marketing'] })
    large.relations.push({ id: `relation.mock.large_${n}`, source_ref: center, target_ref: id, relation_type: 'RELATED_TO', status: 'UNKNOWN' })
  }
  const bounded = adapter.neighborhood(large, center, { hops: 1, limit: 999 })
  equal(bounded.concepts.length, 18, 'absolute 18-node cap enforced')
  equal(bounded.hiddenConcepts, bounded.totalConcepts - 18, 'large omission count exact')
  check(bounded.relations.every((edge) => bounded.concepts.some((node) => node.id === edge.source_ref) && bounded.concepts.some((node) => node.id === edge.target_ref)), 'all displayed edges have displayed endpoints')
  equal(adapter.neighborhood(bundle, center, { hops: 2, domainId: 'MOCK Marketing' }).concepts.length, 2, 'domain filter restricts traversal')
  equal(adapter.neighborhood(bundle, center, { hops: 2, query: 'scarcity' }).concepts.length, 1, 'query filter restricts nodes')
  equal(adapter.neighborhood(bundle, center, { hops: 2, sourceId: 'source.mock.video' }).concepts.length, 3, 'source filter includes valid Claim Evidence paths')
  equal(adapter.buildExplorerView(bundle, center, { hops: 1, maxNodes: 1 }).concepts.length, 1, 'UI wrapper honors cap')

  // Exact pre-existing seed mismatches. Never fix/re-export the input here.
  const seedPath = path.resolve(sourceDir, '../../../generated/knowledge.bundle.json')
  const seedBytes = fs.readFileSync(seedPath)
  const seed = freeze(JSON.parse(seedBytes).bundle)
  for (const [claimId, evidenceId, actualClaimId] of [
    ['claim.scarcity_purchase_intention', 'evidence.personal_flash_sale_mixed', 'claim.manipulation_reduces_trust'],
    ['claim.manipulation_reduces_trust', 'evidence.review_challenges_broad_scarcity', 'claim.scarcity_purchase_intention'],
  ]) {
    const row = adapter.evidenceForClaim(seed, claimId).find((item) => item.evidenceId === evidenceId)
    check(row && !row.validProof, `${evidenceId} excluded from mismatched Claim proof`)
    equal(row.evidence.claim_ref, actualClaimId, 'original attribution unchanged')
    check(row.issues.some((item) => item.code === 'EVIDENCE_CLAIM_MISMATCH'), 'exact seed mismatch visibly diagnosed')
    check(adapter.evidenceForClaim(seed, actualClaimId).some((item) => item.evidenceId === evidenceId && item.validProof), 'valid attribution to actual Claim remains available')
  }
  equal(fs.readFileSync(seedPath), seedBytes, 'generated seed bytes never changed')
  for (const locale of ['en', 'zh-TW']) {
    const overlay = demo.relationshipDemoLabels(locale)
    const docs = demo.relationshipDemoDocuments(locale)
    for (const source of bundle.sources) {
      check(overlay[source.id].title.includes('MOCK'), 'every localized Source title explicitly MOCK')
      check(overlay[source.id].notes.includes('MOCK'), 'every localized Source note explicitly MOCK')
      check(source.uri === null && source.metadata.authority === 'UNKNOWN', 'no fake URL or authority upgrade')
    }
    check(docs['source.mock.video'].content.startsWith('MOCK'), 'synthetic transcript visibly MOCK')
    check(docs['source.mock.article'].content.startsWith('MOCK'), 'synthetic article visibly MOCK')
    equal([docs['source.mock.unavailable_video'].available, docs['source.mock.unavailable_video'].content], [false, ''], 'no unavailable transcript fabricated')
    freeze(overlay); freeze(docs)
    for (let count = 0; count < 3; count++) adapter.neighborhood(bundle, center, { hops: 2, labels: overlay })
  }
  equal(JSON.stringify(bundle), before, 'deep-frozen inputs unchanged after all exploration')
  console.log(`Relationship Explorer: ${checks} checks PASS (pure adapter; explicit MOCK fixtures; seed read-only; no runtime/model calls).`)
} finally {
  globalThis.fetch = originalFetch
  // Only remove the exact temporary directory created above, within tmp.
  if (path.resolve(out).startsWith(`${temporaryRoot}${path.sep}`)) fs.rmSync(out, { recursive: true, force: true })
}
