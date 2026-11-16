/// <reference types="vitest/config" />
import { defineConfig, loadEnv, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { spawn, type ChildProcess } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import fs from 'node:fs'
import type { ServerResponse } from 'node:http'
import net from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { docsWatchPlugin } from './src/features/dev-docs/docsWatch.ts'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const REPO_ROOT = path.resolve(__dirname, '..')
const REAL_PORT = 8787

/** Is something already listening there? */
function portInUse(port: number): Promise<boolean> {
  return new Promise((resolve) => {
    const socket = net.createConnection({ port, host: '127.0.0.1' })
    const done = (result: boolean) => {
      socket.destroy()
      resolve(result)
    }
    socket.once('connect', () => done(true))
    socket.once('error', () => done(false))
    socket.setTimeout(700, () => done(false))
  })
}

/** realpath (junctions/symlinks) of the deepest existing part, case-folded on Windows. */
function canonical(p: string): string {
  let head = path.resolve(p)
  const tail: string[] = []
  while (!fs.existsSync(head) && path.dirname(head) !== head) {
    tail.unshift(path.basename(head))
    head = path.dirname(head)
  }
  const full = path.join(fs.existsSync(head) ? fs.realpathSync.native(head) : head, ...tail)
  return process.platform === 'win32' ? full.toLowerCase() : full
}

function inside(target: string, root: string): boolean {
  const rel = path.relative(root, target)
  return rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel))
}

