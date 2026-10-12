// SAI-UX-003: actual projector/presentation + actual hook under controlled async
// reads. No runtime, personal data, credentials, network, or new test dependency.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import ts from 'typescript'

let checks = 0
const check = (condition, description) => { assert.ok(condition, description); checks++ }
const source = (file) => fs.readFileSync(path.resolve(import.meta.dirname, '../src', file), 'utf8')
function moduleFrom(file, dependencies = {}, extra = {}) {
  const code = ts.transpileModule(source(file), { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2023,
  } }).outputText
  const exports = {}
  vm.runInNewContext(code, { exports, require: (id) => {
    assert.ok(id in dependencies, 'unexpected dependency ' + id)
    return dependencies[id]
  }, ...extra }, { filename: file })
  return exports
}
const projector = moduleFrom('features/runtime/runtimeTrace.ts')
const presentation = moduleFrom('features/runtime/hudPresentation.ts', { './runtimeTrace': projector })
const phases = moduleFrom('features/home/phases.ts')
const en = JSON.parse(source('locales/en/home.json'))
const zh = JSON.parse(source('locales/zh-TW/home.json'))
function translate(locale) {
  return (key, options = {}) => {
    if (key.startsWith('board:')) return options.defaultValue ?? key.slice(6)
    let value = key.split('.').reduce((node, part) => node?.[part], locale)
    check(typeof value === 'string', 'localized HUD key ' + key)
    return value.replace(/\{\{(\w+)\}\}/g, (_, name) => String(options[name] ?? ''))
  }
}
const events = (run = 'run_a', metadata = {}) => [
  ['core.request.received', { input_chars: 5 }],
  ['core.capability.selected', { capability: 'GENERAL' }],
  ['core.context.assembled', metadata],
  ['model.routing.started', {}],
  ['model.provider.selected', { provider: 'groq', model: 'actual-model-name' }],
  ['model.request.started', { provider: 'groq', model: 'actual-model-name' }],
  ['model.request.completed', { provider: 'groq', model: 'actual-model-name', latency_ms: 1200 }],
  ['core.response.completed', {}],
  ['core.run.completed', { timing_ms: 1400 }],
].map(([event_type, safe_metadata], index) => ({ run_id: run, event_type, safe_metadata,
  sequence: index + 1, timestamp: new Date().toISOString(), status: 'ok' }))
