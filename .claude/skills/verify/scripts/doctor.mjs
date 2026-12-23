// Usage: node .claude/skills/verify/scripts/doctor.mjs   (env: VERIFY_RUN_ID; defaults to the last launch)
import os from 'node:os'
import { OWNER_PORTS, getJson, loadRun, pidAlive } from './_run.mjs'
import { descendsFrom } from '../../../../ui/e2e/isolated.mjs'

let failed = false
const ok = (msg) => console.log(`OK   ${msg}`)
const bad = (msg) => { console.log(`FAIL ${msg}`); failed = true }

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
  const pid = status.body.runtime_identity?.pid
  descendsFrom(pid, run.pid) ? ok(`runtime pid ${pid} is a child of this run`) : bad(`runtime pid ${pid} on :${run.ports.api} was not started by this run`)
  const local = status.body.providers?.local_openai_compatible
  local?.available ? ok('fake model reachable as local_openai_compatible') : bad('local_openai_compatible provider unavailable; chat would fall back')
  const paid = Object.entries(status.body.providers ?? {}).filter(([k, v]) => !['mock', 'local_openai_compatible', ...(run.codex ? ['codex_subscription'] : [])].includes(k) && v.configured)
  paid.length ? bad(`paid providers configured: ${paid.map(([k]) => k).join(', ')}`) : ok('no paid provider configured')
}

const page = await fetch(`http://127.0.0.1:${run.ports.ui}/`).then((r) => r.status).catch(() => 0)
page === 200 ? ok(`UI :${run.ports.ui} serves the page`) : bad(`UI :${run.ports.ui} answered ${page}`)

console.log(failed ? 'doctor FAIL' : 'doctor PASS')
process.exit(failed ? 1 : 0)
