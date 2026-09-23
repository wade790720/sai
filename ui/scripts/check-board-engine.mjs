// Checks for the 3D board's playback engine (ui/src/features/board3d).
//
// The engine is plain TypeScript with a caller-supplied clock, so it can be
// exercised without a browser. There is no JS test runner in this project and
// this is not worth adding one for: the three files are transpiled in memory
// with the TypeScript compiler that is already a dependency, then driven with
// a fake clock.
//
//   npm run check:board
import assert from 'node:assert'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { createRequire } from 'node:module'
import ts from 'typescript'

const src = path.resolve(import.meta.dirname, '../src/features/board3d')
const out = fs.mkdtempSync(path.join(os.tmpdir(), 'sai-board-'))
for (const f of ['boardModel', 'runTimeline', 'boardEngine', 'boardDecor']) {
  const js = ts.transpileModule(fs.readFileSync(path.join(src, `${f}.ts`), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText
  fs.writeFileSync(path.join(out, `${f}.js`), js)
}
const require = createRequire(import.meta.url)
const { BoardEngine } = require(path.join(out, 'boardEngine.js'))
const { stepsForRun } = require(path.join(out, 'runTimeline.js'))
const { TRACES, CHIPS, BOARD, traceById, chipById } = require(path.join(out, 'boardModel.js'))
const { leadsFor, passivesFor, PASSIVE } = require(path.join(out, 'boardDecor.js'))


let seq = 0
const ev = (run, type, meta = {}, ts = '2026-09-22T01:00:00+00:00') => ({
  event_id: `e${run}-${seq}`, run_id: run, event_type: type, timestamp: ts, sequence: ++seq, safe_metadata: meta,
})
const fallbackRun = (run) => {
  seq = 0
  return [
    ev(run, 'core.request.received'),
    ev(run, 'core.context.assembled'),
    ev(run, 'core.capability.selected'),
    ev(run, 'model.routing.started'),
    ev(run, 'model.provider.selected', { provider: 'anthropic', model: 'claude-sonnet-5' }),
    ev(run, 'model.request.started', { provider: 'anthropic' }),
    ev(run, 'model.request.failed', { provider: 'anthropic', error_code: 'BILLING_REQUIRED', latency_ms: 580 }),
    ev(run, 'model.provider.selected', { provider: 'openai', model: 'gpt-5.6-terra' }),
    ev(run, 'model.request.started', { provider: 'openai' }),
    ev(run, 'model.request.failed', { provider: 'openai', error_code: 'BILLING_REQUIRED', latency_ms: 1590 }),
    ev(run, 'model.provider.selected', { provider: 'qwen', model: 'qwen-plus-latest' }),
    ev(run, 'model.request.started', { provider: 'qwen' }),
    ev(run, 'model.request.completed', { provider: 'qwen', model: 'qwen-plus-latest', latency_ms: 1100 }),
    ev(run, 'core.response.started'),
    ev(run, 'core.response.completed'),
    ev(run, 'core.run.degraded'),
    ev(run, 'core.run.completed'),
  ]
}

// 1. every trace a step can name really exists, and every chip it names too
const run = fallbackRun('r1')
for (const s of stepsForRun(run)) {
  if (s.trace) assert(traceById.has(s.trace), `missing trace ${s.trace}`)
  assert(chipById.has(s.chip), `missing chip ${s.chip}`)
  for (const o of s.also) { assert(chipById.has(o.chip)); if (o.trace) assert(traceById.has(o.trace), o.trace) }
}
for (const t of TRACES) { assert(chipById.has(t.from) && chipById.has(t.to), t.id) }

// 2. initial poll of finished history animates nothing
let e = new BoardEngine()
e.feed(run, 0, Date.parse('2026-09-22T01:00:05Z'), true)
assert.strictEqual(e.advance(10), false)
assert.deepStrictEqual(e.snapshot().phases, {})
assert.strictEqual(e.snapshot().lastRun.provider, 'qwen')

// 3. a new run plays in order and ends with the right chip states
e = new BoardEngine()
e.feed([], 0, 0, true)
e.feed(run, 1000, 0)
const seen = []
let t = 1000
let endedAt = null
const atEnd = {}
for (let i = 0; i < 400; i++, t += 50) {
  if (e.advance(t)) {
    const c = e.snapshot().current
    if (c && seen[seen.length - 1] !== c.eventType) seen.push(c.eventType)
    if (c && c.eventType === 'core.run.completed' && endedAt === null) {
      endedAt = t
      for (const id of ['provider:anthropic', 'provider:openai', 'provider:qwen', 'provider:kimi', 'response', 'out']) atEnd[id] = e.visual(id, t + 100)
    }
  }
}
assert(endedAt !== null, 'run never completed')
assert.strictEqual(seen[0], 'core.request.received')
assert.strictEqual(seen[seen.length - 1], 'core.run.completed')
assert.strictEqual(e.snapshot().mode, 'idle')
const at = endedAt + 100
const v = (id) => atEnd[id].phase
assert.strictEqual(v('provider:anthropic'), 'failed')
assert.strictEqual(v('provider:openai'), 'failed')
assert.strictEqual(v('provider:qwen'), 'done')
assert.strictEqual(v('response'), 'degraded')       // fell back -> amber, not green
assert.strictEqual(v('out'), 'done')
assert.strictEqual(v('provider:kimi'), 'idle')      // never touched
assert(atEnd['provider:qwen'].glow > 0.6, 'just-finished chip should still glow')

// 4. glow fades, then the chip returns to idle
assert.strictEqual(e.visual('provider:qwen', t).phase, 'idle')   // faded out by the end of the loop
assert.strictEqual(e.visual('provider:anthropic', t).phase, 'failed') // failure stays until the next run

// 5. a run still in flight holds its frontier active
e = new BoardEngine()
e.feed([], 0, 0, true)
seq = 0
const partial = fallbackRun('r2').slice(0, 6)
e.feed(partial, 100, 0)
for (let x = 100; x < 6000; x += 50) e.advance(x)
assert.strictEqual(e.visual('provider:anthropic', 6000).phase, 'active')
assert.strictEqual(e.snapshot().mode, 'live')
assert.strictEqual(e.visual('context', 6000).phase, 'done')

// 6. opening the page mid-run catches up instantly
e = new BoardEngine()
e.feed(partial.map((x) => ({ ...x, timestamp: '2026-09-22T01:00:00+00:00' })), 0, Date.parse('2026-09-22T01:00:10Z'), true)
e.advance(1); e.advance(2)
assert.strictEqual(e.visual('provider:anthropic', 2).phase, 'active')

// 7. replay re-runs the last run
e = new BoardEngine()
e.feed(run, 0, Date.parse('2026-09-22T01:00:05Z'), true)
assert(e.replay(0))
for (let x = 0; x < 20000; x += 50) e.advance(x)
assert.strictEqual(e.visual('provider:qwen', 19950).phase === 'done' || e.visual('provider:qwen', 19950).phase === 'idle', true)

// 8. packets exist mid-flight and stay within 0..1
e = new BoardEngine(); e.feed([], 0, 0, true); e.feed(fallbackRun('r3'), 0, 0)
e.advance(0); e.advance(10)
const pk = e.packets(200)
assert(pk.length >= 1 && pk.every((p) => p.u >= 0 && p.u <= 1))

// 9. a second poll with the same events adds nothing
e = new BoardEngine(); e.feed([], 0, 0, true); e.feed(run, 0, 0); e.feed(run, 10, 0)
let n = 0; for (let x = 0; x < 20000; x += 50) { if (e.advance(x)) n++ }
const once = n
e = new BoardEngine(); e.feed([], 0, 0, true); e.feed(run, 0, 0)
n = 0; for (let x = 0; x < 20000; x += 50) { if (e.advance(x)) n++ }
assert.strictEqual(once, n)

// 10. `lit` (MAP-3D-002 demand rendering): dark board -> no frames asked
e = new BoardEngine(); e.feed([], 0, 0, true)
assert.strictEqual(e.lit, false, 'a fresh, idle board asks for no frames')
e.feed(run, 0, 0); e.advance(0); e.advance(10)
assert.strictEqual(e.lit, true, 'a run in flight keeps the canvas rendering')

// 11. render-only detail (boardDecor): leads outside the body, passives
//     deterministic and clear of every chip, trace and each other
for (const c of CHIPS) {
  const leads = leadsFor(c)
  assert.strictEqual(leads.length, c.pins * 2)
  for (const l of leads) assert.ok(Math.abs(l.x - c.x) > c.w / 2 || Math.abs(l.z - c.z) > c.d / 2, `${c.id} lead outside body`)
}
const pa = passivesFor(CHIPS, TRACES, BOARD)
assert.deepStrictEqual(pa, passivesFor(CHIPS, TRACES, BOARD), 'passives are deterministic')
assert.ok(pa.length >= 20, `enough passives for density (${pa.length})`)
for (const p of pa) {
  for (const c of CHIPS) assert.ok(!(Math.abs(p.x - c.x) < c.w / 2 + 0.3 && Math.abs(p.z - c.z) < c.d / 2 + 0.3), `passive clear of ${c.id}`)
  assert.ok(Math.abs(p.x) < BOARD.w / 2 && Math.abs(p.z) < BOARD.d / 2, 'passive on the board')
}
for (let i = 0; i < pa.length; i++) for (let j = i + 1; j < pa.length; j++) assert.ok(Math.hypot(pa[i].x - pa[j].x, pa[i].z - pa[j].z) > PASSIVE.l, 'passives do not overlap')

console.log('engine checks passed;', CHIPS.length, 'chips,', TRACES.length, 'traces,', pa.length, 'passives')

fs.rmSync(out, { recursive: true, force: true })
