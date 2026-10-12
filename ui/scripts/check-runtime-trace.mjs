// Checks for Home's runtime circuit (WORLD-UI-003): the shared module
// registry and the RuntimeTrace projection. Fixture events use the exact
// shapes the live runtime emits (captured from a real run: two billing
// failures, then Qwen answered).
//
//   npm run check:runtime-trace
import assert from 'node:assert'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { createRequire } from 'node:module'
import ts from 'typescript'

const out = fs.mkdtempSync(path.join(os.tmpdir(), 'sai-runtime-trace-'))
const load = (rel, name) => {
  const js = ts.transpileModule(fs.readFileSync(path.resolve(import.meta.dirname, rel), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText
  fs.writeFileSync(path.join(out, `${name}.js`), js)
}
load('../src/features/runtime/moduleRegistry.ts', 'moduleRegistry')
load('../src/features/runtime/runtimeTrace.ts', 'runtimeTrace')
load('../src/features/board3d/boardModel.ts', 'boardModel')
load('../src/features/board3d/runTimeline.ts', 'runTimeline')
const require = createRequire(import.meta.url)
const { MODULES, moduleById, moduleForChip, moduleCounts } = require(path.join(out, 'moduleRegistry.js'))
const { projectTrace, summaryTokens, traceBusy, worldChanged } = require(path.join(out, 'runtimeTrace.js'))
const { CHIPS } = require(path.join(out, 'boardModel.js'))

let seq = 0
const ev = (type, md = {}, status = 'ok') => ({ run_id: 'run_1', event_type: type, status, sequence: ++seq, safe_metadata: { workspace_id: 'w', ...md } })
const PC_IDS = ['ctx_secret_1', 'ctx_secret_2', 'ctx_secret_3']
const fallbackRun = () => {
  seq = 0
  return [
    ev('core.request.received', { input_chars: 42 }),
    ev('core.capability.selected', { capability: 'GENERAL', explicit: false }),
    ev('core.context.assembled', {
      recent_turn_count: 0, personal_context_ids: PC_IDS, personal_context_categories: ['PREFERENCE', 'GOAL', 'PROJECT'],
      knowledge_used: [{ object_id: 'k1' }, { object_id: 'k2' }, { object_id: 'k3' }, { object_id: 'k4' }],
      knowledge_sources_used: ['src_1'], knowledge_types_used: ['CONCEPT'], memory_used: [],
    }),
    ev('model.routing.started', { capability: 'GENERAL', preferred_hint: 'auto' }),
    ev('model.provider.selected', { provider: 'anthropic', model: 'claude-sonnet-5', preferred_provider: 'anthropic' }),
    ev('model.request.started', { provider: 'anthropic', model: 'claude-sonnet-5' }),
    ev('model.request.failed', { provider: 'anthropic', model: 'claude-sonnet-5', error_code: 'BILLING_REQUIRED', latency_ms: 757 }, 'error'),
    ev('model.provider.selected', { provider: 'openai', model: 'gpt-5.6-terra' }),
    ev('model.request.started', { provider: 'openai', model: 'gpt-5.6-terra' }),
    ev('model.request.failed', { provider: 'openai', model: 'gpt-5.6-terra', error_code: 'BILLING_REQUIRED', latency_ms: 869 }, 'error'),
    ev('model.provider.selected', { provider: 'qwen', model: 'qwen-plus-latest' }),
    ev('model.request.started', { provider: 'qwen', model: 'qwen-plus-latest' }),
    ev('model.request.completed', { provider: 'qwen', model: 'qwen-plus-latest', latency_ms: 7948 }),
    ev('core.response.started', { provider: 'qwen', model: 'qwen-plus-latest' }),
    ev('core.response.completed', { provider: 'qwen', model: 'qwen-plus-latest', response_chars: 494, degraded: true }),
    ev('core.run.degraded', { provider: 'qwen', failure_code: 'BILLING_REQUIRED', degraded: true }, 'degraded'),
    ev('core.run.completed', { provider: 'qwen', model: 'qwen-plus-latest', degraded: true, timing_ms: 9854.9 }, 'degraded'),
  ]
}
const simpleRun = () => {
  seq = 0
  return [
    ev('core.request.received', { input_chars: 5 }),
    ev('core.capability.selected', { capability: 'GENERAL' }),
    ev('core.context.assembled', { recent_turn_count: 2, personal_context_ids: [], knowledge_used: [], knowledge_sources_used: [], memory_used: [] }),
    ev('model.routing.started', {}),
    ev('model.provider.selected', { provider: 'qwen', model: 'qwen-plus-latest' }),
    ev('model.request.started', { provider: 'qwen', model: 'qwen-plus-latest' }),
    ev('model.request.completed', { provider: 'qwen', model: 'qwen-plus-latest', latency_ms: 3100 }),
    ev('core.response.started', {}),
    ev('core.response.completed', {}),
    ev('core.run.completed', { timing_ms: 3400 }),
  ]
}
const job = (status, phases, elapsed = {}) => ({ status, phases, elapsed_ms: elapsed, current_phase: null })
const P = (status, summary = null) => ({ status, summary })

// --- 1-5: one registry, two projections ----------------------------------
for (const c of CHIPS) assert.ok(moduleForChip(c.id), `board chip ${c.id} has a registry module`)
for (const m of MODULES) {
  if (m.lifecycle !== 'available' || !m.chip) continue
  const onBoard = m.chip === 'provider:*' ? CHIPS.some((c) => c.id.startsWith('provider:')) : CHIPS.some((c) => c.id === m.chip)
  assert.ok(onBoard, `available module ${m.id} is on the /map board`)
}
for (const m of MODULES) if (m.parent) assert.ok(moduleById.get(m.parent), `${m.id} parent exists`)
// WORLD-UI-003-VERIFY-001: the /map "N 個模組" is unique registry modules on the
// board (engine variants are one module), never the raw chip count.
// WORLD-UI-003-VERIFY-001: /map says "{total} 個模組 · {standalone} 個獨立晶片" from moduleCounts.
const counts = moduleCounts(CHIPS.map((c) => c.id))
const boardModules = new Set(CHIPS.map((c) => moduleForChip(c.id).id))
assert.strictEqual(counts.total, MODULES.filter((m) => m.lifecycle === 'available').length, 'total = every available module')
assert.strictEqual(counts.standalone, boardModules.size, 'standalone = unique registry modules with a chip')
assert.strictEqual(counts.standalone, MODULES.filter((m) => m.lifecycle === 'available' && m.chip).length)
assert.strictEqual(counts.total, counts.standalone + counts.nested.length, 'every module is standalone or nested')
assert.ok(counts.standalone < CHIPS.length, 'engine chips are not counted as separate modules')
for (const m of counts.nested) {
  assert.ok(m.chip === null && moduleById.get(m.parent), `${m.id} is drawn inside a real parent`)
  assert.ok(!boardModules.has(m.id), `${m.id} has no chip of its own`)
  assert.ok(boardModules.has(m.parent), `${m.id}'s parent ${m.parent} is on the board`)
}
assert.deepStrictEqual(counts.nested.map((m) => [m.id, m.parent]), [['sources', 'knowledge']], 'Sources is nested in Knowledge')
// LIVING-004D: research now executes, so it is a real module; tool invocation still does not.
assert.ok(!MODULES.some((m) => /tool/i.test(m.id)), 'no tool module: none executes yet')
assert.strictEqual(moduleById.get('research')?.runtime, 'answer', 'research is an answer-path stage')
assert.strictEqual(moduleById.get('search')?.runtime, 'context', 'web search feeds context like a read')
assert.ok(CHIPS.some((c) => c.id === 'research') && CHIPS.some((c) => c.id === 'search'), 'both are on the /map board')

const full = projectTrace('run_1', fallbackRun(), job('SUCCEEDED', {
  growth: P('SUCCEEDED', { created_ids: ['k9', 'k10'] }),
  world: P('SUCCEEDED', { self_items_written: [{ id: 's', label: 'private label' }], domain_signals_written: [{}, {}] }),
  domain_formation: P('SUCCEEDED', { formed: [{}], placements: [] }),
}, { growth: 4300, world: 4000, domain_formation: 27 }))
for (const s of full.steps) {
  const m = moduleById.get(s.module)
  assert.ok(m, `step ${s.module} is a registry module (no invented modules)`)
  assert.ok(m.runtime !== null, `architecture-only module ${s.module} never lights`)
  assert.strictEqual(s.lane, m.runtime, `${s.module} in its registry lane`)
}
const simple = projectTrace('run_1', simpleRun(), null)
const mods = (t) => t.steps.map((s) => s.module)
assert.deepStrictEqual(mods(simple), ['request', 'capability', 'context', 'conversation', 'router', 'model', 'response'],
  'simple turn: only what was used (no knowledge/personal/sources, no background)')

// --- 6-11: truthfulness -----------------------------------------------------
const step = (t, m) => t.steps.find((s) => s.module === m)
assert.strictEqual(step(full, 'personal').count, 3, 'personal context count = recorded ids')
assert.strictEqual(step(full, 'knowledge').count, 4, 'knowledge count = recorded knowledge_used')
assert.strictEqual(step(full, 'sources').count, 1)
assert.strictEqual(step(full, 'memory'), undefined, 'empty memory_used is not shown')
assert.deepStrictEqual(full.final, { provider: 'qwen', model: 'qwen-plus-latest' }, 'final provider = the one that completed')
assert.strictEqual(full.fellBack, true)
assert.deepStrictEqual(full.attempts.map((a) => [a.provider, a.ok, a.errorCode]), [
  ['anthropic', false, 'BILLING_REQUIRED'], ['openai', false, 'BILLING_REQUIRED'], ['qwen', true, undefined]])
assert.strictEqual(simple.fellBack, false, 'no fallback shown when none happened')
assert.strictEqual(step(full, 'capability').detail, 'GENERAL')
const json = JSON.stringify(full)
for (const secret of [...PC_IDS, 'private label', 'k9', 'src_1']) assert.ok(!json.includes(secret), `trace carries no raw ids/text (${secret})`)
assert.ok(!/reason|thought|prompt|content|text/i.test(Object.keys(full).join(' ') + full.steps.map((s) => Object.keys(s).join(' ')).join(' ')),
  'no chain-of-thought / free-text fields in the trace shape')

// --- in-flight and failed answers -----------------------------------------
const partial = projectTrace('run_1', fallbackRun().slice(0, 12), null)
assert.strictEqual(partial.answer, 'running')
assert.strictEqual(step(partial, 'model').status, 'active', 'engine in flight shows active')
assert.strictEqual(step(partial, 'response'), undefined, 'response not shown before its event')
assert.ok(traceBusy(partial))
seq = 0
const failedRun = projectTrace('run_1', [
  ev('core.request.received'), ev('model.routing.started'),
  ev('model.provider.selected', { provider: 'qwen' }), ev('model.request.started', { provider: 'qwen' }),
  ev('model.request.failed', { provider: 'qwen', error_code: 'TIMEOUT' }, 'error'),
  ev('core.run.failed', { error: 'x' }, 'error'),
], null)
assert.strictEqual(failedRun.answer, 'failed')
assert.strictEqual(step(failedRun, 'model').status, 'failed')
assert.strictEqual(failedRun.final, undefined)

// --- 12-15: response-first background ---------------------------------------
const running = projectTrace('run_1', fallbackRun(), job('RUNNING', {
  growth: P('SUCCEEDED', { created_ids: [] }), world: P('RUNNING'), domain_formation: P('PENDING'),
}))
assert.strictEqual(running.answer, 'degraded', 'answer is complete (fallback) while background still runs')
assert.strictEqual(running.background, 'running')
assert.strictEqual(step(running, 'world').status, 'active')
assert.strictEqual(step(running, 'domain'), undefined, 'a phase that has not started is not shown as used')
const jobFailed = projectTrace('run_1', simpleRun(), job('FAILED', { growth: P('FAILED', { error_class: 'X' }) }))
assert.strictEqual(jobFailed.answer, 'succeeded', 'job failure never marks the answer failed')
assert.strictEqual(jobFailed.background, 'failed')
assert.strictEqual(step(jobFailed, 'growth').status, 'failed')
assert.strictEqual(projectTrace('run_1', simpleRun(), job('PENDING', { growth: P('PENDING') })).background, 'queued')

// --- 17-19: deterministic summary + replay ---------------------------------
assert.deepStrictEqual(full.changes, { knowledge: 2, selfItems: 1, signals: 2, domains: 1, placements: 0 })
assert.ok(worldChanged(full.changes))
assert.deepStrictEqual(summaryTokens(full), [
  { key: 'personal', n: 3 }, { key: 'knowledge', n: 4 }, { key: 'sources', n: 1 },
  { key: 'model', provider: 'qwen' }, { key: 'fellBack' },
  { key: 'addedKnowledge', n: 2 }, { key: 'worldUpdated' }, { key: 'seconds', s: '9.9' },
])
const quiet = projectTrace('run_1', simpleRun(), job('SUCCEEDED', {
  growth: P('SUCCEEDED', { created_ids: [] }), world: P('SUCCEEDED', { self_items_written: [], domain_signals_written: [] }),
  domain_formation: P('SUCCEEDED', { formed: [], placements: [] }),
}))
assert.deepStrictEqual(summaryTokens(quiet), [{ key: 'model', provider: 'qwen' }, { key: 'noWorldUpdate' }, { key: 'seconds', s: '3.4' }])
assert.deepStrictEqual(projectTrace('run_1', fallbackRun(), null), projectTrace('run_1', fallbackRun(), null), 'replay = same projection')
assert.strictEqual(projectTrace('run_other', fallbackRun(), null).steps.length, 0, "another run's events are ignored")
assert.ok(!traceBusy(full))

// --- RUNTIME-CHAT-002: a read lights only when a fetch really happened ------
const withRead = (...reads) => {
  const base = simpleRun()
  const [first, ...rest] = base
  const extra = reads.flatMap(([kind, host, end, md]) => [
    { ...first, event_type: 'source.read.started', safe_metadata: { kind } },
    { ...first, event_type: end, safe_metadata: { kind, host, ...md } },
  ])
  return [first, ...extra, ...rest].map((e, i) => ({ ...e, sequence: i + 1 }))
}
assert.ok(!step(projectTrace('run_1', simpleRun(), null), 'read'), 'no fetch -> no read step')
const readOk = projectTrace('run_1', withRead(['web', 'shaanpuri.com', 'source.read.completed', { read_status: 'READ', elapsed_ms: 250 }]), null)
assert.deepStrictEqual(
  { status: step(readOk, 'read').status, count: step(readOk, 'read').count, code: step(readOk, 'read').code, detail: step(readOk, 'read').detail },
  { status: 'succeeded', count: 1, code: 'READ', detail: 'shaanpuri.com' },
)
assert.ok(readOk.steps.findIndex((s) => s.module === 'read') < readOk.steps.findIndex((s) => s.module === 'context'), 'read comes before context')
assert.deepStrictEqual(summaryTokens(readOk)[0], { key: 'read', n: 1 })
const readTitle = projectTrace('run_1', withRead(['youtube', 'youtube.com', 'source.read.completed', { read_status: 'METADATA_ONLY', failure_code: 'NO_TRANSCRIPT' }]), null)
assert.strictEqual(step(readTitle, 'read').status, 'failed', 'title only is not a read')
assert.deepStrictEqual(summaryTokens(readTitle)[0], { key: 'readTitleOnly' })
const readBlocked = projectTrace('run_1', withRead(['web', '10.0.0.1', 'source.read.failed', { read_status: 'FAILED', failure_code: 'BLOCKED_ADDRESS' }]), null)
assert.strictEqual(step(readBlocked, 'read').code, 'BLOCKED_ADDRESS')
assert.deepStrictEqual(summaryTokens(readBlocked)[0], { key: 'readFailed' })
const inFlight = withRead(['web', 'slow.example', 'source.read.completed', {}]).filter((e) => !['source.read.completed', 'core.run.completed'].includes(e.event_type))
assert.strictEqual(step(projectTrace('run_1', inFlight, null), 'read').status, 'active')
const endedWithoutReadOutcome = projectTrace('run_1', [...inFlight, { run_id: 'run_1', event_type: 'core.run.failed', sequence: 999 }], null)
assert.strictEqual(step(endedWithoutReadOutcome, 'read').status, 'unknown', 'terminal failure stops activity without inventing a missing read outcome')

// SAI-UX-003: unavailable counts are not zero, and first activation order is recorded.
const unknownOutputs = projectTrace('run_1', simpleRun(), job('SUCCEEDED', {
  growth: P('SUCCEEDED'), world: P('SUCCEEDED'), domain_formation: P('SUCCEEDED'),
}))
assert.ok(!summaryTokens(unknownOutputs).some((token) => token.key === 'noWorldUpdate'), 'missing summaries cannot prove no change')
assert.strictEqual(step(unknownOutputs, 'growth').count, undefined)
assert.strictEqual(unknownOutputs.changes.selfItems, undefined)
assert.strictEqual(unknownOutputs.changes.placements, undefined)
const emptyTrace = projectTrace('no_events', [], null)
assert.strictEqual(emptyTrace.answer, 'unknown', 'no events cannot prove a running turn')
assert.ok(!traceBusy(emptyTrace))
assert.strictEqual(projectTrace('run_1', simpleRun(), job('UNRECOGNIZED', {})).background, 'unknown')
const selection = projectTrace('run_1', simpleRun().filter((e) => e.sequence <= 5), null)
assert.strictEqual(step(selection, 'model').status, 'pending', 'provider selection is not a started request')
const outOfUsualOrder = simpleRun().map((e) => e.event_type === 'model.routing.started' ? { ...e, sequence: 1.5 } : e)
assert.ok(mods(projectTrace('run_1', outOfUsualOrder, null)).indexOf('router') < mods(projectTrace('run_1', outOfUsualOrder, null)).indexOf('context'), 'recorded sequence wins over registry arrangement')

const pick = (o, keys) => Object.fromEntries(keys.map((k) => [k, o?.[k]]))
// --- LIVING-004D: research stages come only from real research.* events ------
const researchRun = (extra = [], terminal = 'research.completed') => {
  seq = 0
  return [
    ev('core.request.received'),
    ev('core.capability.selected', { capability: 'GENERAL' }),
    ev('research.started', { trigger_origin: 'UI_ONE_SHOT' }),
    ev('research.plan.completed', { planned: true }),
    ...extra,
    ev('research.source.acquire.started', { host: 'uni-a.example' }),
    ev('research.source.acquire.completed', { host: 'uni-a.example', read_status: 'READ' }),
    ev('research.evidence.started', { sources: 1 }),
    ev('research.ledger.completed', { entries: 2, claims: 2 }),
    ev('core.context.assembled', { recent_turn_count: 0 }),
    ev('research.synthesis.started'),
    ev('model.routing.started'),
    ev('model.provider.selected', { provider: 'qwen', model: 'qwen-plus-latest' }),
    ev('model.request.completed', { provider: 'qwen', model: 'qwen-plus-latest', latency_ms: 900 }),
    ...(terminal ? [ev(terminal)] : []),
    ev('core.response.completed'),
    ev('core.run.completed', { timing_ms: 2400 }),
  ]
}
const rs = projectTrace('run_1', researchRun(), null)
assert.deepStrictEqual(pick(step(rs, 'research'), ['status', 'code', 'count', 'detail']),
  { status: 'succeeded', code: 'COMPLETED', count: 1, detail: '2' }, 'completed research with its real counts')
assert.ok(mods(rs).indexOf('research') > mods(rs).indexOf('capability') && mods(rs).indexOf('research') < mods(rs).indexOf('context'))
assert.strictEqual(step(rs, 'search'), undefined, 'no search step when no request was sent')
assert.strictEqual(step(rs, 'read').count, 1, "a research fetch lights the reader")
const refused = projectTrace('run_1', researchRun([ev('research.search.refused', { reason: 'GATEWAY_PRIVATE_TERM' })]), null)
assert.strictEqual(step(refused, 'search'), undefined, 'a refused/blocked query never lights the provider')
const searched = projectTrace('run_1', researchRun([ev('research.search.completed', { provider: 'tavily', leads: 1 })]), null)
assert.deepStrictEqual(pick(step(searched, 'search'), ['status', 'count', 'detail']), { status: 'succeeded', count: 1, detail: 'tavily' })
assert.ok(summaryTokens(searched).some((k) => k.key === 'searched' && k.n === 1 && k.provider === 'tavily'))
assert.ok(summaryTokens(searched).some((k) => k.key === 'research' && k.stage === 'COMPLETED'))
const abandoned = projectTrace('run_1', researchRun([ev('research.search.failed', { provider: 'tavily', reason: 'ABANDONED' })], 'research.timed_out'), null)
assert.deepStrictEqual(pick(step(abandoned, 'search'), ['status', 'code']), { status: 'failed', code: 'ABANDONED' }, 'sent then abandoned')
assert.deepStrictEqual(pick(step(abandoned, 'research'), ['status', 'code']), { status: 'failed', code: 'TIMED_OUT' })
const cancelled = projectTrace('run_1', researchRun([], 'research.cancelled'), null)
assert.deepStrictEqual(pick(step(cancelled, 'research'), ['status', 'code']), { status: 'skipped', code: 'CANCELLED' })
const inResearch = researchRun([], null).filter((e) => !['research.ledger.completed', 'research.synthesis.started', 'model.routing.started',
  'model.provider.selected', 'model.request.completed', 'core.response.completed', 'core.run.completed', 'core.context.assembled'].includes(e.event_type))
assert.deepStrictEqual(pick(step(projectTrace('run_1', inResearch, null), 'research'), ['status', 'code']), { status: 'active', code: 'ASSESSING' },
  'in flight: the last stage an event proves')
assert.ok(!mods(simple).some((m) => m === 'research' || m === 'search'), 'an ordinary turn shows no research (no phantom activity)')
const rsTerminal = researchRun().filter((e) => e.event_type.startsWith('research.') && ['research.completed', 'research.partial',
  'research.cancelled', 'research.timed_out', 'research.failed'].includes(e.event_type))
assert.strictEqual(rsTerminal.length, 1, 'exactly one terminal research event in the fixture')
// /map live overlay: the same events light the same chips; a refused search lights nothing
const { stepsForRun } = require(path.join(out, 'runTimeline.js'))
const tl = (evs) => stepsForRun(evs.map((e, i) => ({ ...e, event_id: `e${i}`, timestamp: `2026-09-27T00:00:${String(i).padStart(2, '0')}Z` })), 0)
assert.ok(tl(researchRun([ev('research.search.completed', { provider: 'tavily' })])).some((x) => x.chip === 'search' && x.phase === 'ok'))
assert.ok(!tl(researchRun([ev('research.search.refused', { reason: 'X' })])).some((x) => x.chip === 'search'), '/map: refused search stays dark')
assert.ok(tl(researchRun()).some((x) => x.chip === 'research' && x.phase === 'ok'))

console.log('runtime-trace checks passed;', counts.total, 'modules,', counts.standalone, 'standalone chips,', counts.nested.length, 'nested,', CHIPS.length, 'board chips')
fs.rmSync(out, { recursive: true, force: true })
