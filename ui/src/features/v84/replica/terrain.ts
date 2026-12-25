/** The terrain view's drawing that reads no map state: the height field over the peaks, its colour image, its contour lines, and where its labels may show. */

export type TerrainPeak = { x: number; y: number; A: number; sig: number }
export type TerrainField = { F: Float32Array; nx: number; ny: number }
type Box = [number, number, number, number]

const CELL = 5
export const CONTOUR_LEVELS = [.06, .14, .24, .36, .5, .66, .82]
const PALETTE = {
  light: [[248, 247, 252], [237, 234, 252], [222, 216, 251], [200, 191, 247], [172, 160, 241], [142, 127, 232], [113, 97, 221], [88, 71, 201]],
  dark: [[10, 10, 19], [22, 19, 48], [36, 30, 86], [55, 45, 130], [82, 69, 178], [118, 104, 224], [160, 148, 250], [210, 203, 255]],
}
const STOPS = [0, .07, .16, .28, .42, .58, .76, .95]

export function terrainField(peaks: TerrainPeak[], W: number, H: number): TerrainField {
  const nx = Math.ceil(W / CELL) + 1, ny = Math.ceil(H / CELL) + 1, F = new Float32Array(nx * ny)
  for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
    const x = i * CELL, y = j * CELL
    let v = 0
    for (const p of peaks) {
      const dx = x - p.x, dy = y - p.y, s2 = 2 * p.sig * p.sig
      if (dx * dx + dy * dy < s2 * 9) v += p.A * Math.exp(-(dx * dx + dy * dy) / s2)
    }
    F[j * nx + i] = Math.min(1, v)
  }
  return { F, nx, ny }
}

function colour(pal: number[][], v: number): number[] {
  let b = 0
  while (b < STOPS.length - 2 && v > STOPS[b + 1]) b++
  const f = Math.min(1, Math.max(0, (v - STOPS[b]) / (STOPS[b + 1] - STOPS[b]))), A = pal[b], B = pal[b + 1]
  return [A[0] + (B[0] - A[0]) * f, A[1] + (B[1] - A[1]) * f, A[2] + (B[2] - A[2]) * f]
}

/** One pixel per field cell, scaled up to the W x H view. The dark theme shades each slope by its gradient. */
export function terrainCanvas({ F, nx, ny }: TerrainField, W: number, H: number, light: boolean): HTMLCanvasElement {
  const pal = light ? PALETTE.light : PALETTE.dark
  const sm = document.createElement('canvas')
  sm.width = nx
  sm.height = ny
  const sx = sm.getContext('2d')!, im = sx.createImageData(nx, ny)
  for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
    const v = F[j * nx + i], cc = colour(pal, v),
      sl = (F[j * nx + Math.min(nx - 1, i + 1)] - F[j * nx + Math.max(0, i - 1)]) - (F[Math.min(ny - 1, j + 1) * nx + i] - F[Math.max(0, j - 1) * nx + i]),
      sh = light ? 1 : 1 + Math.max(-.3, Math.min(.3, sl * 9)), o = (j * nx + i) * 4
    im.data[o] = cc[0] * sh
    im.data[o + 1] = cc[1] * sh
    im.data[o + 2] = cc[2] * sh
    im.data[o + 3] = light ? Math.min(255, v * 2200) : (v < .02 ? 0 : Math.min(255, v * 5000))
  }
  sx.putImageData(im, 0, 0)
  const cv = document.createElement('canvas'), dpr = devicePixelRatio || 1
  cv.width = W * dpr
  cv.height = H * dpr
  const cx = cv.getContext('2d')!
  cx.imageSmoothingEnabled = true
  cx.drawImage(sm, 0, 0, nx * CELL * dpr, ny * CELL * dpr)
  return cv
}

/** SVG path data for the field's contour at level L (marching squares). */
export function contourPath({ F, nx, ny }: TerrainField, L: number): string {
  const g = CELL
  let d = ''
  const sg = (p: number[], q: number[]) => { d += `M${p[0].toFixed(1)} ${p[1].toFixed(1)}L${q[0].toFixed(1)} ${q[1].toFixed(1)}` }
  for (let j = 0; j < ny - 1; j++) for (let i = 0; i < nx - 1; i++) {
    const a = F[j * nx + i], b = F[j * nx + i + 1], e2 = F[(j + 1) * nx + i + 1], e = F[(j + 1) * nx + i]
    const k = (a > L ? 8 : 0) | (b > L ? 4 : 0) | (e2 > L ? 2 : 0) | (e > L ? 1 : 0)
    if (k === 0 || k === 15) continue
    const x = i * g, y = j * g, t = (p: number, q: number) => (L - p) / (q - p),
      Tp = [x + g * t(a, b), y], Rp = [x + g, y + g * t(b, e2)], Bp = [x + g * t(e, e2), y + g], Lp = [x, y + g * t(a, e)]
    switch (k) {
      case 1: case 14: sg(Lp, Bp); break
      case 2: case 13: sg(Bp, Rp); break
      case 3: case 12: sg(Lp, Rp); break
      case 4: case 11: sg(Tp, Rp); break
      case 5: sg(Lp, Tp); sg(Bp, Rp); break
      case 6: case 9: sg(Tp, Bp); break
      case 7: case 8: sg(Lp, Tp); break
      case 10: sg(Tp, Rp); sg(Lp, Bp); break
    }
  }
  return d
}

