import { describe, expect, it, vi } from 'vitest'
import type { ViteDevServer } from 'vite'
import { docsWatchPlugin } from './docsWatch'

/** A dev server with only the watcher the plugin uses. */
function fakeServer() {
  const handlers: Record<string, ((file: string) => void)[]> = {}
  const added: string[] = []
  const watcher = {
    add: (p: string) => { added.push(p) },
    on: (event: string, fn: (file: string) => void) => { (handlers[event] ??= []).push(fn) },
  }
  const emit = (event: string, file: string) => handlers[event]?.forEach((fn) => fn(file))
  return { server: { watcher, httpServer: null } as unknown as ViteDevServer, added, emit }
}

const DOCS = 'C:\\repo\\docs'
const start = (plugin: ReturnType<typeof docsWatchPlugin>, server: ViteDevServer) =>
  (plugin.configureServer as (s: ViteDevServer) => void)(server)

describe('docs watcher (DEV-DOCS-PORTAL-001 §4 test 3)', () => {
  it('rebuilds the bundle within 2 s of a handbook change, once per burst', async () => {
    let builtAt = 0
    const rebuild = vi.fn(async () => { builtAt = Date.now() })
    const { server, added, emit } = fakeServer()
    start(docsWatchPlugin({ docsDir: DOCS, enabled: true, rebuild, log: () => {} }), server)
    expect(added).toEqual([DOCS])

    const savedAt = Date.now()
    // An editor save: a fake test page written three times in quick succession.
    for (let i = 0; i < 3; i++) emit('change', 'C:/repo/docs/handbook/00-start-here/__fake_watch_test__.md')
    await vi.waitFor(() => expect(rebuild).toHaveBeenCalledTimes(1), { timeout: 2000, interval: 20 })
    expect(builtAt - savedAt).toBeLessThan(2000)
    expect(builtAt - savedAt).toBeGreaterThanOrEqual(450)
  })

  it('ignores files outside docs/ and adds or removes pages too', async () => {
    const rebuild = vi.fn(async () => {})
    const { server, emit } = fakeServer()
    start(docsWatchPlugin({ docsDir: DOCS, enabled: true, rebuild, debounceMs: 10, log: () => {} }), server)
    emit('change', 'C:\\repo\\ui\\src\\generated\\docs.bundle.json')
    emit('change', 'C:\\repo\\docs-other\\x.md')
    await new Promise((r) => setTimeout(r, 60))
    expect(rebuild).not.toHaveBeenCalled()
    emit('unlink', 'c:\\REPO\\docs\\handbook\\old.md')
    await vi.waitFor(() => expect(rebuild).toHaveBeenCalledTimes(1), { timeout: 500 })
  })

  it('runs once more when a change lands during a rebuild, and survives a failed one', async () => {
    let release: () => void = () => {}
    const rebuild = vi.fn(() => new Promise<void>((resolve, reject) => {
      release = rebuild.mock.calls.length === 1 ? () => reject(new Error('boom')) : resolve
    }))
    const log = vi.fn()
    const { server, emit } = fakeServer()
    start(docsWatchPlugin({ docsDir: DOCS, enabled: true, rebuild, debounceMs: 10, log }), server)
    emit('change', 'C:/repo/docs/source/ROADMAP.yaml')
    await vi.waitFor(() => expect(rebuild).toHaveBeenCalledTimes(1), { timeout: 500 })
    emit('change', 'C:/repo/docs/source/ROADMAP.yaml')
    await new Promise((r) => setTimeout(r, 40))
    release()
    await vi.waitFor(() => expect(rebuild).toHaveBeenCalledTimes(2), { timeout: 500 })
    expect(log).toHaveBeenCalledWith(expect.stringContaining('boom'))
  })

  it('watches nothing when the autostart policy is off', () => {
    const { server, added } = fakeServer()
    start(docsWatchPlugin({ docsDir: DOCS, enabled: false, rebuild: async () => {}, log: () => {} }), server)
    expect(added).toEqual([])
  })
})
