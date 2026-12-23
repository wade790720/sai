// Usage: node .claude/skills/verify/scripts/verify-all.mjs [--reverse]   (env: VERIFY_RUN_ID, VERIFY_PORT_BASE as launch.mjs)
// Every journey in drive.mjs, on the launches it needs, with doctor and cleanup around it, then one summary.
// Exits 1 when a journey failed. A journey whose only faults are in known-faults.mjs counts apart and leaves the exit code 0.
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { KNOWN_FAULTS } from './known-faults.mjs'
import { SKILL, evidenceDir, pidAlive, runDir } from './_run.mjs'
import { processOf } from '../../../../ui/e2e/isolated.mjs'

// No names = every journey that launch can run.
const LAUNCHES = [
  { name: '1m', env: {}, journeys: [] },
  { name: '3m', env: { VERIFY_SCENARIO: '3m' }, journeys: ['screens', 'starmap-concept', 'starmap-labels', 'region-labels', 'quick-search'] },
  { name: 'empty', env: { VERIFY_SCENARIO: 'empty' }, journeys: [] },
  { name: 'codex', env: { VERIFY_CODEX: '1' }, journeys: ['subscription-order'] },
  { name: 'codex-fail', env: { VERIFY_CODEX: '1', VERIFY_CODEX_FAIL: '1' }, journeys: ['route-fallback', 'essence-fallback'] },
  { name: 'grow', env: { VERIFY_GROW: '1' }, journeys: ['grow-note'] },
]
const args = process.argv.slice(2)
if (args.some((a) => a !== '--reverse')) {
  console.error(`Unknown argument: ${args.filter((a) => a !== '--reverse').join(' ')}\nUsage: node .claude/skills/verify/scripts/verify-all.mjs [--reverse]`)
  process.exit(2)
}
const reverse = args.length > 0
const base = process.env.VERIFY_RUN_ID || `all-${Date.now()}`
const rows = []
let defined = [], current = null, stopped = null
const stop = (why) => {
  stopped = why
  if (current?.connected) current.disconnect()
}
for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(signal, stop)
// Under the 60 minutes of verify.yml: GitHub ends the shell and not this process, so the summary would be lost.
setTimeout(stop, 50 * 60_000, 'the 50 minute limit').unref()
for (const launch of reverse ? LAUNCHES.toReversed() : LAUNCHES) {
  if (stopped) break
  const id = `${base}-${launch.name}`
  const env = { ...process.env, VERIFY_SCENARIO: '1m', ...launch.env, VERIFY_RUN_ID: id, VERIFY_OWNER_PID: String(process.pid) }
  const start = (script, args, channel) => new Promise((resolve) => {
    const child = spawn(process.execPath, [path.join(SKILL, 'scripts', script), ...args], { stdio: ['ignore', 'inherit', 'inherit', ...channel], env, windowsHide: true })
    child.on('error', () => resolve(false))
    child.on('exit', (code) => resolve(code === 0))
    if (channel.length) current = child
  })
  const step = (script, ...args) => !stopped && start(script, args, ['ipc'])
  const cleanup = () => start('cleanup.mjs', [], [])
  if (fs.existsSync(runDir(id))) {
    let owner = 0
    try { owner = JSON.parse(fs.readFileSync(path.join(runDir(id), 'run.json'), 'utf8')).owner } catch { /* stopped before run.json */ }
    if (owner && pidAlive(owner) && processOf(owner).args.some((a) => a.endsWith('verify-all.mjs'))) throw new Error(`run ${id} is still in use by verify-all pid ${owner}; pick another VERIFY_RUN_ID`)
    console.log(`run ${id} was left by an earlier run: cleaning it first`)
    await cleanup()
  }
  const summary = path.join(evidenceDir(id), 'summary.json')
  fs.rmSync(summary, { force: true })
  try {
    if (await step('launch.mjs') && await step('doctor.mjs')) await step('drive.mjs', ...(reverse ? ['--reverse'] : []), ...launch.journeys)
  } finally {
    await cleanup()
  }
  const body = fs.existsSync(summary) ? JSON.parse(fs.readFileSync(summary, 'utf8')) : { defined, results: [] }
  defined = body.defined
  rows.push(...body.results.map((r) => ({ launch: launch.name, scenario: env.VERIFY_SCENARIO, journey: r.journey, result: !r.ok ? 'FAIL' : r.known.length ? 'KNOWN' : 'PASS', seconds: r.seconds, known: r.known, note: [r.error?.split('\n').slice(0, 2).join(' '), ...r.known].filter(Boolean).join('; ') })))
  if (!body.finished) rows.push({ launch: launch.name, journey: '(launch)', result: 'FAIL', seconds: 0, note: `not finished: ${stopped ? `stopped by ${stopped}` : 'the launch, the doctor or the driver ended early'} after ${body.results.length} of ${body.planned ?? 'its'} journeys` })
}
// A new journey that no launch above runs, or a known fault that no launch looks for, must not stay out of sight.
if (!stopped) {
  for (const journey of defined.filter((n) => !rows.some((r) => r.journey === n))) rows.push({ launch: '-', journey, result: 'FAIL', seconds: 0, note: 'not run: add it to LAUNCHES' })
  for (const k of KNOWN_FAULTS.filter((k) => !rows.some((r) => r.journey === k.journey && r.scenario === k.scenario))) rows.push({ launch: k.scenario, journey: k.journey, result: 'FAIL', seconds: 0, note: `not run, so its known fault was not checked: ${k.fault}` })
}
const count = (result) => rows.filter((r) => r.result === result).length
const total = `${count('PASS')} passed, ${count('KNOWN')} passed with a known fault, ${count('FAIL')} failed${stopped ? ` (stopped by ${stopped}, the other journeys did not run)` : ''}`
const faults = rows.flatMap((r) => (r.known ?? []).map((k) => `${r.journey} on ${r.launch}: ${k}`))
const broken = rows.filter((r) => r.result === 'FAIL').map((r) => `${r.journey} on ${r.launch}: ${r.note}`)
const lists = [['Known product faults, not fixed yet', faults], ['Failed', broken]].filter(([, list]) => list.length)
const cells = [['result', 'seconds', 'launch', 'journey', 'note'], ...rows.map((r) => [r.result, r.seconds, r.launch, r.journey, r.note])]
console.log(['', total, ...lists.flatMap(([title, list]) => ['', `${title}:`, ...list.map((x) => `  ${x}`)]), '', ...cells.map((c) => c.join('\t')), '', total].join('\n'))
if (process.env.GITHUB_STEP_SUMMARY) {
  const md = (x) => String(x).replace(/[\\|<>`*_]/g, '\\$&')
  const row = (c) => `| ${c.map(md).join(' | ')} |`
  fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, [`## ${total}`, ...lists.flatMap(([title, list]) => ['', `### ${title}`, '', ...list.map((x) => `- ${md(x)}`)]), '', row(cells[0]), '|---|---|---|---|---|', ...cells.slice(1).map(row), ''].join('\n'))
}
process.exit(count('FAIL') || stopped ? 1 : 0)
