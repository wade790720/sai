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
 * A screen does not style its own controls either. In each ui/src/features/**\/*.css file a rule counts when
 * its selector names a native control element or a *-switch / *-toggle class, when it sets `appearance`, or
 * when it targets a shared class (d-*, sai-row) and sets anything but layout (LAYOUT below). The look of a
 * control lives in ui/src/design/components.css.
 *
 * native-controls.allowlist.json names each file that still has some (`entries` for tags, `css` for rules),
 * with the count and the reason. The count must equal what the file has: one more fails (a new native
 * control), one less fails too (lower the entry), so the list stays true and only goes down.
 */
import { readdirSync, readFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'
import allowlist from './native-controls.allowlist.json'

const SRC = join(__dirname, '..')
const NATIVE = /<(?:button|input|select|textarea)\b([^>]*)|createElement\(\s*['"`](?:button|input|select|textarea)['"`]/g
const SHARED_CLASS = /\bclass=\\?["'][^"'\\]*(?<![\w-])(?:d-[a-z]|sai-row(?![\w-]))/

/** Native control tags in a source text; comments do not count. `htmlStrings`: a tag with a shared class is fine. */
function nativeControls(text: string, htmlStrings = false): number {
  // Only comments that open a line or a JSX brace: a "/*" inside a string ("/next/*") must not hide code.
  const code = text
    .replace(/^\s*\/\*[\s\S]*?\*\//gm, '')
    .replace(/\{\/\*[\s\S]*?\*\/\}/g, '')
    .replace(/^\s*\/\/.*$/gm, '')
  return [...code.matchAll(NATIVE)].filter((m) => !(htmlStrings && m[1] !== undefined && SHARED_CLASS.test(m[1]))).length
}

const CONTROL_SELECTOR = /(?:^|[\s>+~(,])(?:button|input|select|textarea)(?![\w-])|\.(?!d-)[\w-]*-(?:switch|toggle)(?![\w-])/
const SHARED_SELECTOR = /\.(?:d-[a-z][\w-]*|sai-row)(?![\w-])/
const LAYOUT =
  /^(?:display|position|top|right|bottom|left|inset(?:-[a-z-]+)?|z-index|(?:min-|max-)?(?:width|height|inline-size|block-size)|margin(?:-[a-z-]+)?|flex(?:-[a-z]+)?|grid(?:-[a-z-]+)?|align-self|justify-self|place-self|order|vertical-align)$/

/** Rules of a stylesheet that style a control (see the header). */
function controlRules(css: string): number {
  const rules = [...css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)]
  return rules.filter(([, sel, body]) => {
    if (/^\s*@/.test(sel)) return false
    const props = [...body.matchAll(/(?:^|;)\s*([\w-]+)\s*:/g)].map((m) => m[1])
    return CONTROL_SELECTOR.test(sel)
      || props.some((p) => /^(?:-webkit-)?appearance$/.test(p))
      || (SHARED_SELECTOR.test(sel) && props.some((p) => !LAYOUT.test(p)))
  }).length
}

function files(dir: string, ext: RegExp): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = join(dir, e.name)
    return e.isDirectory() ? files(p, ext) : ext.test(e.name) ? [p] : []
  })
}
const rel = (p: string) => relative(SRC, p).replace(/\\/g, '/')

const actual = Object.fromEntries(
  files(SRC, /\.(tsx?|jsx?|mjs)$/)
    .map(rel)
    .filter((f) => !f.startsWith('components/') && !/\.(test|spec)\.[jt]sx?$/.test(f))
    .map((f) => [f, nativeControls(readFileSync(join(SRC, f), 'utf8'), !/x$/.test(f))] as const)
    .filter(([, n]) => n > 0),
)
const actualCss = Object.fromEntries(
  files(join(SRC, 'features'), /\.css$/)
    .map((p) => [rel(p), controlRules(readFileSync(p, 'utf8'))] as const)
    .filter(([, n]) => n > 0),
)

/** Files whose count differs from the allowlist; a file not listed is allowed 0. */
function mismatches(now: Record<string, number>, list: { file: string; count: number }[]) {
  const allowed: Record<string, number> = Object.fromEntries(list.map((e) => [e.file, e.count]))
  return [...new Set([...Object.keys(now), ...Object.keys(allowed)])]
    .map((file) => ({ file, now: now[file] ?? 0, allowed: allowed[file] ?? 0 }))
    .filter((r) => r.now !== r.allowed)
}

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
    expect(nativeControls('<button class="sai-row-foo">', true)).toBe(1)
    expect(nativeControls('<button className="d-btn">x</button>')).toBe(1)
    // a "/*" inside a string is not a comment
    expect(nativeControls('const p = "/next/*"\n<button>a</button>\nconst q = 1 */')).toBe(1)
    expect(nativeControls("const el = document.createElement('textarea')")).toBe(1)
  })

  it('counts the rules of a stylesheet that style a control', () => {
    expect(controlRules('.foo-switch { width: 28px }')).toBe(1)
    expect(controlRules('.x button { color: red }')).toBe(1)
    expect(controlRules('.a{appearance:none} .b > input[type=range]:hover{opacity:.5} .c-toggle:checked{top:1px}')).toBe(3)
    expect(controlRules('@media (max-width: 900px) { .x select { margin: 0 } }')).toBe(1)
    // layout on a shared class is fine; its look belongs to components.css
    expect(controlRules('.libsearch .d-input { width: 100%; margin-top: 4px } .x > .d-btn { flex: 1 }')).toBe(0)
    expect(controlRules('.x .d-btn { color: red } .y .d-toggle { background: yellow }')).toBe(2)
    expect(controlRules('.button-row, .input-hint, #select, [type=button] { color: red } /* button { } */')).toBe(0)
  })

  it('every entry has a reason and appears once', () => {
    for (const list of [allowlist.entries, allowlist.css]) {
      const names = list.map((e) => e.file)
      expect(new Set(names).size).toBe(names.length)
      expect(list.filter((e) => !e.reason?.trim() || !(e.count > 0))).toEqual([])
    }
  })

  // Native elements this check does not count (<details>, <progress>, role=button divs) are listed too,
  // so every exception is in one place; an entry fails when its file no longer has the marker.
  it('every not-counted exception is still in its file', () => {
    const gone = allowlist.notCounted.filter((e) => !e.reason.trim() || !readFileSync(join(SRC, e.file), 'utf8').includes(e.marker))
    expect(gone, 'the exception is gone: delete its notCounted entry').toEqual([])
  })

  it('each file has exactly the native controls of its allowlist entry', () => {
    expect(
      mismatches(actual, allowlist.entries),
      'now > allowed: use a shared control from ui/src/components (see docs/handbook/reference/developer/design-rules.md). '
        + 'now < allowed: lower the entry in ui/src/design/native-controls.allowlist.json (remove it at 0).',
    ).toEqual([])
  })

  it('each feature stylesheet has exactly the control rules of its allowlist css entry', () => {
    expect(
      mismatches(actualCss, allowlist.css),
      'now > allowed: a screen sets only layout on shared controls; their look is in ui/src/design/components.css '
        + '(see docs/handbook/reference/developer/design-rules.md). '
        + 'now < allowed: lower the css entry in ui/src/design/native-controls.allowlist.json (remove it at 0).',
    ).toEqual([])
  })
})
