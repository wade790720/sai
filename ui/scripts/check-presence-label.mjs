import assert from 'node:assert/strict'
import fs from 'node:fs'
import ts from 'typescript'

const src = fs.readFileSync(new URL('../src/features/home/presenceLabel.ts', import.meta.url), 'utf8')
const code = ts.transpileModule(src, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText
const { presenceLabel } = await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`)
const phaseSource = fs.readFileSync(new URL('../src/features/home/phases.ts', import.meta.url), 'utf8')
const phaseCode = ts.transpileModule(phaseSource, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText
const { phaseIndexFor, stateForEvents } = await import(`data:text/javascript;base64,${Buffer.from(phaseCode).toString('base64')}`)
let cases = 0
const equal = (actual, expected, description) => { assert.equal(actual, expected, description); cases++ }
const trace = { runId: 'run_current', answer: 'succeeded' }
const base = { pending: false, phase: -1, delivery: null, error: false, inspecting: false, latestRunId: 'run_current', trace }
equal(presenceLabel(base), 'presence.answered')
equal(presenceLabel({ ...base, pending: true }), 'input.sending')
equal(presenceLabel({ ...base, pending: true, phase: 2 }), undefined)
equal(presenceLabel({ ...base, trace: { ...trace, answer: 'failed' } }), 'presence.failed')
equal(presenceLabel({ ...base, delivery: { kind: 'failed' } }), 'presence.error')
equal(presenceLabel({ ...base, delivery: { kind: 'unknown' } }), 'presence.error')
equal(presenceLabel({ ...base, trace: null }), 'presence.unknown')
equal(presenceLabel({ ...base, trace: { ...trace, runId: 'run_previous' } }), 'presence.unknown')
equal(presenceLabel({ ...base, latestRunId: undefined }), undefined)
equal(presenceLabel({ ...base, inspecting: true }), undefined)
const failedEvents = [
  { event_type: 'model.request.started', sequence: 2 },
  { event_type: 'core.run.failed', sequence: 4 },
  { event_type: 'core.request.received', sequence: 1 },
]
equal(stateForEvents(failedEvents), 'ERROR', 'recorded terminal failure wins over earlier active event')
equal(phaseIndexFor(stateForEvents(failedEvents)), -2, 'actual failed event -> ERROR -> failure sentinel')
equal(presenceLabel({ ...base, pending: true, phase: phaseIndexFor(stateForEvents(failedEvents)) }), 'presence.failed', 'pending HTTP settles with failed label, never Sending or Answered')
equal(presenceLabel({ ...base, pending: true, phase: -2, trace: null }), 'presence.failed', 'failure event does not require a saved assistant message')
equal(phaseIndexFor(null), -1, 'null is awaiting evidence, never Understanding')
equal(phaseIndexFor('UNRECOGNIZED'), -1, 'unknown states remain neutral')
equal(stateForEvents([]), null, 'no events invent no runtime state')
equal(stateForEvents([{ event_type: 'unrecognized.event', sequence: 9 }]), null, 'unsupported event invents no runtime state')
for (const [state, expected] of [['RECEIVING', 0], ['UNDERSTANDING', 0], ['ROUTING', 1], ['WAITING_MODEL', 2], ['RESPONDING', 3], ['COMPLETED', 3], ['DEGRADED', 3]]) {
  equal(phaseIndexFor(state), expected, 'known state mapping remains intact')
}
console.log('Presence evidence labels and actual phase seam: ' + cases + ' cases PASS (terminal failure stays failed; unknown state awaits evidence)')
