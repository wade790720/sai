import { readdirSync, readFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'

// UIUX-FIX-TOKENS-001: LEFT counts the one-off colors still written in place; folding them into tokens would
// change how they look. UIUX-SPACING-LINT-001: SPACE_LEFT does the same for padding, gap, margin and radius px.
const SRC = join(__dirname, '..')
const LEFT: Record<string, number> = {
  'features/dev-docs/roadmap-map.css': 8,
  'features/docs/docs.css': 20,
  'features/docs/sai-flow.css': 14,
}

const NEW_UI = [
  'components/',
  'design/components.css',
  'features/v84/',
  'features/search/',
  'features/settings/',
  'features/home/home.css',
  'features/home/homeUx.css',
  'features/home/attachments/',
  'features/sai-home/chat/',
  'features/sai-home/highlight/',
  'features/sai-home/self/',
  'features/sai-home/shell/',
  'features/sai-home/settings/',
  'features/sai-home/growth/',
  'i18n/LanguageSwitcher.css',
]

const SPACE_LEFT: Record<string, number> = {
}

const SPACE_PROP =
  /(?<![\w-])(?:padding(?:-(?:top|right|bottom|left|inline(?:-start|-end)?|block(?:-start|-end)?)?)?|gap|row-gap|column-gap|margin(?:-(?:top|right|bottom|left|inline(?:-start|-end)?|block(?:-start|-end)?)?)?|border-radius)\s*:[^;{}]*?(?<![\w.-])\d+(?:\.\d+)?px/g

function walk(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = join(dir, e.name)
    return e.isDirectory() ? walk(p) : [p]
  })
}

const all = walk(SRC).map((p) => relative(SRC, p).replace(/\\/g, '/'))
const files = all.filter((rel) => rel.endsWith('.css') && rel !== 'design/tokens.css')
  .map((rel) => ({ rel, text: readFileSync(join(SRC, rel), 'utf8') }))
  .map((f) => ({ ...f, text: f.text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/url\([^)]*\)/g, '') }))

