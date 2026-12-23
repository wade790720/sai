// The guards of the verify tools (.claude/skills/verify): what the reset server refuses, what cleanup.mjs may stop, and what counts as a known fault.
import { expect, test } from '@playwright/test'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import fs from 'node:fs'
import type { Server } from 'node:http'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { judge } from '../../.claude/skills/verify/scripts/known-faults.mjs'
import { pidAlive, processOf } from './isolated.mjs'
import { startResetServer } from './resetServer.mjs'

// Beside this run's own ports, so two e2e jobs on one host do not meet.
const [RUNTIME, RESET] = [7, 8].map((d) => String(Number(process.env.E2E_UI_PORT) + d))
const reset = (root: string, runtime = RUNTIME, port = RESET) => startResetServer({ port, python: 'not-started', repo: root, env: { ...process.env, SAI_ROOT: root, SAI_RUNTIME_PORT: runtime } })

test('the reset server refuses the Owner\'s ports and a root the launcher did not mark', () => {
  const root = test.info().outputPath('root')
  fs.mkdirSync(root, { recursive: true })
  expect(() => reset(root)).toThrow('.sai-ui-fixture')
  expect(fs.existsSync(`${root}-pristine`)).toBe(false)
  fs.writeFileSync(path.join(root, '.sai-ui-fixture'), '')
  for (const port of ['8787', '5173', '']) {
    expect(() => reset(root, port)).toThrow('refusing port')
    expect(() => reset(root, RUNTIME, port)).toThrow('refusing port')
  }
})

test('the reset server stops no runtime that another process started', async () => {
  const root = test.info().outputPath('root')
  fs.mkdirSync(root, { recursive: true })
  fs.writeFileSync(path.join(root, '.sai-ui-fixture'), '')
  const code = `const s = require('http').createServer((q, r) => r.end(JSON.stringify({ runtime_identity: { pid: process.pid } })))
    s.on('error', (e) => process.send(e.code)).listen(${RUNTIME}, '127.0.0.1', () => process.send('listening'))`
  // Only this handle is ever stopped. Whoever holds the port already is left alone, and the test fails.
  const standIn = spawn(process.execPath, ['-e', code], { stdio: ['ignore', 'ignore', 'inherit', 'ipc'], windowsHide: true })
  let server: Server | undefined
  try {
    const [said] = await once(standIn, 'message')
    expect(said, `port ${RUNTIME} must be free: another process holds it, set E2E_UI_PORT to a free range`).toBe('listening')
    server = reset(root)
    await once(server, 'listening')
    fs.writeFileSync(path.join(root, 'written-later.txt'), 'kept')
    const res = await fetch(`http://127.0.0.1:${RESET}/`, { method: 'POST' })
    expect(res.status).toBe(500)
    expect(await res.text()).toContain(`pid ${standIn.pid} holds port ${RUNTIME} and this run did not start it`)
    expect(standIn.exitCode ?? standIn.signalCode).toBeNull()
    expect(fs.existsSync(path.join(root, 'written-later.txt'))).toBe(true)
  } finally {
    server?.close()
    standIn.kill()
  }
})

const CLEANUP = fileURLToPath(new URL('../../.claude/skills/verify/scripts/cleanup.mjs', import.meta.url))

// A live process with these arguments, in its own process group as launch.mjs starts serve.mjs.
async function standIn(...args: string[]) {
  const child = spawn(process.execPath, ['-e', 'console.log(1); setInterval(() => {}, 1000)', '--', ...args], { detached: true, stdio: ['ignore', 'pipe', 'ignore'], windowsHide: true })
  await once(child.stdout, 'data')
  return { child, pid: child.pid!, start: processOf(child.pid).start, alive: () => child.exitCode === null && child.signalCode === null }
}

