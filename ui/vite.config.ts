/// <reference types="vitest/config" />
import { defineConfig, loadEnv, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { spawn, type ChildProcess } from 'node:child_process'
import fs from 'node:fs'
import type { IncomingMessage, ServerResponse } from 'node:http'
import net, { type AddressInfo } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { docsWatchPlugin } from './src/features/dev-docs/docsWatch.ts'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const REPO_ROOT = path.resolve(__dirname, '..')
const REAL_PORT = 8787
const LOOPBACK = ['localhost', '127.0.0.1', '[::1]']
/** sai/erase.py EXIT_ALREADY_OPEN: another Sai has this data open, and `data.runtimes/refused-by.txt` holds its port. */
const EXIT_ALREADY_OPEN = 17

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

function sameOriginPrefix(api: string | undefined): string | null {
  const v = api?.trim().replace(/\/$/, '') ?? ''
  return v.startsWith('/') ? v : null
}

/**
 * A vite that names no runtime and has autostart off proxies nothing (TEST-ISOLATION-002).
 * changeOrigin makes the runtime see a loopback Host (SEC-HTTP-HOST-001).
 */
function apiProxy(env: NodeJS.ProcessEnv, api: string | undefined, policy: Autostart) {
  const prefix = sameOriginPrefix(api)
  const port = Number(env.SAI_RUNTIME_PORT) || (policy.mode === 'off' ? 0 : policy.port)
  if (!prefix || !port) return undefined
  return { [prefix]: { target: `http://127.0.0.1:${port}`, changeOrigin: true, rewrite: (p: string) => p.slice(prefix.length) } }
}

/** SAI-619 M9: any web page can send a GET or a form POST to localhost, so only this dev server's own pages get through. */
function fromThisServer(req: IncomingMessage, port: number): boolean {
  if (req.method !== 'GET' && req.method !== 'POST') return false
  const origin = req.headers.origin
  if (origin) {
    try {
      const u = new URL(origin)
      return u.protocol === 'http:' && LOOPBACK.includes(u.hostname) && Number(u.port) === port
    } catch {
      return false
    }
  }
  // A same-origin GET carries no Origin header; Sec-Fetch-Site is set by the browser and a page cannot forge it.
  return req.method === 'GET' && req.headers['sec-fetch-site'] === 'same-origin'
}

const DATA_VOLUMES = [['empty', '空'], ['1m', '1 個月'], ['3m', '3 個月'], ['3y', '3 年'], ['10y', '10 年']]

type Autostart =
  | { mode: 'off'; reason: string; port: number }
  | { mode: 'real' | 'isolated'; root: string; port: number }

/**
 * TEST-ISOLATION-002: on 2026-09-25 a vite started for an isolated UI smoke wrote into the
 * real data/ for about 13 minutes. So nothing starts unless the launcher asks, a start that
 * could land in real data is refused, and Python re-checks an isolated root itself
 * (sai.paths.assert_isolated_root).
 */
function autostartPolicy(env: NodeJS.ProcessEnv, api: string | undefined): Autostart {
  let apiPort: number | null = null
  let apiLocal = false
  if (sameOriginPrefix(api)) {
    apiLocal = true
    apiPort = Number(env.SAI_RUNTIME_PORT) || REAL_PORT
  } else if (api?.trim()) {
    try {
      const u = new URL(api.trim())
      apiLocal = LOOPBACK.includes(u.hostname)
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

/** What the start refused since `since` wrote, or 0. An older file is from another start: this one could not replace it. */
function portOfTheOtherSai(root: string, since: number): number {
  const file = path.join(root, 'data.runtimes', 'refused-by.txt')
  try {
    return fs.statSync(file).mtimeMs < since ? 0 : Number(fs.readFileSync(file, 'utf8')) || 0
  } catch {
    return 0
  }
}

function saiAutoStartPlugin(policy: Autostart): Plugin {
  let runtime: ChildProcess | null = null
  let runtimeStarting = false
  const port = policy.port
  const volumesOn = policy.mode === 'isolated' && process.env.SAI_DATA_VOLUMES === '1'
  let activeRoot = policy.mode === 'off' ? '' : policy.root
  let switching = false
  /** The port of the Sai that already runs on this data, 0 when a refused start could not tell it, null when none was refused. */
  let refusedBy: number | null = null

  type Result = { ok: boolean; detail: string }

  async function ensureRuntime(): Promise<Result> {
    if (policy.mode === 'off') return { ok: false, detail: policy.reason }
    if (await portInUse(port)) {
      return { ok: true, detail: 'already running' }
    }
    if (runtimeStarting) return { ok: true, detail: 'starting' }
    runtimeStarting = true
    refusedBy = null
    try {
      // One retry: after a volume switch the port can still be half-closed on Windows.
      for (let attempt = 0; attempt < 2; attempt++) {
        const env: NodeJS.ProcessEnv = { ...process.env, SAI_ROOT: activeRoot }
        if (policy.mode === 'isolated') {
          env.SAI_REQUIRE_ISOLATED_ROOT = '1'
          env.SAI_REAL_ROOT = REPO_ROOT
        }
        const spawnedAt = Date.now()
        const child = spawn('python', ['-m', 'sai.runtime.server', '--port', String(port)], {
          cwd: REPO_ROOT,
          env,
          stdio: 'ignore',
          windowsHide: true,
        })
        runtime = child
        const forget = () => {
          if (runtime === child) runtime = null
        }
        child.on('exit', forget)
        child.on('error', forget)
        // A refused start takes up to 6 seconds to say so (sai/erase.py GRACE), and killed earlier it would say nothing.
        for (let i = 0; i < 900 && !(await portInUse(port)); i++) {
          if (child.exitCode != null) break
          await new Promise((r) => setTimeout(r, 200))
        }
        if (await portInUse(port)) {
          runtimeStarting = false
          return { ok: true, detail: 'spawned' }
        }
        if (child.exitCode === EXIT_ALREADY_OPEN) {
          runtimeStarting = false
          refusedBy = portOfTheOtherSai(activeRoot, spawnedAt)
          const detail = `Sai already runs on ${refusedBy ? `port ${refusedBy}` : 'a port it could not tell'}`
          console.log(`[sai-auto-start] ${detail} with the data in ${activeRoot}`)
          return { ok: false, detail }
        }
        if (!child.killed) child.kill()
        if (runtime === child) runtime = null
        await new Promise((r) => setTimeout(r, 400))
      }
      runtimeStarting = false
      return { ok: false, detail: 'spawned' }
    } catch (err) {
      runtimeStarting = false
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
      else void ensureRuntime()

      server.middlewares.use((req, res, next) => {
        if (!req.url?.startsWith('/__sai/')) return next()

        if (!req.url.startsWith('/__sai/volume') && req.url !== '/__sai/refused-by') {
          res.statusCode = 404
          return res.end()
        }
        if (!fromThisServer(req, (server.httpServer?.address() as AddressInfo | null)?.port ?? 0)) {
          res.statusCode = 403
          return res.end()
        }
        if (req.url === '/__sai/refused-by') {
          res.setHeader('Content-Type', 'application/json')
          return res.end(JSON.stringify({ port: refusedBy }))
        }
        if (!volumesOn) return refuse(res, 'data volumes are off')
        const id = req.url.split('/')[3]
        res.setHeader('Content-Type', 'application/json')
        if (req.method === 'GET') {
          res.end(JSON.stringify({ volumes: DATA_VOLUMES, current: path.basename(activeRoot) }))
          return
        }
        if (switching || !DATA_VOLUMES.some(([v]) => v === id)) return refuse(res, switching ? 'already switching' : 'unknown volume')
        switching = true
        void switchVolume(id).then((runtimeResult) => {
          switching = false
          res.end(JSON.stringify({ ok: runtimeResult.ok, runtime: runtimeResult, port }))
        })
      })

      process.once('exit', stopSai)
      server.httpServer?.once('close', stopSai)
      // A signal listener replaces Node's default exit, so it must exit itself or vite keeps :5173 (SAI-619 M11).
      const quit = () => {
        stopSai()
        process.exit(130)
      }
      process.once('SIGINT', quit)
      process.once('SIGTERM', quit)
    },
  }
}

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
    // The browser build of this package needs `document`, and a worker reads Markdown with it (originalParts.worker.ts).
    resolve: { alias: { 'decode-named-character-reference': path.join(__dirname, 'node_modules/decode-named-character-reference/index.js') } },
    test: { setupFiles: ['./src/test/setup.ts'] },
    server: {
      port: 5173,
      // RUNTIME-RESTORE-001: the runtime's CORS allows only :5173, so another port would fail every API call.
      strictPort: true,
      proxy: apiProxy(process.env, api, policy),
    },
  }
})
