// Usage: node .claude/skills/verify/scripts/cleanup.mjs   (env: VERIFY_RUN_ID; defaults to the last launch)
// launch.mjs also starts it as `cleanup.mjs --after <pid of verify-all> <run id>`: it waits for that process to end, however it ends, then cleans.
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { ARTIFACTS, currentRunId, evidenceDir, runDir } from './_run.mjs'
import { pidAlive, processOf } from '../../../../ui/e2e/isolated.mjs'

process.on('SIGINT', () => {}) // Ctrl+C on verify-all reaches this step too, and it must finish.
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const owner = process.argv[2] === '--after' ? Number(process.argv[3]) : 0
const id = owner ? process.argv[4] : currentRunId()
const dir = runDir(id)
const file = path.join(dir, 'run.json')
const load = () => { try { return JSON.parse(fs.readFileSync(file, 'utf8')) } catch { return null } }
let run = load()

if (owner) {
  const launched = run?.started_at
  while (pidAlive(owner) && fs.existsSync(file)) await sleep(500)
  await sleep(500) // a step may still be writing run.json
  run = load()
  if (run?.started_at !== launched) process.exit(0) // cleaned already, or a new launch with this id
}

// A PID on disk may belong to another program by now, another verify run included. Before every signal the process
// must have the start time saved beside its PID and hold the arguments this run gave it, each one whole.
const stop = (what, pid, start, mark, tree) => {
  const kill = (signal) => {
    if (!pid || !pidAlive(pid)) return false
    const { start: live, args } = processOf(pid)
    const why = !start ? 'no start time was saved with it'
      : !live ? 'its start time cannot be read'
      : live !== start ? 'it started at another time'
      : !args.length ? 'it has no command line (it may be ending)'
      : !`\0${args.join('\0')}\0`.includes(`\0${mark.join('\0')}\0`) ? 'it has other arguments' : ''
    if (why) {
      if (pidAlive(pid)) console.log(`left pid ${pid} alone, not known as the ${what} of this run: ${why}`)
      return false
    }
    try {
      if (process.platform !== 'win32') process.kill(tree ? -pid : pid, signal)
      else if (tree) spawnSync('taskkill', ['/PID', String(pid), '/T', '/F'], { stdio: 'ignore', windowsHide: true })
      else process.kill(pid)
    } catch { /* gone already */ }
    return true
  }
  if (!kill('SIGTERM')) return null
  console.log(`stopped ${what} ${pid}`)
  return { pid, kill }
}
if (run) {
  if (!owner) stop('waiting cleanup', run.watcher, run.watcher_start, ['--after', run.owner, id], false)
  // resetServer.mjs writes the PID and the start time of the runtime it spawned beside this run's SAI_ROOT.
  let runtime = []
  try { runtime = fs.readFileSync(`${run.root}.pid`, 'utf8').split(' ') } catch { /* no runtime was started */ }
  const stopped = [stop('process tree', run.pid, run.pid_start, [`--run=${id}`], true), stop('runtime', Number(runtime[0]), runtime[1], ['sai.runtime.server', '--port', run.ports.api], false)].filter(Boolean)
  for (let i = 0; i < 100 && stopped.some((s) => pidAlive(s.pid)); i++) {
    if (i === 50) for (const s of stopped) s.kill('SIGKILL')
    await sleep(100)
  }
  try { fs.copyFileSync(run.log, path.join(evidenceDir(id), 'serve.log')) } catch { /* the launch stopped before its first line */ }
}

if (path.basename(dir).startsWith('sai-verify-') && fs.existsSync(dir)) {
  const remove = (p) => fs.rmSync(p, { recursive: true, force: true })
  for (let i = 0; i < 10; i++) {
    try {
      // run.json goes last: while it is there, a new cleanup can still find this one.
      for (const name of fs.readdirSync(dir)) if (name !== 'run.json') remove(path.join(dir, name))
      remove(dir)
      break
    } catch {
      await sleep(500) // Windows holds files a moment after the kill
    }
  }
  if (fs.existsSync(dir)) process.exitCode = 1
  console.log(fs.existsSync(dir) ? `could not remove ${dir}` : `removed ${dir}`)
}
const marker = path.join(ARTIFACTS, '.current')
if (fs.existsSync(marker) && fs.readFileSync(marker, 'utf8').trim() === id) fs.rmSync(marker)
console.log(`evidence kept at ${evidenceDir(id)}`)
