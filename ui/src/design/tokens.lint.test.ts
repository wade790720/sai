import { readdirSync, readFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'

// UIUX-FIX-TOKENS-001: colors and font sizes come from design/tokens.css.
// LEFT counts the one-off colors still written in place (each used once or twice; folding them
// would change how they look). A count may only go down: lower it when you move a color to a token.
//
// UIUX-SPACING-LINT-001: padding / gap / margin / border-radius raw px use SPACE_LEFT the same way.
// width / height / top / left and other layout px stay out of this gate.
const SRC = join(__dirname, '..')
const LEFT: Record<string, number> = {
  'features/dev-docs/roadmap-map.css': 8, // the roadmap status colors and node fills
  'features/docs/docs.css': 20,
  'features/docs/sai-flow.css': 14,
  'features/home/home.css': 13,
  'features/home/homeUx.css': 17,
  'features/runtime/runtimeCircuit.css': 9,
  'features/sai-home/daily/daily.css': 6,
  'features/sai-home/highlight/highlight.css': 9,
  'features/sai-home/knowledge/knowledge.css': 6,
  'features/sai-home/knowledge/library/library.css': 3,
  'features/sai-home/sandbox/sandbox.css': 2,
  'features/sai-home/settings/sai-setup.css': 1,
  'features/sai-home/shell/sai-home-next.css': 9,
  'features/sai-home/skills/skills.css': 2,
  'features/sai-home/video/video.css': 5,
  'features/settings/settings.css': 1,
  'i18n/LanguageSwitcher.css': 6,
}

const SPACE_LEFT: Record<string, number> = {
  'components/surface-shell.css': 1,
  'features/dev-docs/dev-docs.css': 17,
  'features/dev-docs/roadmap-map.css': 42,
  'features/docs/architecture-atlas.css': 5,
  'features/docs/docs.css': 14,
  'features/docs/reading.css': 8,
  'features/docs/sai-flow.css': 1,
  'features/home/attachments/attachments.css': 4,
  'features/home/home.css': 24,
  'features/home/homeUx.css': 10,
  'features/runtime/runtimeCircuit.css': 3,
  'features/sai-home/chat/chat.css': 9,
  'features/sai-home/daily/daily.css': 21,
  'features/sai-home/growth/growth.css': 6,
  'features/sai-home/highlight/highlight.css': 7,
  'features/sai-home/knowledge/knowledge.css': 13,
  'features/sai-home/knowledge/library/library.css': 16,
  'features/sai-home/sandbox/sandbox.css': 1,
  'features/sai-home/self/aboutYou.css': 2,
  'features/sai-home/self/selfDocument.css': 2,
  'features/sai-home/settings/sai-setup.css': 5,
  'features/sai-home/shell/sai-home-next.css': 15,
  'features/sai-home/skills/skills.css': 11,
  'features/sai-home/tour/tour.css': 2,
  'features/sai-home/video/video.css': 7,
  'features/search/global-search.css': 3,
  'features/settings/model-picker.css': 2,
  'features/settings/settings.css': 2,
  'features/v84/library/library.css': 91,
  'features/v84/replica/replica.css': 375,
  'features/v84/workspace.css': 45,
  'i18n/LanguageSwitcher.css': 2,
}

const SPACE_PROP =
  /(?<![\w-])(?:padding(?:-(?:top|right|bottom|left|inline(?:-start|-end)?|block(?:-start|-end)?)?)?|gap|row-gap|column-gap|margin(?:-(?:top|right|bottom|left|inline(?:-start|-end)?|block(?:-start|-end)?)?)?|border-radius)\s*:[^;{}]*?(?<![\w.-])\d+(?:\.\d+)?px/g

function cssFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = join(dir, e.name)
    return e.isDirectory() ? cssFiles(p) : e.name.endsWith('.css') ? [p] : []
  })
}

const files = cssFiles(SRC)
  .map((p) => ({ rel: relative(SRC, p).replace(/\\/g, '/'), text: readFileSync(p, 'utf8') }))
  .filter((f) => f.rel !== 'design/tokens.css')
  // comments and url() bodies (inline SVG) are not styles
  .map((f) => ({ ...f, text: f.text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/url\([^)]*\)/g, '') }))

