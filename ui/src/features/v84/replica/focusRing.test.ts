/**
 * The engine buttons reset with `all:unset`, so one shared rule draws their keyboard focus ring.
 * A slip once joined that selector list onto the next rule: the ring went away and focused buttons changed font size.
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

const css = readFileSync(join(__dirname, 'replica.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((m) => ({ sel: m[1].split(',').map((s) => s.trim()), body: m[2] }))

describe('replica engine focus ring', () => {
  it.each(['.v84r .seg button:focus-visible', '.v84r .nav:focus-visible', '.v84r #zoom button:focus-visible'])('%s draws a 2px outline and sets no font size', (sel) => {
    const hits = rules.filter((r) => r.sel.includes(sel))
    expect(hits.some((r) => r.body.includes('outline:2px'))).toBe(true)
    expect(hits.some((r) => /font-size/.test(r.body))).toBe(false)
  })

  it('leaves the shared controls and the shared menu rows out of the button reset and the engine ring', () => {
    const excluded = [...css.matchAll(/\.v84r button:where\(:not\(([^)]*)\)\)/g)].map((m) => m[1].split(','))
    expect(excluded).toHaveLength(2) // the font/colour reset and the focus ring
    for (const list of excluded) expect(list).toEqual(expect.arrayContaining(['.d-btn', '.d-link', '.d-toggle', '[role=menuitem]', '[role=menuitemcheckbox]']))
  })
})
