// Personal Universe review UX (UX-PERSONAL-UNIVERSE-SEARCH-001).
//   npm run check:review-ux
// Transpiled with the project's TypeScript like the other check scripts, so it
// runs on Node 20 (--experimental-strip-types needs Node >= 22.6).
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { createRequire } from 'node:module'
import ts from 'typescript'

const out = fs.mkdtempSync(path.join(os.tmpdir(), 'sai-review-ux-'))
const src = path.resolve(import.meta.dirname, '../src/features/knowledge-universe/candidateReview.ts')
fs.writeFileSync(path.join(out, 'candidateReview.js'), ts.transpileModule(fs.readFileSync(src, 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText)
const { candidateLabel, candidateNames, groupReviewCandidates, needsReviewContext } =
  createRequire(import.meta.url)(path.join(out, 'candidateReview.js'))

const concept = (id, name, origin = 'USER_STATEMENT') => ({
  id,
  kind: 'CONCEPT',
  status: 'CANDIDATE',
  title: name,
  payload: { id: `concept.${name}`, canonical_name: name },
  provenance: { origin },
})
const relation = (id, source_ref, target_ref, origin = 'ASSISTANT_INFERENCE') => ({
  id,
  kind: 'RELATION',
  status: 'CANDIDATE',
  title: `${source_ref} RELATED_TO ${target_ref}`,
  payload: { source_ref, target_ref, relation_type: 'RELATED_TO' },
  provenance: { origin },
})

const rows = [
  concept('cand_111111111111', '核心路徑'),
  concept('cand_222222222222', '微小進步'),
  relation('r1', 'cand_111111111111', 'cand_222222222222'),
  relation('r2', 'cand_111111111111', 'cand_333333333333'),
  relation('r3', 'cand_111111111111', 'cand_444444444444'),
]
const names = candidateNames(rows)
assert.equal(names.get('cand_111111111111'), '核心路徑')
assert.equal(candidateLabel(rows[2], names, false), '核心路徑與微小進步的關聯')
assert.equal(candidateLabel(rows[3], names, false), '核心路徑與未命名概念的關聯')
assert.equal(needsReviewContext(rows[2], names), true) // Sai inference is not a user fact.
assert.equal(needsReviewContext(rows[3], names), true) // Opaque endpoint.
const groups = groupReviewCandidates(rows, false, names)
assert.equal(groups.length, 4)
assert.deepEqual(groups[3].candidates.map((item) => item.id), ['r2', 'r3'])
assert.equal(rows[3].status, 'CANDIDATE') // Visual grouping never decides or mutates.
assert.equal(candidateLabel(relation('self', 'cand_111111111111', 'cand_111111111111'), names, false), '核心路徑：指向自身的關聯提案')
console.log('Personal Universe review UX checks passed')
