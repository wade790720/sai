// Checks for WORLD-001D's deterministic "why" text (ui/src/features/knowledge-universe/worldExplain.ts).
// Same transpile-and-drive approach as check-knowledge-merge.mjs.
//
//   node scripts/check-world-explain.mjs
import assert from 'node:assert'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { createRequire } from 'node:module'
import ts from 'typescript'

const src = path.resolve(import.meta.dirname, '../src/features/knowledge-universe')
const out = fs.mkdtempSync(path.join(os.tmpdir(), 'sai-world-explain-'))
const js = ts.transpileModule(fs.readFileSync(path.join(src, 'worldExplain.ts'), 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText
fs.writeFileSync(path.join(out, 'worldExplain.js'), js)
const require = createRequire(import.meta.url)
const {
  selfOriginLabel,
  selfWhyText,
  domainStatusLabel,
  domainWhyText,
  placementWhyText,
  unassignedText,
} = require(path.join(out, 'worldExplain.js'))

// ---- Self ------------------------------------------------------------------

assert.strictEqual(selfOriginLabel('DECLARED'), '你說過的')
assert.strictEqual(selfOriginLabel('INFERRED'), 'Sai 推測的')
assert.ok(selfWhyText({ origin: 'DECLARED' }).includes('直接'))
assert.ok(selfWhyText({ origin: 'INFERRED' }).includes('推測'))
assert.ok(!selfWhyText({ origin: 'INFERRED' }).includes('已驗證'), 'never implies external verification')
// ADR-063: a confirmed inference shapes answers; the copy must not say it is still unconfirmed.
assert.ok(selfWhyText({ origin: 'INFERRED', lifecycle: 'CANDIDATE' }).includes('尚未經過你確認'))
assert.ok(selfWhyText({ origin: 'INFERRED', lifecycle: 'CONFIRMED' }).includes('你已確認'))
assert.ok(!selfWhyText({ origin: 'INFERRED', lifecycle: 'CONFIRMED' }).includes('已驗證'))
// F-B1: an edited inference waits for a new confirmation and says so.
assert.ok(selfWhyText({ origin: 'INFERRED', lifecycle: 'CANDIDATE', supersedes: 'ctx_old' }).includes('修改過'))
assert.ok(selfWhyText({ origin: 'INFERRED', lifecycle: 'CANDIDATE', supersedes: 'ctx_old' }).includes('尚未經過你確認'))
assert.ok(selfWhyText({ origin: 'INFERRED', lifecycle: 'CONFIRMED', supersedes: 'ctx_old' }).includes('你已確認'))
// F-B1 legacy gate: a confirmation that does not prove the current claim is asked again.
const stale = selfWhyText({ origin: 'INFERRED', lifecycle: 'CONFIRMED', needs_reconfirmation: true })
assert.ok(stale.includes('再確認一次') && stale.includes('不會用在回答中') && !stale.includes('你已確認'))
assert.ok(selfWhyText({ origin: 'DECLARED', lifecycle: 'CONFIRMED', needs_reconfirmation: false }).includes('直接'))

// ---- Domain status label ----------------------------------------------------

assert.strictEqual(domainStatusLabel('CANDIDATE'), '形成中')
assert.strictEqual(domainStatusLabel('CONFIRMED'), '已確認')
assert.strictEqual(domainStatusLabel('REJECTED'), '已拒絕')

// ---- Domain why: deterministic from structured fields, no invented claims --

{
  const explicit = domainWhyText({ explicit_user_named: true, observation_count: 1, independence_groups: [] })
  assert.ok(explicit.includes('明確'), 'explicit path names itself')

  const twoIndependent = domainWhyText({ explicit_user_named: false, observation_count: 2, independence_groups: ['a', 'b'] })
  assert.ok(twoIndependent.includes('2'), 'independence count surfaced, not a fake score')

  const repeated = domainWhyText({ explicit_user_named: false, observation_count: 3, independence_groups: [] })
  assert.ok(repeated.includes('3'), 'observation count surfaced')

  const bare = domainWhyText({ explicit_user_named: false, observation_count: 1, independence_groups: [] })
  assert.ok(bare.length > 0, 'always returns SOME text, never empty')
}

// ---- Placement why: explicit / source / shared-turn, never a raw id --------

{
  const explicit = placementWhyText({ explicit: true, origin_mix: {} }, 'Design')
  assert.ok(explicit.includes('手動') && explicit.includes('Design'))

  const source = placementWhyText({ explicit: false, origin_mix: { SOURCE_GROUNDED_SIGNAL: 1 } }, 'Marketing')
  assert.ok(source.includes('來源') && source.includes('Marketing'))

  const shared = placementWhyText({ explicit: false, origin_mix: { INFERRED_CONVERSATION_SIGNAL: 1 } }, 'Product Design')
  assert.ok(shared.includes('同一次對話') && shared.includes('Product Design'))
}

// ---- unassigned never implies failure ---------------------------------------

{
  const text = unassignedText()
  assert.ok(text.includes('尚未'))
  // The text may explicitly REASSURE that this is "not a failure" (naming
  // and denying the worry beats silently avoiding the word) — what it must
  // never do is assert failure as the state itself.
  assert.ok(!text.includes('分類失敗了') && !text.includes('錯誤'), 'never asserts failure as the actual state')
  assert.ok(text.includes('不代表') || text.includes('正常'), 'reassures explicitly rather than staying silent')
}

console.log('world-explain checks passed')
