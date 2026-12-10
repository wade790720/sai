// Stop one verify run and delete its scratch folder. Evidence under artifacts/<run id>/ is kept.
// Usage: node .claude/skills/verify/scripts/cleanup.mjs   (env: VERIFY_RUN_ID; defaults to the last launch)
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { ARTIFACTS, currentRunId, evidenceDir, pidAlive, runDir } from './_run.mjs'

const id = currentRunId()
const dir = runDir(id)
const file = path.join(dir, 'run.json')
const run = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')) : null

// Only the tree this run started: serve.mjs -> fake model + vite -> runtime. Never by name.
if (run?.pid && pidAlive(run.pid)) {
  if (process.platform === 'win32') spawnSync('taskkill', ['/PID', String(run.pid), '/T', '/F'], { stdio: 'ignore' })
  else {
    try { process.kill(-run.pid, 'SIGTERM') } catch { /* group already gone */ }
  }
  console.log(`stopped process tree ${run.pid}`)
}
if (run?.runtime_pid && pidAlive(run.runtime_pid)) {
  // The runtime pid doctor recorded; normally already gone with the tree.
  process.kill(run.runtime_pid)
  console.log(`stopped runtime ${run.runtime_pid}`)
}

if (path.basename(dir).startsWith('sai-verify-') && fs.existsSync(dir)) {
  for (let i = 0; i < 10; i++) {
    try {
      fs.rmSync(dir, { recursive: true, force: true })
      break
    } catch {
      await new Promise((r) => setTimeout(r, 500)) // Windows holds files a moment after the kill
    }
  }
  console.log(fs.existsSync(dir) ? `could not remove ${dir}` : `removed ${dir}`)
}
const marker = path.join(ARTIFACTS, '.current')
if (fs.existsSync(marker) && fs.readFileSync(marker, 'utf8').trim() === id) fs.rmSync(marker)
console.log(`evidence kept at ${evidenceDir(id)}`)
