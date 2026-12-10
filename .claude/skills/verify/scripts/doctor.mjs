// Read-only: is this verify run worth driving? Exit 0 = PASS.
// Usage: node .claude/skills/verify/scripts/doctor.mjs   (env: VERIFY_RUN_ID; defaults to the last launch)
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import { OWNER_PORTS, getJson, loadRun, pidAlive } from './_run.mjs'

let failed = false
const ok = (msg) => console.log(`OK   ${msg}`)
const bad = (msg) => { console.log(`FAIL ${msg}`); failed = true }

function parentOf(pid) {
  if (process.platform === 'win32') {
    const r = spawnSync('powershell', ['-NoProfile', '-Command', `(Get-CimInstance Win32_Process -Filter "ProcessId=${pid}").ParentProcessId`], { encoding: 'utf8' })
    return Number(r.stdout.trim()) || 0
  }
  try { return Number(fs.readFileSync(`/proc/${pid}/stat`, 'utf8').split(') ')[1].split(' ')[1]) } catch { return 0 }
}

const run = loadRun()
console.log(`run ${run.id}  scenario ${run.scenario}  ui :${run.ports.ui}  api :${run.ports.api}`)

for (const p of Object.values(run.ports)) if (OWNER_PORTS.has(p)) bad(`port ${p} is the Owner's`)
if (!run.root.startsWith(os.tmpdir())) bad(`SAI_ROOT ${run.root} is not under the temp folder`)
else ok(`SAI_ROOT is scratch: ${run.root}`)
pidAlive(run.pid) ? ok(`launcher pid ${run.pid} alive`) : bad(`launcher pid ${run.pid} is gone; relaunch`)

const status = await getJson(`http://127.0.0.1:${run.ports.api}/v1/status`)
if (!status.body?.ok) bad(`/v1/status not ok (${status.status} ${status.error ?? ''})`)
else {
  ok(`/v1/status ok, sai_core ${status.body.sai_core}`)
  // The port is ours only if the runtime answering it descends from the launcher.
  const pid = status.body.runtime_identity?.pid
  let p = pid, ours = false
  for (let i = 0; i < 6 && p; i++) {
    if (p === run.pid) { ours = true; break }
    p = parentOf(p)
  }
  ours ? ok(`runtime pid ${pid} is a child of this run`) : bad(`runtime pid ${pid} on :${run.ports.api} was not started by this run`)
  const local = status.body.providers?.local_openai_compatible
  local?.available ? ok('fake model reachable as local_openai_compatible') : bad('local_openai_compatible provider unavailable; chat would fall back')
  const paid = Object.entries(status.body.providers ?? {}).filter(([k, v]) => !['mock', 'local_openai_compatible', ...(run.codex ? ['codex_subscription'] : [])].includes(k) && v.configured)
  paid.length ? bad(`paid providers configured: ${paid.map(([k]) => k).join(', ')}`) : ok('no paid provider configured')
}

const page = await fetch(`http://127.0.0.1:${run.ports.ui}/`).then((r) => r.status).catch(() => 0)
page === 200 ? ok(`UI :${run.ports.ui} serves the page`) : bad(`UI :${run.ports.ui} answered ${page}`)

console.log(failed ? 'doctor FAIL' : 'doctor PASS')
process.exit(failed ? 1 : 0)