// cleanup.mjs on a run folder written by hand, in this test's own temp folder.
async function clean(id: string, run: object, runtime = '', preload = '') {
  const temp = test.info().outputPath('temp')
  const dir = path.join(temp, `sai-verify-${id}`)
  fs.mkdirSync(dir, { recursive: true })
  fs.writeFileSync(path.join(dir, 'run.json'), JSON.stringify({ root: path.join(dir, 'root'), ports: { api: 1 }, log: path.join(dir, 'serve.log'), ...run }))
  if (runtime) fs.writeFileSync(path.join(dir, 'root.pid'), runtime)
  const child = spawn(process.execPath, [...(preload ? ['--import', pathToFileURL(preload).href] : []), CLEANUP], { env: { ...process.env, VERIFY_RUN_ID: id, TEMP: temp, TMP: temp, TMPDIR: temp }, stdio: ['ignore', 'pipe', 'inherit'], windowsHide: true })
  let out = ''
  child.stdout.on('data', (d) => { out += d })
  await once(child, 'close')
  return out
}

test('cleanup stops the processes of its run, and none with the same command line and another start time', async () => {
  const tree = await standIn('--run=mine')
  const runtime = await standIn('-m', 'sai.runtime.server', '--port', '1')
  try {
    const stale = await clean('mine', { pid: tree.pid, pid_start: `${tree.start}0` }, `${runtime.pid} ${runtime.start}0`)
    expect([tree.alive(), runtime.alive()], stale).toEqual([true, true])
    for (const { pid } of [tree, runtime]) expect(stale).toContain(`left pid ${pid} alone`)
    const unknown = await clean('mine', { pid: tree.pid }, String(runtime.pid))
    expect([tree.alive(), runtime.alive()], unknown).toEqual([true, true])
    expect(unknown.match(/no start time was saved/g)).toHaveLength(2)
    const own = await clean('mine', { pid: tree.pid, pid_start: tree.start }, `${runtime.pid} ${runtime.start}`)
    expect([tree.alive(), runtime.alive()], own).toEqual([false, false])
  } finally {
    tree.child.kill()
    runtime.child.kill()
  }
})

test('cleanup takes a run id as a whole argument, so review-7 does not stop review-710', async () => {
  const tree = await standIn('--run=review-710')
  const watcher = await standIn('--after', '1', 'review-710')
  try {
    const out = await clean('review-7', { pid: tree.pid, pid_start: tree.start, owner: 1, watcher: watcher.pid, watcher_start: watcher.start })
    expect([tree.alive(), watcher.alive()], out).toEqual([true, true])
    expect(out.match(/other arguments/g)).toHaveLength(2)
  } finally {
    tree.child.kill()
    watcher.child.kill()
  }
})

test('the second signal of cleanup does not reach a PID that changed owner during the wait', async () => {
  test.slow() // cleanup waits its full 10 seconds twice
  const tree = await standIn('--run=mine')
  const signals = test.info().outputPath('signals.txt')
  // The signals are written down and not sent, so the stand-in outlives the first one. From then on, with `reused`, its start time reads as another.
  const preload = (reused: boolean) => {
    const file = test.info().outputPath(`preload-${reused}.mjs`)
    fs.writeFileSync(file, `import cp from 'node:child_process'
      import fs from 'node:fs'
      import { syncBuiltinESMExports } from 'node:module'
      const { spawnSync } = cp, { readFileSync } = fs, kill = process.kill.bind(process)
      let sent = 0
      const send = () => { sent++; fs.appendFileSync(${JSON.stringify(signals)}, 'signal ') }
      const reused = () => sent && ${reused}
      process.kill = (pid, signal) => signal === 0 ? kill(pid, 0) : send()
      cp.spawnSync = (command, args, options) => {
        if (command === 'taskkill') return send()
        const result = spawnSync(command, args, options)
        return reused() && args.at(-1).includes('CreationDate') ? { ...result, stdout: '1' } : result
      }
      fs.readFileSync = (name, ...rest) => {
        const text = readFileSync(name, ...rest)
        return reused() && name === '/proc/${tree.pid}/stat' ? text.replace(/( -?\\d+){19}/, (m) => m + '1') : text
      }
      syncBuiltinESMExports()`)
    return file
  }
  const run = { pid: tree.pid, pid_start: tree.start }
  try {
    await clean('mine', run, '', preload(false))
    expect(fs.readFileSync(signals, 'utf8')).toBe('signal signal ')
    fs.rmSync(signals)
    const out = await clean('mine', run, '', preload(true))
    expect(fs.readFileSync(signals, 'utf8'), out).toBe('signal ')
    expect(out).toContain(`left pid ${tree.pid} alone`)
    expect(tree.alive()).toBe(true)
  } finally {
    tree.child.kill()
  }
})