/** The person's real Sai data: this checkout's, and any SAI_ROOT its .env files name. */
function realDataDirs(): string[] {
  const roots = [REPO_ROOT]
  for (const name of ['.env', '.env.local']) {
    try {
      const m = /^\s*SAI_ROOT\s*=\s*["']?([^"'\r\n]+)/m.exec(fs.readFileSync(path.join(REPO_ROOT, name), 'utf8'))
      if (m) roots.push(m[1].trim())
    } catch {
      // no such file
    }
  }
  return roots.map((r) => canonical(path.join(r, 'data')))
}

/** `/api` when VITE_SAI_API is a same-origin path, else null. */
function sameOriginPrefix(api: string | undefined): string | null {
  const v = api?.trim().replace(/\/$/, '') ?? ''
  return v.startsWith('/') ? v : null
}

/**
 * Dev-only `/api` → runtime proxy, and only when a runtime is named
 * (SAI_RUNTIME_PORT) or the autostart policy already allows one. Any other
 * vite with a same-origin VITE_SAI_API proxies nothing (TEST-ISOLATION-002).
 * changeOrigin makes the runtime see a loopback Host (SEC-HTTP-HOST-001).
 */
function apiProxy(env: NodeJS.ProcessEnv, api: string | undefined, policy: Autostart) {
  const prefix = sameOriginPrefix(api)
  const port = Number(env.SAI_RUNTIME_PORT) || (policy.mode === 'off' ? 0 : policy.port)
  if (!prefix || !port) return undefined
  return { [prefix]: { target: `http://127.0.0.1:${port}`, changeOrigin: true, rewrite: (p: string) => p.slice(prefix.length) } }
}

const DATA_VOLUMES = [['empty', '空'], ['1m', '1 個月'], ['3m', '3 個月'], ['3y', '3 年'], ['10y', '10 年']]

type Autostart =
  | { mode: 'off'; reason: string; port: number }
  | { mode: 'real' | 'isolated'; root: string; port: number }

/**
 * TEST-ISOLATION-002: nothing is started unless the launcher asks, and a
 * request that could land in the person's real data is refused.
 *
 * On 2026-09-25 a second vite, started for an isolated UI smoke, ran this
 * plugin with a root hard-coded to the repository and wrote into the real
 * data/ for ~13 minutes. So:
 *   - SAI_AUTOSTART unset     -> off (any vite that is not `npm run dev`)
 *   - SAI_AUTOSTART=real      -> the owner's Sai: this checkout on :8787,
 *                                refused if SAI_ROOT or VITE_SAI_API points elsewhere
 *   - SAI_AUTOSTART=isolated  -> a scratch SAI_ROOT that is not real data, on
 *                                SAI_RUNTIME_PORT (not :8787), matching VITE_SAI_API
 * An isolated child also gets SAI_REQUIRE_ISOLATED_ROOT=1, so Python re-checks
 * the root itself before opening anything (sai.paths.assert_isolated_root).
 */
function autostartPolicy(env: NodeJS.ProcessEnv, api: string | undefined): Autostart {
  let apiPort: number | null = null
  let apiLocal = false
  if (sameOriginPrefix(api)) {
    // The dev proxy forwards `/api` to a loopback runtime: SAI_RUNTIME_PORT, else the real one.
    apiLocal = true
    apiPort = Number(env.SAI_RUNTIME_PORT) || REAL_PORT
  } else if (api?.trim()) {
    try {
      const u = new URL(api.trim())
      apiLocal = ['localhost', '127.0.0.1', '[::1]'].includes(u.hostname)
      apiPort = Number(u.port || (u.protocol === 'https:' ? 443 : 80))
    } catch {
      apiPort = -1
    }
  }
  const off = (reason: string): Autostart => ({
    mode: 'off',
    reason,
    port: apiPort && apiPort > 0 ? apiPort : REAL_PORT,
  })
  const want = env.SAI_AUTOSTART?.trim()
  const rootEnv = env.SAI_ROOT?.trim()

  if (!want) return off('SAI_AUTOSTART is not set (autostart is off unless `npm run dev` opts in)')
  if (want === 'real') {
    if (rootEnv && canonical(rootEnv) !== canonical(REPO_ROOT)) {
      return off('SAI_ROOT does not match this checkout; refusing to start the real runtime')
    }
    if (apiPort !== null && !(apiLocal && apiPort === REAL_PORT)) {
      return off(`VITE_SAI_API is not the real :${REAL_PORT} runtime; refusing to start it`)
    }
    return { mode: 'real', root: REPO_ROOT, port: REAL_PORT }
  }
  if (want === 'isolated') {
    if (!rootEnv) return off('SAI_ROOT is not set for SAI_AUTOSTART=isolated')
    const data = canonical(path.join(rootEnv, 'data'))
    if (realDataDirs().some((real) => inside(data, real) || inside(real, data))) {
      return off('SAI_ROOT resolves to the real Sai data; refusing an isolated start there')
    }
    const port = Number(env.SAI_RUNTIME_PORT)
    if (!Number.isInteger(port) || port <= 0 || port === REAL_PORT) {
      return off(`SAI_RUNTIME_PORT must be a port other than ${REAL_PORT} for SAI_AUTOSTART=isolated`)
    }
    if (!(apiLocal && apiPort === port)) {
      return off(`VITE_SAI_API must be the isolated runtime on :${port}`)
    }
    return { mode: 'isolated', root: rootEnv, port }
  }
  return off(`SAI_AUTOSTART=${want} is not one of: real, isolated`)
}

/**
 * Bring Sai's runtime up alongside the dev server, only when the policy
 * allows it. The guardian loop (`sai run --loop`) is never started here
 * (turned off by the owner on 2026-09-25).
 *
 * The runtime is only spawned when nothing is already on the port, so a server
 * started in a terminal is left alone rather than fought over. For the same
 * reason shutdown only kills what this plugin actually started.
 */
function saiAutoStartPlugin(policy: Autostart): Plugin {
  let runtime: ChildProcess | null = null
  let runtimeStarting = false
  /** Only the child this plugin spawned knows this; used for /__sai/restart. */
  let shutdownToken: string | null = null
  const port = policy.port
  const volumesOn = policy.mode === 'isolated' && process.env.SAI_DATA_VOLUMES === '1'
  let activeRoot = policy.mode === 'off' ? '' : policy.root
  let switching = false

  type Result = { ok: boolean; detail: string }

  async function ensureRuntime(): Promise<Result> {
    if (policy.mode === 'off') return { ok: false, detail: policy.reason }
    if (await portInUse(port)) {
      return { ok: true, detail: 'already running' }
    }
    if (runtimeStarting) return { ok: true, detail: 'starting' }
    runtimeStarting = true
    try {
      // One retry: after /__sai/restart the port can still be half-closed on Windows.
      for (let attempt = 0; attempt < 2; attempt++) {
        const token = randomBytes(32).toString('hex')
        const env: NodeJS.ProcessEnv = {
          ...process.env,
          SAI_ROOT: activeRoot,
          SAI_SHUTDOWN_TOKEN: token,
        }
        if (policy.mode === 'isolated') {
          env.SAI_REQUIRE_ISOLATED_ROOT = '1'
          env.SAI_REAL_ROOT = REPO_ROOT
        }
        const child = spawn('python', ['-m', 'sai.runtime.server', '--port', String(port)], {
          cwd: REPO_ROOT,
          env,
          stdio: 'ignore',
          windowsHide: true,
        })
        runtime = child
        shutdownToken = token
        // Only this loop clears runtimeStarting, on every way out. If a child's exit
        // cleared it, a /__sai/restart landing mid-loop would start a second loop, and
        // this one's retry would then replace `runtime`, leaving the live server untracked.
        const forget = () => {
          if (runtime === child) {
            runtime = null
            shutdownToken = null
          }
        }
        child.on('exit', forget)
        child.on('error', forget)
        for (let i = 0; i < (volumesOn ? 900 : 40) && !(await portInUse(port)); i++) {
          if (child.exitCode != null) break
          await new Promise((r) => setTimeout(r, 200))
        }
        if (await portInUse(port)) {
          runtimeStarting = false
          return { ok: true, detail: 'spawned' }
        }
        if (!child.killed) child.kill()
        if (runtime === child) {
          runtime = null
          shutdownToken = null
        }
        await new Promise((r) => setTimeout(r, 400))
      }
      runtimeStarting = false
      return { ok: false, detail: 'spawned' }
    } catch (err) {
      runtimeStarting = false
      shutdownToken = null
      return { ok: false, detail: err instanceof Error ? err.message : 'spawn failed' }
    }
  }

  async function switchVolume(id: string): Promise<Result> {
    const root = path.join(path.dirname(activeRoot), id)
    const code = await new Promise<number | null>((resolve) => {
      const child = spawn('python', ['scripts/ui_fixtures.py', '--scenario', id, '--root', root], {
        cwd: REPO_ROOT,
        env: { ...process.env, SAI_ROOT: root, SAI_REQUIRE_ISOLATED_ROOT: '1', SAI_REAL_ROOT: REPO_ROOT },
        stdio: 'inherit',
        windowsHide: true,
      })
      child.on('error', () => resolve(null))
      child.on('exit', resolve)
    })
    if (code !== 0) return { ok: false, detail: `writing ${id} failed (exit ${code})` }
    stopSai()
    for (let i = 0; i < 25 && (await portInUse(port)); i++) {
      await new Promise((r) => setTimeout(r, 200))
    }
    if (await portInUse(port)) return { ok: false, detail: `:${port} is held by a runtime this vite did not start` }
    activeRoot = root
    return ensureRuntime()
  }

  function stopSai() {
    // Only what this plugin started. A runtime someone launched in their own
    // terminal is theirs to stop.
    if (runtime && !runtime.killed) runtime.kill()
    runtime = null
  }

  const refuse = (res: ServerResponse, reason: string) => {
    res.statusCode = 409
    res.setHeader('Content-Type', 'application/json')
    res.end(JSON.stringify({ ok: false, disabled: true, runtime: { ok: false, detail: reason }, port }))
  }

  return {
    name: 'sai-auto-start',
    configureServer(server) {
      if (policy.mode === 'off') console.log(`[sai-auto-start] off: ${policy.reason}`)
      else void ensureRuntime() // opening the UI is enough to have a working Sai

      server.middlewares.use((req, res, next) => {
        if (!req.url?.startsWith('/__sai/')) return next()

        if (req.url.startsWith('/__sai/volume')) {
          if (!volumesOn) return refuse(res, 'data volumes are off')
          const id = req.url.split('/')[3]
          res.setHeader('Content-Type', 'application/json')
          if (req.method !== 'POST') {
            res.end(JSON.stringify({ volumes: DATA_VOLUMES, current: path.basename(activeRoot) }))
            return
          }
          if (switching || !DATA_VOLUMES.some(([v]) => v === id)) return refuse(res, switching ? 'already switching' : 'unknown volume')
          switching = true
          void switchVolume(id).then((runtimeResult) => {
            switching = false
            res.end(JSON.stringify({ ok: runtimeResult.ok, runtime: runtimeResult, port }))
          })
          return
        }

        if (req.url.startsWith('/__sai/ensure')) {
          if (policy.mode === 'off') return refuse(res, policy.reason)
          void (async () => {
            const runtimeResult = await ensureRuntime()
            res.setHeader('Content-Type', 'application/json')
            res.end(JSON.stringify({ ok: runtimeResult.ok, runtime: runtimeResult, port }))
          })()
          return
        }

        // Restart works whoever started the runtime: it asks the runtime to
        // exit (through its own origin-guarded endpoint), waits for the port
        // to free, then spawns a fresh one exactly like /__sai/ensure. Off
        // means off: a smoke's vite must never stop the owner's runtime.
        if (req.url.startsWith('/__sai/restart')) {
          if (policy.mode === 'off') return refuse(res, policy.reason)
          void (async () => {
            try {
              const headers: Record<string, string> = {
                'Content-Type': 'application/json',
                Origin: 'http://localhost:5173',
              }
              if (shutdownToken) headers['X-Sai-Shutdown-Token'] = shutdownToken
              await fetch(`http://127.0.0.1:${port}/v1/runtime/shutdown`, {
                method: 'POST',
                headers,
                body: '{}',
              })
            } catch {
              // already down — fine, just start it
            }
            for (let i = 0; i < 25 && (await portInUse(port)); i++) {
              await new Promise((r) => setTimeout(r, 200))
            }
            const runtimeResult = await ensureRuntime()
            res.setHeader('Content-Type', 'application/json')
            res.end(JSON.stringify({ ok: runtimeResult.ok, runtime: runtimeResult, port }))
          })()
          return
        }

        if (req.url.startsWith('/__sai/status')) {
          void (async () => {
            res.setHeader('Content-Type', 'application/json')
            res.end(
              JSON.stringify({
                runtimeUp: await portInUse(port),
                port,
                autostart: policy.mode,
                reason: policy.mode === 'off' ? policy.reason : null,
              }),
            )
          })()
          return
        }

        next()
      })

      const exit = () => stopSai()
      process.once('exit', exit)
      process.once('SIGINT', exit)
      process.once('SIGTERM', exit)
      server.httpServer?.once('close', exit)
    },
  }
}

/** DEV-DOCS-PORTAL-001: the docs watcher's rebuild (the same script `prestart:dev` runs). */
function rebuildDocsBundle(): Promise<void> {
  return new Promise((resolve, reject) => {
    const child = spawn('python', ['scripts/build_docs_bundle.py'], { cwd: REPO_ROOT, stdio: 'ignore', windowsHide: true })
    child.on('error', reject)
    child.on('exit', (code) => (code === 0 ? resolve() : reject(new Error(`exit code ${code}`))))
  })
}

export default defineConfig(({ command, mode }) => {
  const api = loadEnv(mode, __dirname, 'VITE_').VITE_SAI_API
  const policy = autostartPolicy(process.env, api)
  return {
    plugins: [
      react(),
      tailwindcss(),
      saiAutoStartPlugin(policy),
      docsWatchPlugin({ docsDir: path.join(REPO_ROOT, 'docs'), enabled: policy.mode !== 'off', rebuild: rebuildDocsBundle }),
    ],
    // DEV-DOCS-PORTAL-001: "open in editor" needs this checkout's path; a build never gets it.
    define: command === 'serve' ? { __SAI_REPO_ROOT__: JSON.stringify(REPO_ROOT.replace(/\\/g, '/')) } : {},
    // Tests run in the product's default UI language on every machine (src/test/setup.ts).
    test: { setupFiles: ['./src/test/setup.ts'] },
    server: {
      port: 5173,
      // RUNTIME-RESTORE-001: the runtime's CORS allows only :5173. Falling back
      // to another port would load the UI but fail every API call, so stop instead.
      strictPort: true,
      proxy: apiProxy(process.env, api, policy),
    },
  }
})
