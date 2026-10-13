const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const root = path.resolve(__dirname, '../../..');
const ts = require(path.join(root, 'ui/node_modules/typescript'));
const oldTsLoader = require.extensions['.ts'];
require.extensions['.ts'] = (module, filename) => {
 if (!filename.startsWith(path.join(root, 'ui/src/features/knowledge-universe/adapter'))) throw new Error('Unexpected TS module');
 const code = ts.transpileModule(fs.readFileSync(filename, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
 module._compile(code, filename);
};
try {
 const demo = require(path.join(root, 'ui/src/features/knowledge-universe/adapter/relationshipDemo.ts'));
 const projection = require(path.join(root, 'ui/src/features/knowledge-universe/adapter/relationshipExplorer.ts'));
 const bundle = demo.relationshipDemoBundle;
 const seed = JSON.parse(fs.readFileSync(path.join(root, 'ui/src/generated/knowledge.bundle.json'), 'utf8')).bundle;
 const rows = b => b.claims.map(claim => ({ claimId: claim.id, evidenceRefs: claim.evidence_refs, contextRefs: claim.context_refs || [], rows: projection.evidenceForClaim(b, claim.id).map(row => ({ evidenceId: row.evidenceId, ownClaimRef: row.evidence?.claim_ref, sourceRef: row.evidence?.source_ref, stance: row.evidence?.stance, completeRecordedAttribution: row.validProof, issues: row.issues })) }));
 const record = {
  label: 'Actual read-only UI fixture definitions and projection; MOCK only; report evidence, not a Knowledge authority store',
  modeScope: bundle.scope, bundleId: bundle.id,
  sources: bundle.sources,
  documents: { en: demo.relationshipDemoDocuments('en'), 'zh-TW': demo.relationshipDemoDocuments('zh-TW') },
  concepts: bundle.concepts.map(c => ({ id: c.id, status: c.status, sourceRefs: c.source_refs || [], claimRefs: c.claim_refs || [], aliases: c.aliases || [], metadata: c.metadata })),
  relations: bundle.relations,
  claimAttributions: rows(bundle),
  sourceAssociations: bundle.sources.map(s => ({ id: s.id, associatedConceptIds: projection.conceptsForSource(bundle, s.id).map(c => c.id), boundary: 'Association is not verification or support by itself' })),
  oneHop: projection.neighborhood(bundle, 'concept.mock.scarcity', { hops: 1 }).concepts.map(c => c.id),
  twoHop: projection.neighborhood(bundle, 'concept.mock.scarcity', { hops: 2 }).concepts.map(c => c.id),
  existingExampleAttributions: rows(seed),
  implementationHashes: ['RelationshipExplorer.tsx', 'adapter/relationshipExplorer.ts', 'adapter/relationshipDemo.ts'].map(f => ({ file: 'ui/src/features/knowledge-universe/' + f, sha256: crypto.createHash('sha256').update(fs.readFileSync(path.join(root, 'ui/src/features/knowledge-universe', f))).digest('hex') })),
  runtimeCalls: 0, dataWrites: 'Reports only; no canonical Knowledge or Runtime write'
 };
 fs.writeFileSync(path.join(__dirname, 'evidence/005-final/source-comparison.json'), JSON.stringify(record, null, 2));
 console.log(`Captured ${record.claimAttributions.length} MOCK Claim attribution paths, ${record.existingExampleAttributions.length} example paths, scoped source documents and implementation hashes`);
} finally { require.extensions['.ts'] = oldTsLoader; }
