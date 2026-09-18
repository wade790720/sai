import { defineConfig, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { spawn, type ChildProcess } from 'node:child_process'
import net from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const SAI_ROOT = path.resolve(__dirname, '..')
const RUNTIME_PORT = 8787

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

/**
 * Bring Sai up alongside the dev server.
 *
 * Two processes, and for a long time this started only one of them. The
 * cognitive loop (`sai run --loop`) ticks world state; the runtime server on
 * 8787 is what the UI actually talks to. `npm run dev` spawned the loop and
 * left the server down, so every session began with the UI unable to reach a
 * backend and someone starting it by hand.
 *
 * The runtime is only spawned when nothing is already on the port, so a server
 * started in a terminal — with its own logs, or a debugger attached — is left
 * alone rather than fought over. For the same reason shutdown only kills what
 * this plugin actually started.
 */
function saiAutoStartPlugin(): Plugin {
  let loop: ChildProcess | null = null
  let runtime: ChildProcess | null = null
  let loopStarting = false
  let runtimeStarting = false

  type Result = { ok: boolean; detail: string }

  function ensureLoop(): Result {
    if (loop && !loop.killed && loop.exitCode === null) {
      return { ok: true, detail: 'already running' }
    }
    if (loopStarting) return { ok: true, detail: 'starting' }
    loopStarting = true
    try {
      loop = spawn('python', ['-m', 'sai', 'run', '--loop'], {
        cwd: SAI_ROOT,
        env: { ...process.env, SAI_ROOT },
        stdio: 'ignore',
        windowsHide: true,
      })
      loop.on('exit', () => {
        loop = null
        loopStarting = false
      })
      loop.on('error', () => {
        loop = null
        loopStarting = false
      })
      loopStarting = false
      return { ok: true, detail: 'spawned' }
    } catch (err) {
      loopStarting = false
      return { ok: false, detail: err instanceof Error ? err.message : 'spawn failed' }
    }
  }

  async function ensureRuntime(): Promise<Result> {
    if (await portInUse(RUNTIME_PORT)) {
      return { ok: true, detail: 'already running' }
    }
    if (runtimeStarting) return { ok: true, detail: 'starting' }
    runtimeStarting = true
    try {
      runtime = spawn('python', ['-m', 'sai.runtime.server', '--port', String(RUNTIME_PORT)], {
        cwd: SAI_ROOT,
        env: { ...process.env, SAI_ROOT },
        stdio: 'ignore',
        windowsHide: true,
      })
      runtime.on('exit', () => {
        runtime = null
        runtimeStarting = false
      })
      runtime.on('error', () => {
        runtime = null
        runtimeStarting = false
      })
      // Give it a moment to bind so the caller's next status poll is not a
      // guaranteed miss; the UI polls anyway, this just avoids one flash of
      // "still down" right after the user asked for it.
      await new Promise((r) => setTimeout(r, 900))
      runtimeStarting = false
      return { ok: await portInUse(RUNTIME_PORT), detail: 'spawned' }
    } catch (err) {
      runtimeStarting = false
      return { ok: false, detail: err instanceof Error ? err.message : 'spawn failed' }
    }
  }

  function stopSai() {
    // Only what this plugin started. A runtime someone launched in their own
    // terminal is theirs to stop.
    for (const child of [loop, runtime]) {
      if (child && !child.killed) child.kill()
    }
    loop = null
    runtime = null
  }

  return {
    name: 'sai-auto-start',
    configureServer(server) {
      // Opening the UI should be enough to have a working Sai.
      ensureLoop()
      void ensureRuntime()

      server.middlewares.use((req, res, next) => {
        if (!req.url?.startsWith('/__sai/')) return next()

        if (req.url.startsWith('/__sai/ensure')) {
          void (async () => {
            const [loopResult, runtimeResult] = [ensureLoop(), await ensureRuntime()]
            res.setHeader('Content-Type', 'application/json')
            res.end(
              JSON.stringify({
                ok: runtimeResult.ok,
                runtime: runtimeResult,
                loop: loopResult,
                port: RUNTIME_PORT,
              }),
            )
          })()
          return
        }

        // Restart works whoever started the runtime: it asks the runtime to
        // exit (through its own origin-guarded endpoint), waits for the port
        // to free, then spawns a fresh one exactly like /__sai/ensure.
        if (req.url.startsWith('/__sai/restart')) {
          void (async () => {
            try {
              await fetch(`http://127.0.0.1:${RUNTIME_PORT}/v1/runtime/shutdown`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', Origin: 'http://localhost:5173' },
                body: '{}',
              })
            } catch {
              // already down — fine, just start it
            }
            for (let i = 0; i < 25 && (await portInUse(RUNTIME_PORT)); i++) {
              await new Promise((r) => setTimeout(r, 200))
            }
            const runtimeResult = await ensureRuntime()
            res.setHeader('Content-Type', 'application/json')
            res.end(JSON.stringify({ ok: runtimeResult.ok, runtime: runtimeResult, port: RUNTIME_PORT }))
          })()
          return
        }

        if (req.url.startsWith('/__sai/status')) {
          void (async () => {
            res.setHeader('Content-Type', 'application/json')
            res.end(
              JSON.stringify({
                runtimeUp: await portInUse(RUNTIME_PORT),
                loopUp: Boolean(loop && !loop.killed && loop.exitCode === null),
                port: RUNTIME_PORT,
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

export default defineConfig({
  plugins: [react(), tailwindcss(), saiAutoStartPlugin()],
  server: {
    port: 5173,
    strictPort: false,
  },
})
