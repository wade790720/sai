import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { OWNER_PORTS, pidAlive } from '../../../../ui/e2e/isolated.mjs'

export { OWNER_PORTS, pidAlive }

// verify-all gives a step a channel. When verify-all lets go or dies, the step ends as well, and Playwright's exit hook closes the browser.
if (process.channel) {
  process.once('disconnect', () => process.exit(1))
  process.channel.unref()
}

export const SKILL = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
export const REPO = path.resolve(SKILL, '../../..')
export const ARTIFACTS = path.join(SKILL, 'artifacts')

export const runDir = (id) => path.join(os.tmpdir(), `sai-verify-${id}`)
export const evidenceDir = (id) => path.join(ARTIFACTS, id)

export function currentRunId() {
  if (process.env.VERIFY_RUN_ID) return process.env.VERIFY_RUN_ID
  const marker = path.join(ARTIFACTS, '.current')
  if (fs.existsSync(marker)) return fs.readFileSync(marker, 'utf8').trim()
  throw new Error('No run: set VERIFY_RUN_ID or launch one first.')
}

export function loadRun(id = currentRunId()) {
  const file = path.join(runDir(id), 'run.json')
  if (!fs.existsSync(file)) throw new Error(`run.json not found for run ${id}: ${file}`)
  return JSON.parse(fs.readFileSync(file, 'utf8'))
}

export const saveRun = (run) => fs.writeFileSync(path.join(run.dir, 'run.json'), JSON.stringify(run, null, 2))

// Usable, not only listening: the runtime is ok, the Library lists the scenario's sources and the UI port serves the page.
export async function isReady(run) {
  const api = `http://127.0.0.1:${run.ports.api}`
  const status = await getJson(`${api}/v1/status`)
  if (!status.body?.ok) return false
  const library = await getJson(`${api}/v1/library`)
  const sources = (library.body?.groups ?? []).reduce((n, g) => n + (g.count ?? 0), 0)
  const page = await fetch(`http://127.0.0.1:${run.ports.ui}/`).then((r) => r.status).catch(() => 0)
  return library.status === 200 && (run.scenario === 'empty' || sources > 0) && page === 200
}

// The launch files again, and a new runtime on them, so nothing an earlier journey did can reach the next one.
export async function resetRun(run) {
  const res = await fetch(`http://127.0.0.1:${run.ports.reset}/`, { method: 'POST' })
  const body = await res.json()
  if (!body.ok) throw new Error(`reset failed: ${body.error}`)
  for (const end = Date.now() + 180_000; Date.now() < end;) {
    if (await isReady(run)) return
    await new Promise((r) => setTimeout(r, 200))
  }
  throw new Error('the runtime was not ready 3 minutes after the reset')
}

export async function getJson(url, headers = {}) {
  try {
    const res = await fetch(url, { headers, signal: AbortSignal.timeout(5000) })
    return { status: res.status, body: await res.json().catch(() => null) }
  } catch (err) {
    return { status: 0, body: null, error: String(err) }
  }
}