const zeroContext = { personal_context_ids: [], knowledge_used: [], knowledge_sources_used: [], memory_used: [], recent_turn_count: 2 }
const phase = (status, summary = null) => ({ status, summary })
const allZeroJob = { status: 'SUCCEEDED', phases: {
  growth: phase('SUCCEEDED', { created_ids: [] }),
  world: phase('SUCCEEDED', { self_items_written: [], domain_signals_written: [] }),
  domain_formation: phase('SUCCEEDED', { formed: [], placements: [] }),
} }
const complete = projector.projectTrace('run_a', events('run_a', zeroContext), allZeroJob)
const unknown = projector.projectTrace('run_a', events(), { status: 'SUCCEEDED', phases: {
  growth: phase('SUCCEEDED'), world: phase('SUCCEEDED'), domain_formation: phase('SUCCEEDED'),
} })
const absentSource = projector.projectTrace('run_a', events('run_a', { knowledge_used: [{ object_id: 'private-ref' }], knowledge_sources_used: [] }))
for (const locale of [en, zh]) {
  const t = translate(locale)
  check(presentation.answerSummary(complete, t).includes('actual-model-name'), 'actual answered model shown')
  check(presentation.contextSummary(complete, t).includes(t('circuit.noPersonalKnowledge')), 'explicit zero context has narrow absence wording')
  check(!presentation.contextSummary(unknown, t).includes(t('circuit.noPersonalKnowledge')), 'missing context is never called absent')
  check(presentation.contextSummary(absentSource, t).includes(t('circuit.noKnowledgeSources')), 'explicit empty knowledge-source array is shown honestly')
  check(presentation.backgroundSummary(complete, t).includes(t('circuit.sum.noWorldUpdate')), 'all explicit zeros prove no world update')
  check(!presentation.backgroundSummary(unknown, t).includes(t('circuit.sum.noWorldUpdate')), 'missing background fields cannot prove no update')
  check(presentation.stepDetail(unknown.steps.find((step) => step.module === 'world'), unknown, t) === '', 'unknown counts omitted')
  check(presentation.answerSummary(null, t) === t('circuit.waiting'), 'before events: neutral waiting')
  check(presentation.timelineEmptyMessage(null, t) === t('circuit.waiting'), 'begin without any recorded run can wait for evidence')
  const failed = projector.projectTrace('run_a', [{ run_id: 'run_a', sequence: 1, event_type: 'core.run.failed' }])
  check(presentation.transitionAnnouncement(failed, false, t) === t('circuit.answer.failed'), 'failed answer never announced answered')
  for (const [event_type, status, outcome] of [
    ['core.run.failed', 'error', 'failed'],
    ['core.run.completed', 'ok', 'succeeded'],
    ['core.run.completed', 'degraded', 'degraded'],
  ]) {
    const terminalOnly = projector.projectTrace('run_terminal', [{ run_id: 'run_terminal', sequence: 1, event_type, status }])
    check(terminalOnly.steps.length === 0, 'terminal-only fixture contains no module steps')
    check(presentation.answerSummary(terminalOnly, t) === t('circuit.answer.' + outcome), 'proven terminal outcome precedes empty-step waiting')
    check(presentation.timelineEmptyMessage(terminalOnly, t) === t('circuit.noDetailedRecords'), 'expanded terminal-only history says details unavailable, never waiting forever')
  }
  check(presentation.transitionAnnouncement(complete, true, t) === t('circuit.unavailable'), 'read failure has honest announcement')
  for (const state of ['PENDING', 'RUNNING', 'FAILED', 'SUCCEEDED']) {
    const trace = projector.projectTrace('run_a', events(), { ...allZeroJob, status: state })
    check(trace.answer === 'succeeded', 'background state does not change answer outcome')
    check(presentation.backgroundSummary(trace, t).includes(t('circuit.background.' + trace.background)), 'background state shown separately')
  }
}
check(!JSON.stringify(complete).includes('private-ref'), 'trace never contains private object references')

// Minimal deterministic hook host, exercising the production hook implementation.
// State/refs/callback dependencies and unmount cleanups behave like React; reads
// resolve only when a test permits them, so stale ordering is reproducible.
function hookHost() {
  const slots = []
  let cursor = 0
  const same = (a, b) => a && b && a.length === b.length && a.every((value, index) => Object.is(value, b[index]))
  const memo = (factory, deps) => {
    const index = cursor++
    if (!slots[index] || !same(slots[index].deps, deps)) slots[index] = { value: factory(), deps }
    return slots[index].value
  }
  const react = {
    useState(initial) {
      const index = cursor++
      slots[index] ??= { value: typeof initial === 'function' ? initial() : initial }
      return [slots[index].value, (value) => { slots[index].value = typeof value === 'function' ? value(slots[index].value) : value }]
    },
    useRef(initial) {
      const index = cursor++
      slots[index] ??= { value: { current: initial } }
      return slots[index].value
    },
    useCallback: (callback, deps) => memo(() => callback, deps),
    useMemo: memo,
    useEffect(effect, deps) {
      const index = cursor++
      if (!slots[index] || !same(slots[index].deps, deps)) {
        slots[index]?.cleanup?.()
        slots[index] = { deps, cleanup: effect() }
      }
    },
    useSyncExternalStore(subscribe, snapshot) {
      const index = cursor++
      if (!slots[index] || slots[index].subscribe !== subscribe) {
        slots[index]?.cleanup?.()
        slots[index] = { subscribe, cleanup: subscribe(() => {}) }
      }
      return snapshot()
    },
  }
  return { react, render: (hook) => { cursor = 0; return hook() }, unmount: () => slots.forEach((slot) => slot.cleanup?.()) }
}
const deferred = () => {
  let resolve, reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}
