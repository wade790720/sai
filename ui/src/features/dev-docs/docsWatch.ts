import type { Plugin } from 'vite'

/**
 * DEV-DOCS-PORTAL-001: while vite serves, a change under docs/ re-runs
 * build_docs_bundle.py (debounced), and vite's own HMR then reloads
 * ui/src/generated/docs.bundle.json. No node imports here: vite.config.ts
 * passes the rebuild, so this file type-checks with the app too.
 */
export interface DocsWatchOptions {
  /** Absolute path of the docs/ folder (the bundle's inputs). */
  docsDir: string
  /** Off unless the dev autostart policy allows it (`npm run dev`, or an isolated smoke). */
  enabled: boolean
  rebuild: () => Promise<void>
  debounceMs?: number
  log?: (message: string) => void
}

const norm = (p: string) => p.replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase()

export function docsWatchPlugin({ docsDir, enabled, rebuild, debounceMs = 500, log = console.log }: DocsWatchOptions): Plugin {
  return {
    name: 'sai-docs-watch',
    apply: 'serve',
    configureServer(server) {
      if (!enabled) {
        log('[sai-docs-watch] off: the autostart policy does not allow it')
        return
      }
      const prefix = `${norm(docsDir)}/`
      let timer: ReturnType<typeof setTimeout> | undefined
      let running = false
      let again = false
      const run = async () => {
        if (running) { again = true; return }
        running = true
        try {
          await rebuild()
        } catch (err) {
          log(`[sai-docs-watch] build_docs_bundle failed: ${err instanceof Error ? err.message : String(err)}`)
        } finally {
          running = false
          // A change during a rebuild gets one more rebuild, so the bundle never stays behind the files.
          if (again) { again = false; schedule() }
        }
      }
      const schedule = () => {
        if (timer) clearTimeout(timer)
        timer = setTimeout(() => void run(), debounceMs)
      }
      const onFile = (file: string) => { if (norm(file).startsWith(prefix)) schedule() }
      server.watcher.add(docsDir)
      for (const event of ['add', 'change', 'unlink'] as const) server.watcher.on(event, onFile)
      server.httpServer?.once('close', () => { if (timer) clearTimeout(timer) })
    },
  }
}
