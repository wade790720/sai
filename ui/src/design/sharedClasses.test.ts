/** @vitest-environment node */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { compile } from '@tailwindcss/node'
import { beforeAll, describe, expect, it } from 'vitest'

const SRC = fileURLToPath(new URL('..', import.meta.url))
const D_CLASS = /(?<![\w-])d-[a-z][a-z0-9]*(?:-[a-z0-9]+)*/g

function dClasses(file: string): string[] {
  const strings = fs.readFileSync(file, 'utf8').match(/'[^'\n]*'|"[^"\n]*"|`[^`]*`/g) ?? []
  return [...new Set(strings.flatMap((s) => s.match(D_CLASS) ?? []))]
}

const files = (dir: string, keep: (name: string) => boolean): string[] =>
  fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const full = path.join(dir, e.name)
    return e.isDirectory() ? files(full, keep) : keep(e.name) ? [full] : []
  })

export function missing(names: string[], css: string): string[] {
  return names.filter((name) => !new RegExp(`\\.${name}(?![\\w-])`).test(css))
}

let css = ''

beforeAll(async () => {
  const entry = path.join(SRC, 'index.css')
  const source = fs.readFileSync(entry, 'utf8').replace(/^@import "\.\/[^"]+";\r?\n/gm, '')
  expect(source).toContain('@plugin "daisyui"')
  expect(source).not.toContain('components.css')
  const compiler = await compile(source, { base: SRC, from: entry, onDependency: () => undefined })
  // build([]) adds no candidate, so only the `@source inline` list is built.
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
    expect(missing(['d-btn', 'd-btn-sm', 'd-toggle-accent'], css)).toEqual(['d-btn-sm'])
  })
})
