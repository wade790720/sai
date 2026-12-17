// Start one isolated Sai for verification: fixture data, fake model, runtime and vite, via ui/e2e/serve.mjs.
// Usage: node .claude/skills/verify/scripts/launch.mjs   (env: VERIFY_RUN_ID, VERIFY_SCENARIO, VERIFY_PORT_BASE)
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import net from 'node:net'
import os from 'node:os'
import path from 'node:path'
import { ARTIFACTS, OWNER_PORTS, REPO, evidenceDir, getJson, pidAlive, runDir } from './_run.mjs'

const stamp = new Date().toISOString().replace(/[-:]/g, '').replace('T', '-').slice(0, 15)
const id = process.env.VERIFY_RUN_ID || `${stamp}-${process.pid}`
const scenario = process.env.VERIFY_SCENARIO || '1m'
const base = Number(process.env.VERIFY_PORT_BASE || 18850)
const ports = { ui: base, api: base + 1, model: base + 2 }

for (const p of Object.values(ports)) {
  if (OWNER_PORTS.has(p)) throw new Error(`Refusing port ${p}: it belongs to the Owner's Sai.`)
  const taken = await new Promise((resolve) => {
    const s = net.connect(p, '127.0.0.1', () => { s.destroy(); resolve(true) })
    s.on('error', () => resolve(false))
  })
  if (taken) throw new Error(`Port ${p} is already in use. Set VERIFY_PORT_BASE to a free range (three ports).`)
}

const dir = runDir(id)
if (fs.existsSync(dir)) throw new Error(`${dir} already exists; pick another VERIFY_RUN_ID or run cleanup.`)
const root = path.join(dir, 'root')
fs.mkdirSync(root, { recursive: true })
fs.mkdirSync(evidenceDir(id), { recursive: true })
const log = path.join(dir, 'serve.log')
const out = fs.openSync(log, 'a')

const env = {
  ...process.env,
  E2E_UI_PORT: String(ports.ui),
  E2E_API_PORT: String(ports.api),
  E2E_MODEL_PORT: String(ports.model),
  E2E_SCENARIO: scenario,
  SAI_AUTOSTART: 'isolated',
  SAI_ROOT: root,
  SAI_RUNTIME_PORT: String(ports.api),
  VITE_SAI_API: `http://127.0.0.1:${ports.api}`,
  SAI_ALLOWED_ORIGINS: `http://127.0.0.1:${ports.ui}`,
  SAI_VITE_CACHE_DIR: path.join(dir, 'vite-cache'),
  E2E_MODELS_CONFIG: path.join(REPO, '.claude/skills/verify/scripts/vision-models.yaml'),
  GROQ_BASE_URL: `http://127.0.0.1:${ports.model}/v1`,
}
if (process.env.VERIFY_GROW === '1') env.E2E_SAI_CONFIG = path.join(REPO, '.claude/skills/verify/scripts/grow-sai.yaml')
const codex = process.env.VERIFY_CODEX === '1'
if (codex) env.E2E_FAKE_CODEX = path.join(REPO, '.claude/skills/verify/scripts', process.platform === 'win32' ? 'fake-codex.cmd' : 'fake-codex.mjs')
// Below normal before the spawn: serve.mjs, vite, the runtime and the fixture writer inherit it.
os.setPriority(os.constants.priority.PRIORITY_BELOW_NORMAL)
const child = spawn(process.execPath, ['e2e/serve.mjs'], {
  cwd: path.join(REPO, 'ui'),
  env,
  detached: true,
  stdio: ['ignore', out, out],
  windowsHide: true,
})
child.unref()

const run = { id, scenario, codex, grow: process.env.VERIFY_GROW === '1', codexFails: codex && process.env.VERIFY_CODEX_FAIL === '1', ports, pid: child.pid, dir, root, log, evidence: evidenceDir(id), started_at: new Date().toISOString() }
fs.writeFileSync(path.join(dir, 'run.json'), JSON.stringify(run, null, 2))
fs.writeFileSync(path.join(ARTIFACTS, '.current'), id)
console.log(`launching run ${id} (scenario ${scenario}, ui :${ports.ui}, api :${ports.api}, model :${ports.model})`)

// Ready = runtime status ok, the library holds the scenario's data, and vite serves the page.
const deadline = Date.now() + 240_000
let ready = false
while (Date.now() < deadline) {
  if (!pidAlive(child.pid)) break
  const status = await getJson(`http://127.0.0.1:${ports.api}/v1/status`)
  const library = status.body?.ok ? await getJson(`http://127.0.0.1:${ports.api}/v1/library`) : null
  const page = await fetch(`http://127.0.0.1:${ports.ui}/`).then((r) => r.status).catch(() => 0)
  const sources = (library?.body?.groups ?? []).reduce((n, g) => n + (g.count ?? 0), 0)
  const seeded = scenario === 'empty' || sources > 0
  if (status.body?.ok && library?.status === 200 && seeded && page === 200) {
    ready = true
    run.runtime_pid = status.body.runtime_identity?.pid
    fs.writeFileSync(path.join(dir, 'run.json'), JSON.stringify(run, null, 2))
    break
  }
  await new Promise((r) => setTimeout(r, 1000))
}
if (!ready) {
  console.error(`Not ready. Last lines of ${log}:`)
  console.error(fs.readFileSync(log, 'utf8').split('\n').slice(-30).join('\n'))
  console.error('Run cleanup.mjs for this run before trying again.')
  process.exit(1)
}
console.log(`READY  ui=http://127.0.0.1:${ports.ui}  api=http://127.0.0.1:${ports.api}`)
console.log(`run.json=${path.join(dir, 'run.json')}`)
console.log(`evidence=${run.evidence}`)
console.log(`export VERIFY_RUN_ID=${id}`)
