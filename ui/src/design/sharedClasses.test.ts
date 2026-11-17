/**
 * @vitest-environment node
 *
 * The 星圖 engine (features/v84/replica) writes HTML strings, and Tailwind does not read that folder
 * (`@source not` in index.css). daisyUI emits a `d-*` class only when Tailwind has seen the name, so a class
 * that only an engine string uses would have no CSS. index.css therefore lists every shared class in
 * `@source inline(...)`. This test builds the CSS with NO source file scanned and checks three things:
 * every `d-*` class a shared component writes is in the CSS, every `d-*` class an engine file writes is in
 * the CSS, and the check itself fails for a class the CSS lacks.
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { compile } from '@tailwindcss/node'
import { beforeAll, describe, expect, it } from 'vitest'

const SRC = fileURLToPath(new URL('..', import.meta.url))
const D_CLASS = /(?<![\w-])d-[a-z][a-z0-9]*(?:-[a-z0-9]+)*/g

/** The `d-*` names in the string literals of a source file. */
function dClasses(file: string): string[] {
  const strings = fs.readFileSync(file, 'utf8').match(/'[^'\n]*'|"[^"\n]*"|`[^`]*`/g) ?? []
  return [...new Set(strings.flatMap((s) => s.match(D_CLASS) ?? []))]
}

const files = (dir: string, keep: (name: string) => boolean): string[] =>
  fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const full = path.join(dir, e.name)
    return e.isDirectory() ? files(full, keep) : keep(e.name) ? [full] : []
  })

/** The classes of `names` that `css` has no rule for. */
export function missing(names: string[], css: string): string[] {
  return names.filter((name) => !new RegExp(`\\.${name}(?![\\w-])`).test(css))
}

let css = ''

beforeAll(async () => {
  const entry = path.join(SRC, 'index.css')
  // index.css without Sai's own sheets: design/components.css also names `.d-btn` and the like in its selectors,
  // and those must not count. What is left is Tailwind, the daisyUI plugin block and the `@source inline` list.
  const source = fs.readFileSync(entry, 'utf8').replace(/^@import "\.\/[^"]+";\r?\n/gm, '')
  expect(source).toContain('@plugin "daisyui"')
  expect(source).not.toContain('components.css')
  const compiler = await compile(source, { base: SRC, from: entry, onDependency: () => undefined })
  // No candidate from any file: only what index.css itself lists is built.
  css = compiler.build([])
}, 120_000)

describe('the shared classes are built without a React file that uses them', () => {
  it('every d-* class of the shared components', () => {
    const shared = files(path.join(SRC, 'components'), (n) => /\.tsx?$/.test(n) && !/\.test\./.test(n)).flatMap(dClasses)
    expect(shared.length).toBeGreaterThan(20)
    expect(missing([...new Set(shared)], css)).toEqual([])
  })

  it('every d-* class in an engine string', () => {
    const engine = files(path.join(SRC, 'features/v84/replica'), (n) => /\.(js|ts)$/.test(n) && !/\.test\./.test(n)).flatMap(dClasses)
    expect(missing([...new Set(engine)], css)).toEqual([])
  })

  it('the check fails for a class the built CSS lacks', () => {
    // daisyUI has `btn-sm`; nothing lists it, so it is not built.
    expect(missing(['d-btn', 'd-btn-sm', 'd-toggle-accent'], css)).toEqual(['d-btn-sm'])
  })
})
