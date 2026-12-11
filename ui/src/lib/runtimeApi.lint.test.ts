/** @vitest-environment node */
import { readdirSync, readFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'
import allowlist from './runtime-api.allowlist.json'

const SRC = join(__dirname, '..')
// fetch is counted when called, optionally called (?.), or reached through .call/.bind/.apply or ['fetch'].
const NETWORK =
  /(?:(?<![\w$.])|(?<=\b(?:window|globalThis|self)\.))fetch\s*(?:\?\.\s*)?(?:\(|\.\s*(?:call|bind|apply)\b)|\[\s*['"`](?:fetch|sendBeacon)['"`]\s*\]|\bnavigator\.sendBeacon\s*(?:\?\.\s*)?\(|\bnew\s+(?:EventSource|WebSocket)\b|\bXMLHttpRequest\b/g

// Only whole-line // comments are dropped: a trailing one cannot be told from ' //' inside a string,
// and counting a fetch( in a comment is safer than missing one in code.
function networkCalls(text: string): number {
  const code = text
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/^\s*\/\/.*$/gm, '')
  return [...code.matchAll(NETWORK)].length
}

function files(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = join(dir, e.name)
    return e.isDirectory() ? files(p) : /\.(tsx?|jsx?|mjs)$/.test(e.name) ? [p] : []
  })
}

const actual = Object.fromEntries(
  files(SRC)
    .map((p) => relative(SRC, p).replace(/\\/g, '/'))
    .filter((f) => f !== 'lib/runtimeApi.ts' && !f.startsWith('lib/runtimeApi/') && !/\.(test|spec)\.[jt]sx?$/.test(f) && !f.startsWith('test/'))
    .map((f) => [f, networkCalls(readFileSync(join(SRC, f), 'utf8'))] as const)
    .filter(([, n]) => n > 0),
)

describe('screens reach the runtime only through lib/runtimeApi', () => {
  it('counts direct network calls and skips comments', () => {
    expect(networkCalls("fetch('/v1/chat')\nwindow.fetch(u)\nnew EventSource(u)\nnew WebSocket(u)")).toBe(4)
    expect(networkCalls('const x = new XMLHttpRequest()\nnavigator.sendBeacon(u, b)')).toBe(2)
    expect(networkCalls('runtimeApi.fetchClaims()\nprefetch(x)\nconst fetcher = 1\n// fetch(u)\n/* fetch(u) */')).toBe(0)
    expect(networkCalls('globalThis.fetch?.(u)\nfetch?.(u)\nfetch.call(null, u)\nconst f = fetch.bind(window)')).toBe(4)
    expect(networkCalls(`window['fetch'](u)\nnavigator["sendBeacon"](u, b)\nnavigator.sendBeacon?.(u)`)).toBe(3)
    expect(networkCalls("const url = 'http://x'; fetch(u)\nconst s = 'a //b'; fetch(u)")).toBe(2)
  })

  it('every entry has a reason and appears once', () => {
    const names = allowlist.entries.map((e) => e.file)
    expect(new Set(names).size).toBe(names.length)
    expect(allowlist.entries.filter((e) => !e.reason.trim() || !(e.count > 0))).toEqual([])
  })

  it('each file has exactly the direct network calls of its allowlist entry', () => {
    const allowed: Record<string, number> = Object.fromEntries(allowlist.entries.map((e) => [e.file, e.count]))
    const wrong = [...new Set([...Object.keys(actual), ...Object.keys(allowed)])]
      .map((file) => ({ file, now: actual[file] ?? 0, allowed: allowed[file] ?? 0 }))
      .filter((r) => r.now !== r.allowed)
    expect(
      wrong,
      'now > allowed: call the runtime through a function in ui/src/lib/runtimeApi/<feature>.ts. '
        + 'now < allowed: lower the entry in ui/src/lib/runtime-api.allowlist.json (remove it at 0).',
    ).toEqual([])
  })
})