function circuitHarness() {
  const host = hookHost()
  const jobs = new Map()
  const api = { runtimeEvents: async () => [], runtimeRunEvents: async () => [], runtimeCognitionJobForRun: async () => null }
  const shared = {
    useCognitionJob: (id, initialStatus) => jobs.get(id) ?? { status: initialStatus },
    primeCognitionJob: (id, value) => jobs.set(id, value.job ? { job: value.job, status: value.job.status } : value),
  }
  const hook = moduleFrom('features/runtime/useRuntimeCircuit.ts', { react: host.react, '../../lib/runtimeApi': api,
    '../home/phases': phases, '../home/useCognitionJobStatus': shared, './runtimeTrace': projector }).useRuntimeCircuit
  return { api, jobs, render: () => host.render(hook), unmount: host.unmount }
}
{
  const h = circuitHarness()
  let view = h.render()
  view.begin(5)
  view = h.render()
  check(view.state.expanded === false && view.state.trace === null, 'new turn stays collapsed without invented trace')
  const delayed = deferred()
  h.api.runtimeEvents = () => delayed.promise
  const tickA = view.tick()
  view.begin(6)
  delayed.resolve(events())
  check(await tickA === null, 'old tick cannot return a phase for a new turn')
  view = h.render()
  check(view.state.trace === null, 'old tick cannot adopt another run')
  h.api.runtimeEvents = async () => events('run_b').map((event) => ({ ...event, safe_metadata: { ...event.safe_metadata, input_chars: 6 } }))
  const runRead = deferred()
  h.api.runtimeRunEvents = () => runRead.promise
  const tickB = view.tick()
  await Promise.resolve()
  view.complete('run_c', events('run_c'))
  runRead.resolve(events('run_b'))
  check(await tickB === null, 'completion invalidates earlier pending event reads')
  check(h.render().state.trace.runId === 'run_c', 'completion facts survive late read')
  h.unmount()
}
{
  const h = circuitHarness()
  let view = h.render()
  const delayed = deferred()
  h.api.runtimeRunEvents = () => delayed.promise
  const loadA = view.load('run_a', 'replay')
  view.clear()
  delayed.resolve(events())
  await loadA
  check(h.render().state.mode === null, 'clear prevents old replay resurrection')
  const beforeB = deferred()
  h.api.runtimeRunEvents = (run) => run === 'run_a' ? beforeB.promise : Promise.resolve(events(run))
  const oldLoad = view.load('run_a', 'replay')
  await view.load('run_b', 'restored')
  beforeB.resolve(events())
  await oldLoad
  check(h.render().state.trace.runId === 'run_b', 'newer load wins over late older load')
  h.api.runtimeRunEvents = async () => { throw new Error('offline') }
  await view.load('run_c', 'replay')
  view = h.render()
  check(view.state.trace.runId === 'run_c' && view.state.trace.steps.length === 0, 'failed load of C does not show B facts')
  check(view.state.unavailable && view.state.trace.answer === 'unknown', 'failed read remains unavailable, not running or failed execution')
  h.api.runtimeRunEvents = async (run) => events(run)
  h.api.runtimeCognitionJobForRun = async () => { throw new Error('job unavailable') }
  await view.load('run_c', 'restored')
  view = h.render()
  check(view.state.trace.answer === 'succeeded' && view.state.unavailable, 'partial read retains recorded successful answer and discloses missing job read')
  h.api.runtimeRunEvents = async (run) => events(run).slice(0, 6)
  h.api.runtimeCognitionJobForRun = async () => null
  await view.load('run_partial', 'restored')
  view = h.render()
  check(view.state.trace.answer === 'unknown' && !view.state.trace.steps.some((step) => step.status === 'active'), 'restored incomplete history never implies a still-active model request')
  view.complete('run_partial', events('run_partial').slice(0, 6))
  check(h.render().state.trace.answer === 'unknown', 'settled HTTP response without terminal events does not invent success')
  h.jobs.set('job_c', { status: 'RUNNING', job: { ...allZeroJob, status: 'RUNNING' }, unavailable: true })
  view.complete('run_c', events('run_c'), { job_id: 'job_c', status: 'RUNNING' })
  h.jobs.set('job_c', { status: 'RUNNING', job: { ...allZeroJob, status: 'RUNNING' }, unavailable: true })
  check(h.render().state.unavailable && h.render().state.trace.background === 'running', 'shared poll read failure never marks a job failed')
  h.unmount()
}
{
  const h = circuitHarness()
  let view = h.render()
  view.complete('run_refresh', events('run_refresh'))
  view.state.setExpanded(true)
  view = h.render()
  const read = deferred()
  h.api.runtimeRunEvents = () => read.promise
  view.state.refresh()
  check(h.render().state.expanded === true, 'refresh keeps the expanded region and focused controls mounted while reading')
  read.resolve(events('run_refresh'))
  await Promise.resolve(); await Promise.resolve(); await Promise.resolve()
  check(h.render().state.expanded === true, 'successful refresh preserves expansion')
  view = h.render()
  const later = deferred()
  h.api.runtimeRunEvents = () => later.promise
  view.state.refresh()
  view.state.setExpanded(false)
  later.resolve(events('run_refresh'))
  await Promise.resolve(); await Promise.resolve(); await Promise.resolve()
  check(h.render().state.expanded === false, 'closing during an in-flight refresh never reopens the disclosure')
  view = h.render()
  const stale = deferred()
  h.api.runtimeRunEvents = () => stale.promise
  view.state.refresh()
  view.begin(7)
  stale.resolve(events('run_refresh'))
  await Promise.resolve(); await Promise.resolve(); await Promise.resolve()
  check(h.render().state.trace === null && h.render().state.expanded === false, 'later send invalidates refresh facts and keeps its collapsed default')
  h.unmount()
}
{
  // Production shared poller: one timer for two subscribers, failures visible,
  // recovery clears read failure, terminal fetch stops polling.
  const timers = new Map()
  let serial = 0, calls = 0, offline = true
  const hostA = hookHost(), hostB = hookHost()
  let activeHost = hostA
  const react = Object.fromEntries(Object.keys(hostA.react).map((name) => [name, (...args) => activeHost.react[name](...args)]))
  const poller = moduleFrom('features/home/useCognitionJobStatus.ts', { react, '../../lib/runtimeApi': {
    runtimeCognitionJob: async () => { calls++; if (offline) throw new Error('read failed'); return { id: 'shared_job', status: 'SUCCEEDED', phases: {} } },
  } }, { setTimeout: (fn) => { timers.set(++serial, fn); return serial }, clearTimeout: (id) => timers.delete(id) })
  const render = (host) => { activeHost = host; return host.render(() => poller.useCognitionJob('shared_job', 'RUNNING')) }
  render(hostA); render(hostB)
  check(timers.size === 1, 'two subscribers share one job poll timer')
  const next = async () => { const [id, fn] = timers.entries().next().value; timers.delete(id); await fn() }
  await next()
  check(render(hostA).unavailable && render(hostA).status === 'RUNNING', 'actual job poller discloses transport failure without changing status')
  offline = false
  await next()
  check(!render(hostB).unavailable && render(hostB).status === 'SUCCEEDED', 'actual poller recovers with recorded terminal status')
  check(calls === 2 && timers.size === 0, 'terminal job stops the shared timer')
  hostA.unmount(); hostB.unmount()
}
console.log('Contextual HUD checks passed; ' + checks + ' assertions including controlled stale-read races and shared-poller recovery')
