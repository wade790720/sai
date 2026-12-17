// Shared by the verify helpers: where a run lives and how to read its run.json.
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

export const SKILL = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
export const REPO = path.resolve(SKILL, '../../..')
export const ARTIFACTS = path.join(SKILL, 'artifacts')
export const OWNER_PORTS = new Set([8787, 5173])

export const runDir = (id) => path.join(os.tmpdir(), `sai-verify-${id}`)
export const evidenceDir = (id) => path.join(ARTIFACTS, id)

// VERIFY_RUN_ID wins; otherwise the run the last launch in this checkout started.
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

export function pidAlive(pid) {
  try {
    process.kill(pid, 0)
    return true
  } catch (err) {
    return err.code === 'EPERM'
  }
}

export async function getJson(url, headers = {}) {
  try {
    const res = await fetch(url, { headers, signal: AbortSignal.timeout(5000) })
    return { status: res.status, body: await res.json().catch(() => null) }
  } catch (err) {
    return { status: 0, body: null, error: String(err) }
  }
}
