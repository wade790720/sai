// Citation marker text prep (RUNTIME-CHAT-001 / 001.1 / 001.2).
//   npm run check:citations
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { createRequire } from 'node:module'
import ts from 'typescript'

const out = fs.mkdtempSync(path.join(os.tmpdir(), 'sai-citations-'))
const src = path.resolve(import.meta.dirname, '../src/features/home/citationText.ts')
fs.writeFileSync(path.join(out, 'citationText.js'), ts.transpileModule(fs.readFileSync(src, 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText)
const { injectCitationLinks: inject, codeSpans } = createRequire(import.meta.url)(path.join(out, 'citationText.js'))

// PR #5: count column-scanned characters, independent of machine timing.
// The original prefix rescanned from qstart for every marker (quadratic).
const instrumented = fs.readFileSync(src, 'utf8').replace(
  'for (const ch of s)', 'globalThis.__columnWork += s.length; for (const ch of s)',
)
assert.notEqual(instrumented, fs.readFileSync(src, 'utf8'))
fs.writeFileSync(path.join(out, 'measured.js'), ts.transpileModule(instrumented, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText)
const measured = createRequire(import.meta.url)(path.join(out, 'measured.js'))
const columnWork = []
for (const n of [500, 1000, 2000]) {
  globalThis.__columnWork = 0
  const text = '1. '.repeat(n) + '`x[1]`'
  assert.deepEqual(measured.codeSpans(text).map(([s, e]) => text.slice(s, e)), ['`x[1]`'])
  columnWork.push(globalThis.__columnWork)
}
assert.ok(columnWork.every((count) => count > 0), `missing prefix instrumentation: ${columnWork}`)
assert.ok(columnWork[2] <= 5 * columnWork[0], `prefix work: ${columnWork}`)
delete globalThis.__columnWork

// Shared with the runtime (tests/test_runtime_chat_001_2.py): the same code regions.
const fixture = JSON.parse(fs.readFileSync(path.resolve(import.meta.dirname, '../../tests/fixtures/code_spans.json'), 'utf8'))
for (const c of fixture.cases) {
  assert.deepEqual(codeSpans(c.text).map(([s, e]) => c.text.slice(s, e)), c.code, c.name)
  // every code region reaches the renderer byte for byte
  const done = inject(c.text)
  let at = 0
  for (const code of c.code) {
    const i = done.indexOf(code, at)
    assert.ok(i >= 0, `${c.name}: code changed`)
    at = i + code.length
  }
}

// Removing a leak never creates code (shared with the runtime's finalize_citations).
for (const c of fixture.after_cleanup) {
  const shown = inject(c.text)
  assert.deepEqual(codeSpans(shown).map(([s, e]) => shown.slice(s, e)), c.code, c.name)
  for (const leak of c.absent ?? []) assert.ok(!shown.includes(leak), `${c.name}: ${leak}`)
}

// RC2 D1: list + quote + indent once looped forever on these (both layers).
for (const text of ['- >     code', '- >	x', '1. >	quote', '* >	- a', '- >		deep']) {
  codeSpans(text)
  inject(text)
}

// Linear time, judged by growth (tests/timing.py on the runtime side): 8x the input must cost far under the
// ~64x a quadratic scan costs. Wall clock (performance.now): process.cpuUsage moves in ~16 ms steps on Windows and
// read 0 for short batches. Each batch runs at least ~100 ms (the large input 1/8 as many calls); small and large
// batches interleave, so a load spike hits both, and the best batch of each counts. At least 3 rounds; up to 7
// while the ratio is still over the limit. Counting work instead does not fit: most of it is inside regex matchAll.
const LINEAR_8X = 24
function growth(fn, small, large) {
  let calls = 1
  let ms = 0
  for (;;) {
    const t0 = performance.now()
    for (let c = 0; c < calls; c++) fn(small)
    ms = performance.now() - t0
    if (ms >= 25) break
    calls *= 2
  }
  calls = Math.ceil((calls * 100) / ms)
  const runs = [[small, calls], [large, Math.ceil(calls / 8)]]
  const best = [Infinity, Infinity]
  for (let r = 0; r < 7 && (r < 3 || best[1] / best[0] >= LINEAR_8X); r++) {
    for (const [k, [arg, n]] of runs.entries()) {
      const t0 = performance.now()
      for (let c = 0; c < n; c++) fn(arg)
      best[k] = Math.min(best[k], (performance.now() - t0) / n)
    }
  }
  return { ratio: best[1] / best[0], small: best[0], large: best[1] }
}
const pathological = (N) => ({
  'distinct unmatched tick runs': Array.from({ length: Math.floor(Math.sqrt(2 * N)) + 1 }, (_, k) => '`'.repeat(k + 1) + 'a').join(''),
  'marks on one line': '[1]'.repeat(Math.floor(N / 3)),
  'repeated list markers': '1. '.repeat(Math.floor(N / 3)) + '`x[1]`',
  'repeated bullet markers': '- '.repeat(N / 2) + '`x[1]`', // PR #5 review: per-marker thematic-break scan
  'mixed bullet markers': '- * '.repeat(N / 4) + '`x[1]`',
  'space run': ' '.repeat(N) + 'x',
  'unclosed tick per line': '`a\n'.repeat(Math.floor(N / 3)),
  fences: '```\n'.repeat(N / 4),
  'quoted lines': '> a [1]\n'.repeat(N / 8),
  'line-start leaks': '[SOURCE | x]    y\n'.repeat(Math.floor(N / 18)),
  'unclosed leaks': '[SOURCE | x '.repeat(Math.floor(N / 12)),
  'unclosed leaks holding [1]': '[SOURCE | a [1] '.repeat(N / 16),
  'one closer after many openers': '[SOURCE | a '.repeat(Math.floor(N / 12)) + ']',
  'unclosed leaks with inner opens, one closer': '[SOURCE | a [x '.repeat(Math.floor(N / 15)) + ']',
})
const smallSet = pathological(25_000)
for (const [name, text] of Object.entries(pathological(200_000))) {
  assert.ok(text.length >= 190_000 && text.length >= 7 * smallSet[name].length, name)
  const g = growth(inject, smallSet[name], text)
  assert.ok(g.ratio < LINEAR_8X, `${name}: ${g.small.toFixed(1)} -> ${g.large.toFixed(1)} ms (x${g.ratio.toFixed(1)})`)
}

// RC1: push(...x) threw RangeError at ~125k inline spans. 1 MB, 250k spans: no throw, linear.
{
  const big = '`a` '.repeat(250_000)
  assert.equal(codeSpans(big).length, 250_000)
  assert.equal(inject(big), big)
  const g = growth(inject, '`a` '.repeat(31_250), big)
  assert.ok(g.ratio < LINEAR_8X, `1 MB inline spans: ${g.small.toFixed(1)} -> ${g.large.toFixed(1)} ms (x${g.ratio.toFixed(1)})`)
}

const J = '\u2060'
const NB = '\u00a0'
// a mark after a space is glued by a no-break space + word joiner; [1][3] stay together
assert.equal(inject('事實 [1]。'), `事實${NB}${J}[1](#sai-cite-1)。`)
assert.equal(inject('事實[1][3]'), `事實${J}[1](#sai-cite-1)${J}[3](#sai-cite-3)`)
// an existing markdown link is not a marker
assert.equal(inject('見 [1](https://a.example)'), '見 [1](https://a.example)')
// leaked internal syntax is stripped
assert.equal(inject('答案 [SOURCE | 標題] 結束'), '答案 結束')
// 001.2: code keeps its brackets (the runtime leaves them; the UI must not turn them into links)
const fence = '```python\narr[1] = x[2]\n```'
assert.equal(inject(`前 [1]\n${fence}\n後`), `前${NB}${J}[1](#sai-cite-1)\n${fence}\n後`)
assert.equal(inject('用 `a[1]` 取值 [2]'), `用 \`a[1]\` 取值${NB}${J}[2](#sai-cite-2)`)
assert.equal(inject('`[SOURCE | x]`'), '`[SOURCE | x]`')
// D3: a reference definition stays as written; a mark followed by ':' mid-line is still a mark
assert.equal(inject('見 [文][1]\n\n[1]: https://a.example'), '見 [文][1]\n\n[1]: https://a.example')
assert.equal(inject('   [1]: https://a.example'), '   [1]: https://a.example')
assert.equal(inject('事實[1][3]\n\n[1]: https://a.example'), `事實${J}[1](#sai-cite-1)${J}[3](#sai-cite-3)\n\n[1]: https://a.example`)
assert.equal(inject('如下 [1]: 說明'), `如下${NB}${J}[1](#sai-cite-1): 說明`)
// D4: whitespace runs are kept (nested lists, indented code); only a leak's own spaces go
assert.equal(inject('- a [1]\n    - b'), `- a${NB}${J}[1](#sai-cite-1)\n    - b`)
assert.equal(inject('- a\n    - b [SOURCE | t]  c'), '- a\n    - b  c')
assert.equal(inject('前\n\n    arr[1]  =  2\n'), '前\n\n    arr[1]  =  2\n')

console.log('citation text checks passed')
