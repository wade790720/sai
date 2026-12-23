import { spawn } from 'node:child_process'
import fs from 'node:fs'
import http from 'node:http'
import path from 'node:path'
import { OWNER_PORTS, descendsFrom, processOf } from './isolated.mjs'

// POST / puts SAI_ROOT back to the files it was launched with and starts a new runtime on them, which remembers nothing.
// It deletes a folder and stops a process, so it takes only a root ui_fixtures.py marked and stops only the child it spawned itself.
// The PID the port answers with is compared, never stopped. <root>.pid holds the child's PID and start time for cleanup.mjs.
export function startResetServer({ port, python, repo, env }) {
  const root = env.SAI_ROOT
  for (const p of [port, env.SAI_RUNTIME_PORT]) if (!(Number(p) > 0) || OWNER_PORTS.has(Number(p))) throw new Error(`reset server: refusing port ${p}`)
  if (!root || !fs.existsSync(path.join(root, '.sai-ui-fixture'))) throw new Error(`reset server: refusing ${root}, which has no .sai-ui-fixture`)
  const pristine = `${root}-pristine`
  const status = `http://127.0.0.1:${env.SAI_RUNTIME_PORT}/v1/status`
  fs.cpSync(root, pristine, { recursive: true })
  let child = null
  const runtimePid = () => fetch(status, { signal: AbortSignal.timeout(2000) }).then((r) => r.json()).then((b) => b.runtime_identity?.pid ?? null, () => null)
  const running = () => Boolean(child?.pid) && child.exitCode === null && child.signalCode === null
  const notMine = (pid) => new Error(`pid ${pid} holds port ${env.SAI_RUNTIME_PORT} and this run did not start it: it is left alone`)
  const until = async (check, what) => {
    for (const end = Date.now() + 180_000; Date.now() < end;) {
      const value = await check()
      if (value) return value
      await new Promise((r) => setTimeout(r, 100))
    }
    throw new Error(`${what} took over 3 minutes`)
  }
  const reset = async () => {
    if (running()) {
      child.kill()
      await until(async () => !running() && !(await runtimePid()), `stopping runtime ${child.pid}`)
    }
    const other = await runtimePid()
    if (other) throw notMine(other)
    await fs.promises.rm(root, { recursive: true, force: true, maxRetries: 20, retryDelay: 250 })
    fs.cpSync(pristine, root, { recursive: true })
    let failed = null
    child = spawn(python, ['-m', 'sai.runtime.server', '--port', env.SAI_RUNTIME_PORT], {
      cwd: repo, env: { ...env, SAI_REQUIRE_ISOLATED_ROOT: '1', SAI_REAL_ROOT: repo }, stdio: ['ignore', 'inherit', 'inherit'], windowsHide: true,
    })
    child.on('error', (err) => { failed = err })
    child.on('exit', (code) => { failed = new Error(`the new runtime exited with ${code}`) })
    if (child.pid) fs.writeFileSync(`${root}.pid`, `${child.pid} ${processOf(child.pid).start}`)
    const pid = await until(() => { if (failed) throw failed; return runtimePid() }, 'starting the runtime')
    if (!descendsFrom(pid, child.pid)) throw notMine(pid)
  }
  let queue = Promise.resolve()
  return http.createServer((req, res) => {
    // A web page always sends Origin with a POST; only scripts may reset.
    if (req.method !== 'POST' || req.headers.origin) { res.writeHead(403).end(); return }
    const done = queue.then(reset)
    queue = done.catch(() => {})
    done.then(() => res.end(JSON.stringify({ ok: true })), (err) => { res.writeHead(500); res.end(JSON.stringify({ ok: false, error: String(err) })) })
  }).listen(Number(port), '127.0.0.1')
}