test('verify-all.mjs answers an argument it does not know with its usage, and launches nothing', async () => {
  // Port 8787 is refused by launch.mjs, so a version that reads past the argument starts no server either.
  const env = { ...process.env, VERIFY_RUN_ID: 'unknown-argument', VERIFY_PORT_BASE: '8787' }
  const child = spawn(process.execPath, [fileURLToPath(new URL('../../.claude/skills/verify/scripts/verify-all.mjs', import.meta.url)), '--reverse', '--revers'], { env, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true })
  let out = ''
  for (const stream of [child.stdout, child.stderr]) stream.on('data', (d) => { out += d })
  const [code] = await once(child, 'close')
  expect(out).toBe('Unknown argument: --revers\nUsage: node .claude/skills/verify/scripts/verify-all.mjs [--reverse]\n')
  expect(code).toBe(2)
})

test('vite ends when only serve.mjs is force-ended', async () => {
  const [ui, model] = [5, 6].map((d) => String(Number(process.env.E2E_UI_PORT) + d))
  const root = test.info().outputPath('root')
  const viteFile = test.info().outputPath('vite.pid')
  const preload = test.info().outputPath('preload.mjs')
  // Node stands in for python and ends at once; the real vite writes down its PID.
  fs.writeFileSync(preload, `import fs from 'node:fs'
    if (process.argv[1]?.endsWith('.py')) process.exit(0)
    if (process.argv[1]?.endsWith('vite.js')) fs.writeFileSync(${JSON.stringify(viteFile)}, String(process.pid))`)
  const env = {
    ...process.env, NODE_OPTIONS: `--import ${pathToFileURL(preload).href}`, E2E_PYTHON: process.execPath, E2E_UI_PORT: ui, E2E_MODEL_PORT: model, E2E_RESET_PORT: '',
    SAI_ROOT: root, SAI_VITE_CACHE_DIR: test.info().outputPath('vite-cache'), SAI_AUTOSTART: '', VITE_SAI_API: '', SAI_RUNTIME_PORT: '',
  }
  const serve = spawn(process.execPath, [fileURLToPath(new URL('./serve.mjs', import.meta.url))], { env, stdio: ['ignore', 'ignore', 'inherit'], windowsHide: true })
  let vite: { pid: number, start: string } | undefined
  try {
    await expect.poll(() => fetch(`http://127.0.0.1:${ui}/`).then((r) => r.status, () => 0), { timeout: 50_000 }).toBe(200)
    const pid = Number(fs.readFileSync(viteFile, 'utf8'))
    vite = { pid, start: processOf(pid).start }
    serve.kill('SIGKILL')
    await expect.poll(() => pidAlive(pid), { timeout: 10_000, message: `vite ${pid} still runs` }).toBe(false)
  } finally {
    serve.kill('SIGKILL')
    if (vite && pidAlive(vite.pid) && processOf(vite.pid).start === vite.start) process.kill(vite.pid)
  }
})

test('a known fault excuses exactly itself, once, and an entry whose fault is gone is an error', () => {
  const entries = [{ ticket: 'SAI-1', fault: 'field 0px' }]
  expect(judge(['field 0px'], entries)).toEqual({ known: ['SAI-1: field 0px'], errors: [] })
  expect(judge(['field nullpx'], entries).errors).toEqual(['field nullpx', expect.stringContaining('gone')])
  expect(judge(['field 0px', 'field 0px'], entries).errors).toEqual(['field 0px'])
  expect(judge([], entries).errors).toHaveLength(1)
  const partly = [{ ticket: 'SAI-1', fault: 'name under composer', max: 55 }]
  expect(judge([{ fault: 'name under composer', pct: 50 }], partly)).toEqual({ known: ['SAI-1: name under composer by 50%'], errors: [] })
  expect(judge([{ fault: 'name under composer', pct: 56 }], partly).errors).toEqual(['name under composer by 56%', 'SAI-1: worse than the known 55%: name under composer'])
  expect(judge([{ fault: 'name under composer', pct: 1 }], [{ ticket: 'SAI-1', fault: 'name under composer' }]).errors).toHaveLength(2)
})
