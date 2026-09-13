import { defineConfig, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { spawn, type ChildProcess } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const SAI_ROOT = path.resolve(__dirname, '..')

function saiAutoStartPlugin(): Plugin {
  let child: ChildProcess | null = null
  let starting = false

  function ensureSai(): { ok: boolean; detail: string } {
    if (child && !child.killed && child.exitCode === null) {
      return { ok: true, detail: 'already running' }
    }
    if (starting) {
      return { ok: true, detail: 'starting' }
    }
    starting = true
    try {
      child = spawn('python', ['-m', 'sai', 'run', '--loop'], {
        cwd: SAI_ROOT,
        env: { ...process.env, SAI_ROOT },
        stdio: 'ignore',
        windowsHide: true,
      })
      child.on('exit', () => {
        child = null
        starting = false
      })
      child.on('error', () => {
        child = null
        starting = false
      })
      starting = false
      return { ok: true, detail: 'spawned' }
    } catch (err) {
      starting = false
      return {
        ok: false,
        detail: err instanceof Error ? err.message : 'spawn failed',
      }
    }
  }

  function stopSai() {
    if (child && !child.killed) {
      child.kill()
      child = null
    }
  }

  return {
    name: 'sai-auto-start',
    configureServer(server) {
      // Start with Vite so opening the UI does not require start_sai.bat
      ensureSai()

      server.middlewares.use((req, res, next) => {
        if (req.url?.startsWith('/__sai/ensure')) {
          const result = ensureSai()
          res.setHeader('Content-Type', 'application/json')
          res.end(JSON.stringify({ ...result, demo: true }))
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
