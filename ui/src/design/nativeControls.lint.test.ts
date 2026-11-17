/**
 * @vitest-environment node
 *
 * Screens use the shared controls of ui/src/components, never their own. Outside that folder a source file
 * may not write a native <button>, <input>, <select> or <textarea>. The check reads the text of the file, so
 * it covers JSX and the HTML strings of the 星圖 engine (engine.js, markup.ts, letter.ts) alike.
 *
 * An HTML string cannot hold a React component, so in a .ts/.js file a tag that carries a shared class
 * (d-*, or sai-row) is the shared control and does not count. In JSX every native tag counts: use the
 * component. components.test.tsx pins each component's class list against an engine-style string, and
 * sharedClasses.test.ts checks that every d-* class an engine file writes is built.
 *
 * native-controls.allowlist.json names each file that still has some, with the count and the reason. The
 * count must equal what the file has: one more fails (a new native control), one less fails too (lower the
 * entry), so the list stays true and only goes down.
 */
import { readdirSync, readFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'
import allowlist from './native-controls.allowlist.json'

const SRC = join(__dirname, '..')
const NATIVE = /<(?:button|input|select|textarea)\b([^>]*)/g
const SHARED_CLASS = /\bclass=\\?["'][^"'\\]*(?<![\w-])(?:d-[a-z]|sai-row\b)/

/** Native control tags in a source text; comments do not count. `htmlStrings`: a tag with a shared class is fine. */
function nativeControls(text: string, htmlStrings = false): number {
  const code = text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
  return [...code.matchAll(NATIVE)].filter((m) => !(htmlStrings && SHARED_CLASS.test(m[1]))).length
}

function sourceFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = join(dir, e.name)
    return e.isDirectory() ? sourceFiles(p) : /\.(tsx?|jsx?|mjs)$/.test(e.name) ? [p] : []
  })
}

const actual = Object.fromEntries(
  sourceFiles(SRC)
    .map((p) => relative(SRC, p).replace(/\\/g, '/'))
    .filter((rel) => !rel.startsWith('components/') && !/\.(test|spec)\.[jt]sx?$/.test(rel))
    .map((rel) => [rel, nativeControls(readFileSync(join(SRC, rel), 'utf8'), !/x$/.test(rel))] as const)
    .filter(([, n]) => n > 0),
)

describe('native controls outside ui/src/components', () => {
  it('counts native control tags and skips comments', () => {
    expect(nativeControls('<button type="button">a</button><input/><select></select><textarea/>')).toBe(4)
    expect(nativeControls('`<button class="d-btn">${x}</button>`')).toBe(1)
    expect(nativeControls('<Button variant="text" /><Input /><buttonish/><inputs/>')).toBe(0)
    expect(nativeControls('/* a native <button> */\n  // or <input>\n{/* <select> */}')).toBe(0)
    // HTML strings: the shared classes are the shared control; JSX must use the component
    expect(nativeControls('`<button class="d-btn d-btn-primary">a</button><button class="opt pri">b</button>`', true)).toBe(1)
    expect(nativeControls('"<input class=\\"d-input\\"><button class=\\"x sai-row\\">"', true)).toBe(0)
    expect(nativeControls('<button class="sai-rowx odd-x"><textarea class="lnote">', true)).toBe(2)
    expect(nativeControls('<button className="d-btn">x</button>')).toBe(1)
  })

  it('every entry has a reason and appears once', () => {
    const files = allowlist.entries.map((e) => e.file)
    expect(new Set(files).size).toBe(files.length)
    expect(allowlist.entries.filter((e) => !e.reason?.trim() || !(e.count > 0))).toEqual([])
  })

  // Native elements this check does not count (<details>, <progress>, role=button divs) are listed too,
  // so every exception is in one place; an entry fails when its file no longer has the marker.
  it('every not-counted exception is still in its file', () => {
    const gone = allowlist.notCounted.filter((e) => !e.reason.trim() || !readFileSync(join(SRC, e.file), 'utf8').includes(e.marker))
    expect(gone, 'the exception is gone: delete its notCounted entry').toEqual([])
  })

  it('each file has exactly the native controls of its allowlist entry', () => {
    const allowed: Record<string, number> = Object.fromEntries(allowlist.entries.map((e) => [e.file, e.count]))
    const wrong = [...new Set([...Object.keys(actual), ...Object.keys(allowed)])]
      .map((file) => ({ file, now: actual[file] ?? 0, allowed: allowed[file] ?? 0 }))
      .filter((r) => r.now !== r.allowed)
    expect(
      wrong,
      'now > allowed: use a shared control from ui/src/components (see docs/handbook/reference/developer/design-rules.md). '
        + 'now < allowed: lower the entry in ui/src/design/native-controls.allowlist.json (remove it at 0).',
    ).toEqual([])
  })
})
