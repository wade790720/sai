import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, it } from 'vitest'

const read = (path: string) => readFileSync(join(__dirname, path), 'utf8')
const tokens = read('../../design/tokens.css')

/** The value of a token in one block of tokens.css, through the var() it names. A later block wins. */
function colour(name: string, blocks: string[]): number[] {
  const value = blocks.flatMap((block) => [...block.matchAll(new RegExp(`^ *${name}: ([^;]+);`, 'gm'))]).at(-1)![1]
  const hex = /^#([0-9a-f]{6})$/.exec(value)
  if (hex) return [0, 2, 4].map((i) => parseInt(hex[1].slice(i, i + 2), 16))
  const next = /var\((--[\w-]+)\)/.exec(value)
  return next ? colour(next[1], blocks) : value.split(/[\s,]+/).slice(0, 3).map(Number)
}
const light = ([r, g, b]: number[]) => [r, g, b]
  .map((c) => c / 255).map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
  .reduce((sum, c, i) => sum + c * [0.2126, 0.7152, 0.0722][i], 0)
const contrast = (a: number[], b: number[]) => {
  const [low, high] = [light(a), light(b)].sort((x, y) => x - y)
  return (high + 0.05) / (low + 0.05)
}

it.each([['dark', '.v84-workspace {'], ['light', '.v84-workspace[data-theme=light] {']])('the failure text of a docs page is readable on the %s theme', (_, last) => {
  const block = (head: string) => tokens.split(`\n${head}`)[1].split('\n}')[0]
  const blocks = [tokens.slice(0, tokens.indexOf('\n}')), block('.v84-workspace {'), block(last)]
  const names = [...read('docs.css').matchAll(/ color: var\((--sai-rose-\d)\)/g)].map((m) => m[1])
  expect(names.length).toBeGreaterThan(0)
  for (const name of names) expect(contrast(colour(name, blocks), colour('--v-bg', blocks))).toBeGreaterThanOrEqual(4.5)
})