function colorLiterals(css: string): number {
  const hex = [...css.matchAll(/#([0-9a-fA-F]{3,8})\b/g)].filter((m) => [3, 4, 6, 8].includes(m[1].length)).length
  const rgb = (css.match(/rgba?\(\s*\d+[\s,]+\d+[\s,]+\d+/g) ?? []).length
  return hex + rgb
}

function pxFontSizes(css: string): string[] {
  return [...css.matchAll(/(?<![\w-])font(?:-size)?\s*:[^;{}]*?(?<![\w.-])\d+(?:\.\d+)?px/gi)].map((m) => m[0])
}

function spacePxLiterals(css: string): string[] {
  return [...css.matchAll(SPACE_PROP)].map((m) => m[0])
}

const TOKEN_DEFS = new Map(
  [...readFileSync(join(SRC, 'design/tokens.css'), 'utf8').matchAll(/(--sai-fs-[\w-]+)\s*:\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]),
)

function fsPx(name: string, defs: Map<string, string> = TOKEN_DEFS): number | null {
  const value = defs.get(name)
  if (!value) return null
  const ref = value.match(/^var\((--sai-fs-[\w-]+)\)$/)
  return ref ? fsPx(ref[1], defs) : value.endsWith('px') ? parseFloat(value) : null
}

const FONT_DECL = /(?<![\w-])font(?:-size)?\s*:([^;{}]*)/g
const MIN_TEXT_PX = 12
// The developer roadmap pages are a protected path this rule does not reach; their small steps stay in tokens.css for them.
const SMALL_TEXT_OK = 'features/dev-docs/'

function smallText(css: string, defs: Map<string, string> = TOKEN_DEFS): string[] {
  return [...css.matchAll(FONT_DECL)].flatMap((d) => [...d[1].matchAll(/var\((--sai-fs-[\w-]+)\)/g)].flatMap((m) => {
    const px = fsPx(m[1], defs)
    return px === null ? [`${m[1]} is not a px step in tokens.css`] : px < MIN_TEXT_PX ? [`${m[1]} = ${px}px`] : []
  }))
}

// A size relative to its parent (0.82em inside 14px prose is 11.48px) must keep the meta step as its floor.
// These checks catch the common ways to write small text; the type-scale journey, which measures the screens, is the proof.
const FLOORED = /^max\(\s*var\(--sai-fs-meta\)\s*,/
const PX_PER: Record<string, number> = { px: 1, pt: 4 / 3, pc: 16, mm: 96 / 25.4, cm: 96 / 2.54, in: 96, q: 96 / 101.6 }

function shrinks(value: string): boolean {
  const v = value.trim()
  if (FLOORED.test(v)) return false
  const sized = [...v.matchAll(/(?<![\w.-])(\d*\.?\d+)(em|rem|%|px|pt|pc|mm|cm|in|q)(?![\w-])/gi)].some((m) => {
    const n = parseFloat(m[1]), unit = m[2].toLowerCase()
    return unit in PX_PER ? n * PX_PER[unit] < MIN_TEXT_PX : n < (unit === '%' ? 100 : 1)
  })
  const scaled = [...v.matchAll(/calc\(((?:[^()]|\([^()]*\))*)\)/gi)].some((c) =>
    /\s-\s/.test(c[1])
    || [...c[1].matchAll(/\*\s*(\d*\.?\d+)(?![\w.%])|(?<![\w.-])(\d*\.?\d+)\s*\*/g)].some((m) => parseFloat(m[1] ?? m[2]) < 1)
    || [...c[1].matchAll(/\/\s*(\d*\.?\d+)(?![\w.%])/g)].some((m) => parseFloat(m[1]) > 1))
  return sized || scaled || /(?<![\w-])(?:smaller|xx-small|x-small|small)(?![\w-])/i.test(v)
}

const fontValues = (css: string) => [...css.matchAll(FONT_DECL)].map((d) => d[1].trim())
// Custom properties a font declaration reads, so --cite:.8em with font-size:var(--cite) is checked like .8em.
const fontVars = (css: string) => new Set(fontValues(css).flatMap((v) => [...v.matchAll(/var\((--[\w-]+)/g)].map((m) => m[1])).filter((n) => !n.startsWith('--sai-fs-')))

function shrinkingFonts(css: string, used: Set<string> = fontVars(css)): string[] {
  const props = [...css.matchAll(/(?<![\w-])(--[\w-]+)\s*:\s*([^;{}]+)/g)].filter((m) => used.has(m[1]) && shrinks(m[2])).map((m) => `${m[1]}:${m[2].trim()}`)
  return [...fontValues(css).filter(shrinks), ...props]
}

// Font sizes written in scripts: TSX inline styles, recharts ticks, SVG attributes, setProperty and HTML strings.
const SCRIPT_FONT = [
  /fontSize\s*[:=]\s*\{?\s*(\d+(?:\.\d+)?)(?![\w.%])/g,
  /fontSize\s*[:=][^;\n,{}'"`]*?(['"`])([^'"`]*)\1/g,
  /(?<![\w-])font-size\s*[:=]\s*['"]?([^;'"`<>{}]+)/gi,
  /(?<![\w-])font\s*:\s*([^;'"`<>{}]+)/gi,
  /setProperty\(\s*['"]font-size['"]\s*,\s*(['"`])([^'"`]*)\1/g,
]

function smallInline(src: string): string[] {
  return SCRIPT_FONT.flatMap((re) => [...src.matchAll(re)].filter((m) => {
    const v = (m.slice(1).filter((x) => x !== undefined && !/^['"`]$/.test(x))[0] ?? '').trim()
    return /^\d*\.?\d+$/.test(v) && !/^font\s*:/i.test(m[0]) ? parseFloat(v) < MIN_TEXT_PX : shrinks(v)
  }).map((m) => m[0]))
}

const HEADING_ROLES = ['page-title', 'panel-title', 'section', 'subsection', 'reading-title', 'reading-section']
// The classes an h1-h6 carries in TSX and in the HTML strings of the star-map page script.
const HEADING_CLASSES = new Set(all.filter((rel) => rel.endsWith('.tsx') || rel === 'features/v84/replica/engine.js')
  .flatMap((rel) => [...readFileSync(join(SRC, rel), 'utf8').matchAll(/<h[1-6]\s[^>]*?class(?:Name)?=["']([^"']+)["']/g)].flatMap((m) => m[1].split(/\s+/)))
  .filter((c) => /^[\w-]+$/.test(c)))
const HEADING_SUBJECT = new RegExp(String.raw`(?:^|[\s>+~])(?:h[1-6]|\.(?:${[...HEADING_CLASSES].join('|')}))(?![\w-])[^\s>+~]*$`)
const META_GRAY = /color\s*:\s*var\(--(?:t3|t4|v-t3|v-t4|sai-text-3|sai-muted)\)/

function headingFonts(css: string): string[] {
  return [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)]
    .filter((r) => r[1].split(',').some((s) => HEADING_SUBJECT.test(s.trim())))
    .flatMap((r) => {
      const sel = r[1].trim()
      const off = [...r[2].matchAll(FONT_DECL)].filter((d) => {
        const roles = [...d[1].matchAll(/var\(--sai-fs-([\w-]+)\)/g)].map((m) => m[1])
        return !roles.length || roles.some((x) => !HEADING_ROLES.includes(x))
      }).map((d) => `${sel}: font${d[0].includes('size') ? '-size' : ''}:${d[1].trim()}`)
      return META_GRAY.test(r[2]) ? [...off, `${sel}: a heading in the meta gray`] : off
    })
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

  it('keeps the new interface free of colour literals', () => {
    const own = files.filter((f) => NEW_UI.some((p) => f.rel.startsWith(p)))
    expect(own.length).toBeGreaterThan(10)
    const bad = own.filter((f) => colorLiterals(f.text) > 0 || f.rel in LEFT).map((f) => `${f.rel}: ${colorLiterals(f.text)}`)
    expect(bad, 'the new interface takes colours from design/tokens.css only').toEqual([])
  })

  it('writes every font size through a --sai-fs-* step', () => {
    const raw = files.flatMap((f) => pxFontSizes(f.text).map((d) => `${f.rel}: ${d}`))
    expect(raw, 'use var(--sai-fs-N) from design/tokens.css').toEqual([])
  })

  it('finds text under 12px and headings off the type scale', () => {
    const defs = new Map([['--sai-fs-11', '11px'], ['--sai-fs-meta', 'var(--sai-fs-11)'], ['--sai-fs-12', '12px']])
    expect(smallText('a{font: 500 var(--sai-fs-meta) var(--sai-mono)} b{font-size: var(--sai-fs-12)} c{font-size: var(--sai-fs-9)}', defs))
      .toEqual(['--sai-fs-meta = 11px', '--sai-fs-9 is not a px step in tokens.css'])
    expect(headingFonts('.x h3{font-size:var(--sai-fs-13);color:var(--t3)} .x h2.t{font-size:1.2em} .v84r .sh{font-size:var(--sai-fs-12)}')).toHaveLength(4)
    expect(headingFonts('.x h3{font-size:var(--sai-fs-section);color:var(--t3)}')).toEqual(['.x h3: a heading in the meta gray'])
    expect(headingFonts('.x h4{font-size:var(--sai-fs-label);color:var(--t3)}')).toEqual(['.x h4: font-size:var(--sai-fs-label)', '.x h4: a heading in the meta gray'])
    expect(headingFonts('.x h4{font-size:var(--sai-fs-subsection);color:var(--sai-text-3)}')).toEqual(['.x h4: a heading in the meta gray'])
    expect(headingFonts('.x h4{font-size:inherit;color:var(--t3)}')).toEqual(['.x h4: font-size:inherit', '.x h4: a heading in the meta gray'])
    expect(headingFonts('.x h4{font-size:var(--sai-fs-subsection)} .x h4{color:var(--t3)}')).toEqual(['.x h4: a heading in the meta gray'])
    expect(HEADING_CLASSES).toContain('sn-chat-group-label')
    expect([...HEADING_CLASSES]).toEqual(expect.arrayContaining(['sh', 'greet', 'ttl']))
    expect(headingFonts('.v84r .sn-chat-group-label{font:500 var(--sai-fs-12) var(--font);color:var(--t3)}')).toHaveLength(2)
    expect(headingFonts('.x h4{font-size:var(--sai-fs-subsection)} .x h3 b{font-size:var(--sai-fs-13)} .x h1{font:var(--sai-fs-page-title) var(--font)}')).toEqual([])
  })

  it('finds relative font sizes that shrink text without the meta floor', () => {
    expect(shrinkingFonts('a{font-size:0.82em} b{font-size:90%} c{font:500 .9rem var(--mono)} d{font-size:calc(var(--sai-fs-body) * 0.92)} e{font-size:calc(var(--sai-fs-body) / 2)} f{font-size:smaller}'))
      .toEqual(['0.82em', '90%', '500 .9rem var(--mono)', 'calc(var(--sai-fs-body) * 0.92)', 'calc(var(--sai-fs-body) / 2)', 'smaller'])
    expect(shrinkingFonts('a{font-size:.8EM} b{font-size:SMALLER} c{font-size:x-small} d{font-size:Small} e{font-size:10PX} f{font-size:8pt} g{font-size:.5pc} h{font-size:3mm} i{font-size:.3cm} j{font-size:.1in} k{font-size:12q}'))
      .toEqual(['.8EM', 'SMALLER', 'x-small', 'Small', '10PX', '8pt', '.5pc', '3mm', '.3cm', '.1in', '12q'])
    expect(shrinkingFonts('a{font-size:calc(1em - var(--sai-space-4))} b{font-size:calc(var(--sai-fs-body) - var(--sai-fs-meta))} c{--cite:.8em} c{font-size:var(--cite)}'))
      .toEqual(['calc(1em - var(--sai-space-4))', 'calc(var(--sai-fs-body) - var(--sai-fs-meta))', '--cite:.8em'])
    expect(shrinkingFonts('a{font-size:max(var(--sai-fs-meta), 0.82em)} b{font-size:1.2em} c{font-size:calc(var(--sai-fs-meta)*var(--ik))} d{font:500 var(--sai-fs-body)/1.5 var(--font)} e{font-size:10pt} f{font-variant:small-caps} g{--gap:.5em;font-size:var(--x)} h{--x:max(var(--sai-fs-meta), .8em)}')).toEqual([])
  })

  it('finds font sizes under 12px written in scripts', () => {
    expect(smallInline(`<div style={{ fontSize: 10 }} /> <XAxis tick={{ fill: x, fontSize: 11 }} /> <text fontSize={9.5} /> s.style.fontSize = '11px'; html += '<b style="font-size:10px">'`))
      .toEqual(['fontSize: 10', 'fontSize: 11', 'fontSize={9.5', "fontSize = '11px'", 'font-size:10px'])
    expect(smallInline(`<i style={{ fontSize: '0.8em' }} /> <i style={{ fontSize: "smaller" }} /> y.style.fontSize=y.textContent.length>1?'calc(var(--sai-fs-13)*var(--ik)*.62)':''`))
      .toEqual(["fontSize: '0.8em'", 'fontSize: "smaller"', "fontSize=y.textContent.length>1?'calc(var(--sai-fs-13)*var(--ik)*.62)'"])
    expect(smallInline(`html += '<b style="font:600 10px x">'; el.style.setProperty('font-size', '0.7em'); el.style.setProperty("font-size", "10px")`))
      .toEqual(['font:600 10px x', "setProperty('font-size', '0.7em'", 'setProperty("font-size", "10px"'])
    expect(smallInline(`{ fontSize: 12 } '<i style="font-size:12px">' fontSize: 'var(--sai-fs-meta)' fontSize: 'max(var(--sai-fs-meta), 0.8em)' '<b style="font:600 var(--sai-fs-meta)/1.4 x">' setProperty('font-size', '14px')`)).toEqual([])
  })

  it('shows no text under 12px', () => {
    const shown = files.filter((f) => !f.rel.startsWith(SMALL_TEXT_OK))
    const used = new Set(shown.flatMap((f) => [...fontVars(f.text)]))
    const bad = shown.flatMap((f) => [...smallText(f.text), ...shrinkingFonts(f.text, used).map((v) => `font-size:${v} needs max(var(--sai-fs-meta), …)`)].map((d) => `${f.rel}: ${d}`))
    expect(bad, 'use var(--sai-fs-meta) (12px) or larger').toEqual([])
  })

  it('writes no font size under 12px in scripts', () => {
    const scripts = all.filter((rel) => /\.(tsx?|jsx?)$/.test(rel) && !rel.startsWith(SMALL_TEXT_OK) && !/\.test\.tsx?$/.test(rel))
    expect(scripts).toContain('features/v84/replica/engine.js')
    const bad = scripts.flatMap((rel) => smallInline(readFileSync(join(SRC, rel), 'utf8')).map((d) => `${rel}: ${d}`))
    expect(bad, 'use 12 or larger, or var(--sai-fs-meta)').toEqual([])
  })

  it('sizes every heading of the new interface from a heading role of the type scale', () => {
    const bad = files.filter((f) => NEW_UI.some((p) => f.rel.startsWith(p))).flatMap((f) => headingFonts(f.text).map((d) => `${f.rel}: ${d}`))
    expect(bad, `use var(--sai-fs-<${HEADING_ROLES.join('|')}>) and a color other than the meta gray`).toEqual([])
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

  it('negates a token with calc, since -var(...) drops the whole declaration', () => {
    const bad = files.flatMap((f) => [...f.text.matchAll(/[^;{}]*(?<![\w-])-var\(/g)].map((m) => `${f.rel}: ${m[0].trim()}`))
    expect(bad, 'write calc(-1 * var(--sai-space-N))').toEqual([])
  })
})