/** Where a region name may stand, as an offset from its place above the peak, from near to far. */
const NAME_PLACES = [[0, 0]]
for (let far = 6; far <= 36; far += 6) for (const [x, y] of [[0, -1], [1, 0], [-1, 0], [0, 1], [1, -1], [-1, -1], [1, 1], [-1, 1]]) NAME_PLACES.push([x * far, y * far])

/* A region name takes the nearest clear place around its own: opening a region brings its peak nearer to Sai, so any two peaks can come close. Region names first, then Sai, then the fog of unknowns, then the stock lines. A fog moves away from Sai until its circle clears every peak's text or would leave the drawing; its glow and label go while the glow reaches one. */
export function declutterTerrain(svg: SVGSVGElement): void {
  const W = Number(svg.getAttribute('width')), H = Number(svg.getAttribute('height')), shown: Box[] = [], names: Box[] = []
  const box = (t: SVGGraphicsElement): Box | null => {
    try { const b = t.getBBox(); return b.width ? [b.x, b.y, b.x + b.width, b.y + b.height] : null } catch { return null }
  }
  const hit = (b: Box, s: Box) => b[0] < s[2] && s[0] < b[2] && b[1] < s[3] && s[1] < b[3]
  const keep = (t: Element, b: Box | null, ok: boolean) => {
    const on = ok && !(b && shown.some((s) => hit(b, s)))
    t.classList.toggle('lhide', !on)
    if (on && b) shown.push(b)
    return on
  }
  for (const t of svg.querySelectorAll<SVGGraphicsElement>('.tpk')) {
    const peak = t.parentElement!.querySelector('circle')!, stand = ([dx, dy]: number[]) => { t.setAttribute('x', String(Number(peak.getAttribute('cx')) + dx)); t.setAttribute('y', String(Number(peak.getAttribute('cy')) - 7 + dy)) }
    stand([0, 0])
    let b = box(t)
    if (b) {
      const [l, u, r, d] = b, moved = ([dx, dy]: number[]): Box => [l + dx, u + dy, r + dx, d + dy]
      const place = NAME_PLACES.find((p) => { const m = moved(p); return !shown.some((s) => hit(m, s)) && (!p[0] && !p[1] || m[0] >= 0 && m[1] >= 0 && m[2] <= W && m[3] <= H) })
      if (place) { stand(place); b = moved(place) }
    }
    if (keep(t, b, true) && b) names.push(b)
  }
  for (const t of svg.querySelectorAll<SVGGraphicsElement>(':scope>.tps')) keep(t, box(t), true)
  const sai = svg.querySelector('.tsai')!, sx = Number(sai.getAttribute('cx')), sy = Number(sai.getAttribute('cy')),
    peaks = names.concat([...svg.querySelectorAll<SVGGraphicsElement>('.tpeak .tps')].map(box).filter((b): b is Box => b !== null))
  for (const g of svg.querySelectorAll('.tfogg')) {
    const [c, ring] = g.querySelectorAll('circle'), r = Number(c.getAttribute('r')), rr = Number(ring.getAttribute('r')), l = g.querySelector<SVGGraphicsElement>('.tfl')!
    let x = Number(c.getAttribute('cx')), y = Number(c.getAttribute('cy'))
    const n = Math.hypot(x - sx, y - sy) || 1, ux = (x - sx) / n, uy = (y - sy) / n,
      reach = (f: number, of = names) => of.some((b) => Math.hypot(x - Math.max(b[0], Math.min(x, b[2])), y - Math.max(b[1], Math.min(y, b[3]))) < f)
    for (let i = 0; i < 60 && reach(rr, peaks) && x + ux * 6 >= rr && x + ux * 6 <= W - rr && y + uy * 6 >= rr && y + uy * 6 <= H - rr; i++) { x += ux * 6; y += uy * 6 }
    for (const e of [c, ring]) { e.setAttribute('cx', x.toFixed(1)); e.setAttribute('cy', y.toFixed(1)) }
    l.setAttribute('x', x.toFixed(1))
    l.setAttribute('y', (y + 4).toFixed(1))
    g.classList.toggle('quiet', reach(r))
    keep(l, box(l), !reach(r))
  }
  if (!svg.classList.contains('dense')) for (const t of svg.querySelectorAll<SVGGraphicsElement>('.tpeak .tps')) keep(t, box(t), true)
}
