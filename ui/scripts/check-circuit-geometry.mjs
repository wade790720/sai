// Checks for the render-only circuit geometry (WORLD-UI-001).
//
// circuitGeometry.ts is plain TypeScript over plain numbers, so — same
// approach as check-knowledge-merge.mjs — it is transpiled in memory.
//
//   npm run check:circuit-geometry
import assert from 'node:assert'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { createRequire } from 'node:module'
import ts from 'typescript'

const file = path.resolve(import.meta.dirname, '../src/features/knowledge-universe/scene/circuitGeometry.ts')
const out = fs.mkdtempSync(path.join(os.tmpdir(), 'sai-circuit-geometry-'))
const js = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText
fs.writeFileSync(path.join(out, 'circuitGeometry.js'), js)
const g = createRequire(import.meta.url)(path.join(out, 'circuitGeometry.js'))

const near = (a, b, eps = 1e-9) => Math.abs(a - b) < eps

// 1. octilinear routes: endpoint-exact, every segment 0/45/90 degrees
const cases = [
  [[0, 0], [10, 3]],
  [[0, 0], [-2, 9]],
  [[5, -5], [-7, -1]],
  [[0, 0], [4, 4]],
  [[0, 0], [0, 6]],
  [[1, 1], [1, 1]],
]
for (const [a, b] of cases) {
  const r = g.routeOctilinear(a, b, -3)
  assert.deepStrictEqual([r[0][0], r[0][2]], a, 'route starts at a')
  assert.ok(near(r.at(-1)[0], b[0]) && near(r.at(-1)[2], b[1]), 'route ends exactly at b')
  assert.ok(r.length === 2 || r.length === 4, 'straight, or one 45° jog')
  for (let i = 1; i < r.length; i++) {
    assert.strictEqual(r[i][1], -3, 'route stays on the board plane')
    const dx = Math.abs(r[i][0] - r[i - 1][0])
    const dz = Math.abs(r[i][2] - r[i - 1][2])
    if (r.length === 4) assert.ok(near(dx, 0, 1e-9) || near(dz, 0, 1e-9) || near(dx, dz, 1e-9), `segment ${i} is 0/45/90°`)
  }
}

// 2. deterministic: same input -> identical route, identical ambient layer
const floor = { y: -2, center: [0, 0], radius: 20 }
assert.deepStrictEqual(g.routeOctilinear([0, 0], [7, 2], 0), g.routeOctilinear([0, 0], [7, 2], 0))
const a1 = g.ambientCircuit('sai.world', floor, 1)
const a2 = g.ambientCircuit('sai.world', floor, 1)
assert.deepStrictEqual(a1, a2, 'ambient layer is deterministic')
assert.ok(a1.segments.length > 0 && a1.dots.length > 0, 'ambient layer is non-empty')
assert.notDeepStrictEqual(g.ambientCircuit('other-seed', floor, 1).segments, a1.segments, 'seed changes the pattern')

// 3. ambient stays on the board, inside the disc, and fade is 0..1
assert.strictEqual(a1.segments.length % 6, 0)
assert.strictEqual(a1.segmentFade.length * 3, a1.segments.length)
for (let i = 0; i < a1.segments.length; i += 3) {
  assert.ok(near(a1.segments[i + 1], floor.y + 0.002), 'ambient on the board plane')
  assert.ok(Math.hypot(a1.segments[i], a1.segments[i + 2]) <= floor.radius * 0.96 + 1e-9, 'ambient inside the disc')
}
for (const f of [...a1.segmentFade, ...a1.dotFade]) assert.ok(f >= 0 && f <= 1)

// 4. keep-out only removes pieces: nothing lands inside a module's socket,
//    and nothing new appears that was not in the unblocked layer
const keep = [{ x: 3, z: -2, r: 5 }]
const k = g.ambientCircuit('sai.world', floor, 1, keep)
for (let i = 0; i < k.dots.length; i += 3) {
  assert.ok(Math.hypot(k.dots[i] - 3, k.dots[i + 2] + 2) >= 5 * 1.08 - 1e-9, 'no via inside keep-out')
}
const key = (arr, i) => `${arr[i].toFixed(6)},${arr[i + 2].toFixed(6)}`
const freeDots = new Set()
for (let i = 0; i < a1.dots.length; i += 3) freeDots.add(key(a1.dots, i))
for (let i = 0; i < k.dots.length; i += 3) assert.ok(freeDots.has(key(k.dots, i)), 'keep-out never invents geometry')
assert.ok(k.dots.length < a1.dots.length, 'keep-out removed something')

// 5. density scales the layer (mobile / compact budget)
const sparse = g.ambientCircuit('sai.world', floor, 0.4)
assert.ok(sparse.segments.length < a1.segments.length, 'lower density -> fewer traces')

// 6. ports sit on the footprint ring, on the dominant axis toward the target
assert.deepStrictEqual(g.footprintPort([0, 0], 3, [10, 2]), [3, 0])
assert.deepStrictEqual(g.footprintPort([0, 0], 3, [-1, -8]), [0, -3])
assert.deepStrictEqual(g.footprintPort([4, 4], 0, [10, 2]), [4, 4], 'pad is its own port')

// 7. floor sits below every body; size law matches ConceptMesh
const nodes = [
  { kind: 'domain', importance: 1, radius: 4, position: [0, 1, 0] },
  { kind: 'concept', importance: 0.5, position: [2, -1, 0] },
]
const f = g.floorFor(nodes, [0, 0, 0], 24)
assert.ok(f.y < 1 - 4 && f.y < -1 - g.conceptBodyRadius(0.5), 'floor below every body')
assert.ok(near(g.conceptBodyRadius(0.5), 0.26 + 0.5 * 0.42))
assert.ok(g.footprintRadius({ kind: 'concept', importance: 1 }) === 0, 'Knowledge has no footprint ring')

// 8. midpoint lies on the polyline
const m = g.polylineMidpoint(g.routeOctilinear([0, 0], [10, 0], 0))
assert.ok(near(m[0], 5) && near(m[2], 0))

console.log('circuit-geometry checks passed')