function colorLiterals(css: string): number {
  const hex = [...css.matchAll(/#([0-9a-fA-F]{3,8})\b/g)].filter((m) => [3, 4, 6, 8].includes(m[1].length)).length
  const rgb = (css.match(/rgba?\(\s*\d+[\s,]+\d+[\s,]+\d+/g) ?? []).length
  return hex + rgb
}

function pxFontSizes(css: string): string[] {
  return [...css.matchAll(/(?<![\w-])font(?:-size)?\s*:[^;{}]*?(?<![\w.-])\d+(?:\.\d+)?px/g)].map((m) => m[0])
}

function spacePxLiterals(css: string): string[] {
  return [...css.matchAll(SPACE_PROP)].map((m) => m[0])
}

describe('design tokens (UIUX-FIX-TOKENS-001)', () => {
  it('counts color literals and px font sizes', () => {
    expect(colorLiterals('a{color:#fff;background:rgba(0, 0, 0, .5);border-color:rgb(1 2 3 / 50%)}')).toBe(3)
    expect(colorLiterals('a{color:var(--sai-text);background:rgb(var(--sai-black-rgb) / 0.5)}')).toBe(0)
    expect(pxFontSizes('a{font: 500 9.5px var(--sai-mono); font-size: 12px}')).toHaveLength(2)
    expect(pxFontSizes('a{font: 500 var(--sai-fs-9-5) var(--sai-mono); --sai-tab-font: var(--sai-fs-13)}')).toHaveLength(0)
  })

  it('counts spacing and radius px literals', () => {
    expect(spacePxLiterals('a{padding:12px;gap:8px;margin-top:4px;border-radius:6px}')).toHaveLength(4)
    expect(spacePxLiterals('a{padding:var(--sai-space-12);gap:var(--sai-space-8);border-radius:var(--sai-radius-6)}')).toHaveLength(0)
    expect(spacePxLiterals('a{width:120px;height:40px;top:8px;left:12px}')).toHaveLength(0)
    expect(spacePxLiterals('a{--sai-tab-gap:12px;padding:var(--sai-tab-gap)}')).toHaveLength(0)
  })

  it('adds no hard-coded color outside the token file', () => {
    const over = files
      .map((f) => ({ file: f.rel, now: colorLiterals(f.text), allowed: LEFT[f.rel] ?? 0 }))
      .filter((r) => r.now > r.allowed)
    expect(over, 'use a --sai-* color token (design/tokens.css) instead of a hex/rgb value').toEqual([])
  })

  it('writes every font size through a --sai-fs-* step', () => {
    const raw = files.flatMap((f) => pxFontSizes(f.text).map((d) => `${f.rel}: ${d}`))
    expect(raw, 'use var(--sai-fs-N) from design/tokens.css').toEqual([])
  })

  it('draws every keyboard focus ring solid, never dashed', () => {
    const dashed = (css: string) => [...css.matchAll(/([^{}]*:focus-visible[^{}]*)\{([^}]*)\}/g)]
      .filter((m) => /outline\s*:[^;]*dashed/.test(m[2]))
      .map((m) => m[1].trim())
    expect(dashed('a:focus-visible { outline: 1px dashed red; } b.is-dragging { outline: 1px dashed red; }')).toEqual(['a:focus-visible'])
    const bad = files.flatMap((f) => dashed(f.text).map((sel) => `${f.rel}: ${sel}`))
    expect(bad, 'use outline: var(--sai-focus-ring) (design/tokens.css)').toEqual([])
  })

  it('keeps the old --sn-*/--k2-* color sets merged into --sai-*', () => {
    const defs = files.flatMap((f) => [...f.text.matchAll(/--(?:sn|k2)-(?:bg|ink(?:-[23])?|line|panel|hl|violet|mono|ease)\s*:\s*([^;]+)/g)]
      .filter((m) => !m[1].trim().startsWith('var(--sai-'))
      .map((m) => `${f.rel}: ${m[0]}`))
    expect(defs, 'define colors in design/tokens.css, not in a feature stylesheet').toEqual([])
  })

  it('adds no hard-coded spacing or radius outside the token file', () => {
    const over = files
      .map((f) => ({ file: f.rel, now: spacePxLiterals(f.text).length, allowed: SPACE_LEFT[f.rel] ?? 0 }))
      .filter((r) => r.now > r.allowed)
    expect(over, 'use var(--sai-space-N) or var(--sai-radius-N) from design/tokens.css').toEqual([])
  })
})
