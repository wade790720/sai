/**
 * Scene layouts for the Knowledge zoom levels, ported from the V2 prototype
 * (scenes.ts) without the Frontier ring (plan decision H):
 *   L0 Universe - radial: domains around Sai Core.
 *   L1 Domain   - radial: concepts around the domain, relations between them.
 *   L2 Concept  - evidence chain in columns: Concept -> Claims -> Evidence -> Sources.
 * Every drawn node, edge and count maps to a runtime object. Large lists are
 * capped and the rest is summarised in one "+N" node, so 1,000 objects stay usable.
 */
import { compareLabels } from '../../../i18n/collate'
import type { Excerpt } from '../../../lib/runtimeApi'
import { TYPE_ORDER, type KClaim, type KConcept, type KEvidence, type KnowledgeIndex, type KRelation, type KSource } from './model'

export type NodeKind = 'core' | 'domain' | 'concept' | 'claim' | 'evidence' | 'source' | 'more' | 'tag' | 'excerpt'

export interface GNode {
  id: string
  kind: NodeKind
  x: number
  y: number
  r?: number
  w?: number
  h?: number
  label: string
  lines?: string[]
  sub?: string
  color: string
  /** confirmed | candidate; for an excerpt, its intent. */
  state?: string
  flags?: string[]
  navigable?: boolean
  labelMode: 'radial' | 'below' | 'inside' | 'none'
  angle?: number
  donut?: { color: string; value: number }[]
}

export interface GEdge {
  id: string
  from: string
  to: string
  d: string
  kind: 'spoke' | 'relation' | 'evidence' | 'cites' | 'highlight'
  status?: string
  title?: string
  color?: string
}

export interface Scene {
  nodes: GNode[]
  edges: GEdge[]
  rings: { r: number; label?: string; dashed?: boolean }[]
  bounds: [number, number, number, number]
}

export const COLORS = {
  concept: '#a99bff',
  source: '#7c93ff',
  claim: '#d9dee2',
  evidence: '#6fae8f',
  neutral: '#7f8178',
  relation: '#c3b8ff',
  /** The person's highlights. Nothing else on this map uses it. */
  amber: '#e8c26a',
  stance: { SUPPORTS: '#6fae8f', CHALLENGES: '#cf7f7f', QUALIFIES: '#c9a26a', NEUTRAL: '#7f8178' } as Record<string, string>,
}
export const TYPE_COLOR: Record<(typeof TYPE_ORDER)[number], string> = {
  concepts: COLORS.concept, claims: COLORS.claim, evidence: COLORS.evidence, relations: COLORS.relation,
}

/** Caps per level. Past these the rest is one "+N" node with its list in the inspector. */
export const CAP = { domains: 24, concepts: 48, claims: 12, evidence: 6, sources: 8, excerpts: 6, dots: 6 }
export const MORE_DOMAINS = 'more:domains'
export const moreId = (domId: string) => `more:${domId}`

export const trunc = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + '…' : s)

export function wrap(text: string, max: number, lines = 2): string[] {
  const out: string[] = []
  let cur = ''
  // CJK has no spaces: break long words by length so a label never runs off its node.
  for (const w of text.split(' ').flatMap((x) => (x.length > max ? x.match(new RegExp(`.{1,${max}}`, 'g')) ?? [x] : [x]))) {
    if ((cur + ' ' + w).trim().length > max && cur) { out.push(cur); cur = w } else cur = (cur + ' ' + w).trim()
  }
  if (cur) out.push(cur)
  if (out.length > lines) { out.length = lines; out[lines - 1] = out[lines - 1].replace(/.{0,2}$/, '…') }
  return out
}

/** K-1: the most characters of a label that fit across a circle of radius r (CJK is about 13 units wide at 13px, Latin about 7.5). */
export const fitChars = (label: string, r: number) => Math.max(3, Math.floor((2 * r - 16) / (/[⺀-鿿＀-￯]/.test(label) ? 13 : 7.5)))

/** A domain name in its circle: a long name breaks before its parenthesis, e.g. 寫作 / （示範）. */
const domainLines = (label: string, r: number) => {
  const max = fitChars(label, r)
  return wrap(label.length > max ? label.replace(/\s*([（(])/g, ' $1') : label, max)
}

const polar = (r: number, a: number) => ({ x: r * Math.cos(a), y: r * Math.sin(a) })
const line = (a: { x: number; y: number }, b: { x: number; y: number }) => `M${a.x},${a.y}L${b.x},${b.y}`
const hcurve = (x1: number, y1: number, x2: number, y2: number) => {
  const mx = (x1 + x2) / 2
  return `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`
}
function between(a: GNode, b: GNode, ra = a.r ?? 0, rb = b.r ?? 0) {
  const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1
  return { p: { x: a.x + (dx / len) * ra, y: a.y + (dy / len) * ra }, q: { x: b.x - (dx / len) * rb, y: b.y - (dy / len) * rb } }
}
function boundsOf(nodes: GNode[], pad = 90): [number, number, number, number] {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity
  for (const n of nodes) {
    const extra = n.labelMode === 'radial' ? 140 : 0
    const hw = (n.w ?? (n.r ?? 10) * 2) / 2 + extra
    const hh = (n.h ?? (n.r ?? 10) * 2) / 2 + (n.labelMode === 'below' ? 34 : extra)
    x0 = Math.min(x0, n.x - hw); x1 = Math.max(x1, n.x + hw); y0 = Math.min(y0, n.y - hh); y1 = Math.max(y1, n.y + hh)
  }
  return nodes.length ? [x0 - pad, y0 - pad, x1 + pad, y1 + pad] : [-300, -300, 300, 300]
}

const weight = (ix: KnowledgeIndex, c: KConcept) =>
  (ix.claimsOf.get(c.id)?.length ?? 0) + (ix.evidenceOf.get(c.id)?.length ?? 0) + (ix.relationsOf.get(c.id)?.length ?? 0) + (ix.highlightsOf.get(c.id)?.length ?? 0)

/** The concepts drawn at L1, heaviest first; `rest` goes into the "+N" node. */
/** Each other concept once, however many relations tie them; a self-relation is skipped. */
export function relatedConcepts(ix: KnowledgeIndex, cid: string): { other: string; rel: KRelation }[] {
  const seen = new Map<string, KRelation>()
  for (const r of ix.relationsOf.get(cid) ?? []) {
    const other = r.from === cid ? r.to : r.from
    if (other !== cid && !seen.has(other)) seen.set(other, r)
  }
  return [...seen].map(([other, rel]) => ({ other, rel }))
}

export function conceptsShown(ix: KnowledgeIndex, domId: string): { shown: KConcept[]; rest: KConcept[] } {
  const all = [...(ix.domain.get(domId)?.concepts ?? [])].sort((a, b) => weight(ix, b) - weight(ix, a) || compareLabels(a.label, b.label))
  return all.length <= CAP.concepts ? { shown: all, rest: [] } : { shown: all.slice(0, CAP.concepts - 1), rest: all.slice(CAP.concepts - 1) }
}
export function domainsShown(ix: KnowledgeIndex) {
  const all = ix.domains
  return all.length <= CAP.domains ? { shown: all, rest: [] } : { shown: all.slice(0, CAP.domains - 1), rest: all.slice(CAP.domains - 1) }
}

function conceptNode(ix: KnowledgeIndex, c: KConcept, x: number, y: number, r: number, angle?: number, labelMode: GNode['labelMode'] = 'radial'): GNode {
  const flags: string[] = []
  if (!(ix.claimsOf.get(c.id)?.length) && !(ix.relationsOf.get(c.id)?.length) && !(ix.evidenceOf.get(c.id)?.length)) flags.push('isolated')
  if ((ix.claimsOf.get(c.id) ?? []).some((cl) => !(ix.evidenceOf.get(cl.id)?.length))) flags.push('gaps')
  return { id: c.id, kind: 'concept', x, y, r, label: c.label, color: COLORS.concept, state: c.lifecycle.toLowerCase(), flags, navigable: true, labelMode, angle }
}

const donutOf = (ix: KnowledgeIndex, domId: string) => {
  const c = ix.counts(domId)
  return { total: TYPE_ORDER.reduce((s, k) => s + c[k], 0), donut: TYPE_ORDER.map((k) => ({ color: TYPE_COLOR[k], value: c[k] })) }
}

// ───────────────────────────── L0 Universe ─────────────────────────────

export function sceneUniverse(ix: KnowledgeIndex, moreLabel: (n: number) => string): Scene {
  const { shown, rest } = domainsShown(ix)
  const n = shown.length + (rest.length ? 1 : 0)
  // Many domains: smaller circles on a wider ring, so neighbours never overlap.
  const rMax = n > 12 ? 44 : 72
  const RU = Math.max(210, (n * (2 * rMax + 18)) / (2 * Math.PI))
  const core: GNode = { id: 'core', kind: 'core', x: 0, y: 0, r: 74, label: '', color: COLORS.concept, labelMode: 'none' }
  const nodes: GNode[] = [core]
  const edges: GEdge[] = []
  const place = (i: number) => -Math.PI / 2 + (i * 2 * Math.PI) / Math.max(n, 1)

  shown.forEach((d, i) => {
    const a = place(i)
    const { total, donut } = donutOf(ix, d.id)
    const r = Math.min(rMax, Math.max(40, 30 + 4 * Math.sqrt(total)))
    const p = polar(RU, a)
    const node: GNode = {
      id: d.id, kind: 'domain', x: p.x, y: p.y, r, label: d.label, lines: domainLines(d.label, r), sub: `${total}`,
      color: COLORS.neutral, state: d.unplaced ? 'unplaced' : d.lifecycle.toLowerCase(), navigable: true, labelMode: 'inside', angle: a, donut,
    }
    nodes.push(node)
    const { p: s, q } = between(core, node, 84, r + 9)
    edges.push({ id: `sp:${d.id}`, from: 'core', to: d.id, d: line(s, q), kind: 'spoke' })
  })
  if (rest.length) {
    const a = place(shown.length), p = polar(RU, a)
    nodes.push({ id: MORE_DOMAINS, kind: 'more', x: p.x, y: p.y, r: 36, label: moreLabel(rest.length), color: COLORS.neutral, labelMode: 'inside', angle: a })
  }

  // Relations across domains, one edge per domain pair (its title says how many).
  const drawn = new Set(shown.map((d) => d.id))
  const pairs = new Map<string, number>()
  for (const r of ix.relations) {
    const a = ix.domainOf.get(r.from), b = ix.domainOf.get(r.to)
    if (a && b && a !== b && drawn.has(a) && drawn.has(b)) { const k = [a, b].sort().join('|'); pairs.set(k, (pairs.get(k) ?? 0) + 1) }
  }
  for (const [key, count] of pairs) {
    const [a, b] = key.split('|').map((id) => nodes.find((x) => x.id === id)!)
    const mx = ((a.x + b.x) / 2) * 1.42, my = ((a.y + b.y) / 2) * 1.42
    edges.push({ id: `xr:${key}`, from: a.id, to: b.id, d: `M${a.x},${a.y} Q${mx},${my} ${b.x},${b.y}`, kind: 'relation', title: `${count}` })
  }
  const R = RU + 110
  return { nodes, edges, rings: [{ r: RU + 80, label: 'universe' }], bounds: [-R - 40, -R - 40, R + 40, R + 40] }
}

// ───────────────────────────── L1 Domain ─────────────────────────────

export function sceneDomain(ix: KnowledgeIndex, domId: string, moreLabel: (n: number) => string): Scene {
  const d = ix.domain.get(domId)!
  const { shown, rest } = conceptsShown(ix, domId)
  const n = shown.length + (rest.length ? 1 : 0)
  const RC = Math.max(220, n * 9)
  const { total, donut } = donutOf(ix, domId)
  const hub: GNode = {
    id: domId, kind: 'domain', x: 0, y: 0, r: 60, label: d.label, lines: domainLines(d.label, 60), sub: `${total}`,
    color: COLORS.neutral, state: d.unplaced ? 'unplaced' : d.lifecycle.toLowerCase(), labelMode: 'inside', donut,
  }
  const nodes: GNode[] = [hub]
  const edges: GEdge[] = []
  const at = new Map<string, GNode>()

  shown.forEach((cpt, i) => {
    const a = -Math.PI / 2 + (i * 2 * Math.PI) / n
    const p = polar(RC, a)
    const node = conceptNode(ix, cpt, p.x, p.y, 9 + 1.8 * Math.sqrt(weight(ix, cpt)), a)
    nodes.push(node)
    at.set(cpt.id, node)
    const { p: s, q } = between(hub, node, 70, (node.r ?? 0) + 4)
    edges.push({ id: `sp:${cpt.id}`, from: domId, to: cpt.id, d: line(s, q), kind: 'spoke' })
  })
  if (rest.length) {
    const a = -Math.PI / 2 + (shown.length * 2 * Math.PI) / n, p = polar(RC, a)
    nodes.push({ id: moreId(domId), kind: 'more', x: p.x, y: p.y, r: 22, label: moreLabel(rest.length), color: COLORS.concept, labelMode: 'radial', angle: a })
  }
  for (const r of ix.relations) {
    const a = at.get(r.from), b = at.get(r.to)
    if (!a || !b || a === b) continue
    const mx = ((a.x + b.x) / 2) * 0.55, my = ((a.y + b.y) / 2) * 0.55
    edges.push({ id: r.id, from: a.id, to: b.id, d: `M${a.x},${a.y} Q${mx},${my} ${b.x},${b.y}`, kind: 'relation', status: r.lifecycle.toLowerCase(), title: r.type })
  }
  // Unplaced also holds claims no relation ties to a concept: one honest ring of cards would not fit, so they are listed in the inspector.
  return { nodes, edges, rings: [{ r: RC }], bounds: boundsOf(nodes, 40) }
}

// ───────────────────────────── L2 Concept ─────────────────────────────

export const CLAIM_W = 256, CLAIM_H = 56, EV_W = 184, EV_H = 26, SRC_W = 232, SRC_H = 32
export const X_CLAIM = 330, X_EV = 630, X_SRC = 910

export function sceneConcept(ix: KnowledgeIndex, cid: string, moreLabel: (n: number) => string): Scene {
  const cpt = ix.concept.get(cid)!
  const nodes: GNode[] = []
  const edges: GEdge[] = []
  // Evidence recorded on the concept itself sits in the claims column as its own row.
  type Row = { id: string; claim?: KClaim; evs: KEvidence[]; y: number }
  const claims = ix.claimsOf.get(cid) ?? []
  const direct = ix.evidenceOf.get(cid) ?? []
  const rows: Row[] = claims.slice(0, CAP.claims).map((cl) => ({ id: cl.id, claim: cl, evs: ix.evidenceOf.get(cl.id) ?? [], y: 0 }))
  if (direct.length) rows.push({ id: `direct:${cid}`, evs: direct, y: 0 })

  let y = 0
  for (const r of rows) {
    const shownEv = Math.min(r.evs.length, CAP.evidence) + (r.evs.length > CAP.evidence ? 1 : 0)
    const h = Math.max(84, shownEv * 34 + 24)
    r.y = y + h / 2
    y += h
  }
  const evY = new Map<string, number>()
  const srcOf = new Map<string, KSource[]>()
  for (const r of rows) {
    r.y -= y / 2
    if (r.claim) {
      nodes.push({
        id: r.id, kind: 'claim', x: X_CLAIM, y: r.y, w: CLAIM_W, h: CLAIM_H, label: r.claim.statement, lines: wrap(r.claim.statement, 38),
        color: COLORS.claim, state: r.claim.lifecycle.toLowerCase(), flags: r.evs.length ? [] : ['noEvidence'], labelMode: 'inside',
      })
      for (const s of r.claim.sources) srcOf.set(r.id, [...(srcOf.get(r.id) ?? []), s])
    } else {
      nodes.push({ id: r.id, kind: 'tag', x: X_CLAIM, y: r.y, label: 'hdr:direct', color: COLORS.neutral, labelMode: 'inside' })
    }
    const evs = r.evs.slice(0, CAP.evidence)
    const slots = evs.length + (r.evs.length > CAP.evidence ? 1 : 0)
    evs.forEach((e, j) => {
      const ey = r.y + (j - (slots - 1) / 2) * 34
      evY.set(e.id, ey)
      srcOf.set(e.id, e.sources)
      nodes.push({ id: e.id, kind: 'evidence', x: X_EV, y: ey, w: EV_W, h: EV_H, label: e.stance, sub: e.evidenceType, color: COLORS.stance[e.stance] ?? COLORS.neutral, state: e.lifecycle.toLowerCase(), labelMode: 'inside' })
      edges.push({ id: `ev:${e.id}`, from: r.id, to: e.id, d: hcurve(r.claim ? X_CLAIM + CLAIM_W / 2 : X_CLAIM + 60, r.y, X_EV - EV_W / 2, ey), kind: 'evidence', color: COLORS.stance[e.stance] })
    })
    if (r.evs.length > CAP.evidence) {
      const ey = r.y + (slots - 1 - (slots - 1) / 2) * 34
      nodes.push({ id: `more:ev:${r.id}`, kind: 'more', x: X_EV, y: ey, w: EV_W, h: EV_H, label: moreLabel(r.evs.length - CAP.evidence), color: COLORS.evidence, labelMode: 'inside' })
    }
  }

  // Sources: what evidence and claims cite. Past the cap, one "+N" card.
  const cites = new Map<string, { s: KSource; from: string[] }>()
  for (const [from, list] of srcOf) for (const s of list) {
    const c = cites.get(s.id)
    if (c) { if (!c.from.includes(from)) c.from.push(from) } else cites.set(s.id, { s, from: [from] })
  }
  const anchorY = (id: string) => evY.get(id) ?? rows.find((r) => r.id === id)?.y ?? 0
  const all = [...cites.values()].map((c) => ({ ...c, want: c.from.reduce((n, f) => n + anchorY(f), 0) / c.from.length, y: 0 })).sort((a, b) => a.want - b.want)
  const listed = all.length > CAP.sources ? all.slice(0, CAP.sources - 1) : all
  listed.forEach((p, i) => { p.y = i ? Math.max(p.want, listed[i - 1].y + SRC_H + 12) : p.want })
  const drift = listed.reduce((s, p) => s + p.y - p.want, 0) / Math.max(listed.length, 1)
  for (const p of listed) {
    p.y -= drift
    const sid = `src:${p.s.id}`
    nodes.push({ id: sid, kind: 'source', x: X_SRC, y: p.y, w: SRC_W, h: SRC_H, label: p.s.label, color: COLORS.source, labelMode: 'inside' })
    for (const f of p.from) {
      const fromX = evY.has(f) ? X_EV + EV_W / 2 : X_CLAIM + CLAIM_W / 2
      edges.push({ id: `ci:${f}>${sid}`, from: f, to: sid, d: hcurve(fromX, anchorY(f), X_SRC - SRC_W / 2, p.y), kind: 'cites' })
    }
  }
  if (all.length > listed.length) {
    const last = listed.length ? listed[listed.length - 1].y + SRC_H + 12 : 0
    nodes.push({ id: `more:src:${cid}`, kind: 'more', x: X_SRC, y: last, w: SRC_W, h: SRC_H, label: moreLabel(all.length - listed.length), color: COLORS.source, labelMode: 'inside' })
  }
  if (claims.length > CAP.claims) {
    nodes.push({ id: `more:cl:${cid}`, kind: 'more', x: X_CLAIM, y: y / 2 + 40, w: CLAIM_W, h: 30, label: moreLabel(claims.length - CAP.claims), color: COLORS.claim, labelMode: 'inside' })
  }

  nodes.push({ ...conceptNode(ix, cpt, 0, 0, 42, undefined, 'inside'), lines: wrap(cpt.label, 12), navigable: false })
  for (const r of rows) edges.push({ id: `cl:${r.id}`, from: cid, to: r.id, d: hcurve(46, 0, X_CLAIM - (r.claim ? CLAIM_W / 2 : 60), r.y), kind: 'spoke' })

  // Under the concept: related concepts (each opens its own L2).
  const rels = relatedConcepts(ix, cid).slice(0, 10)
  if (rels.length) nodes.push({ id: 'tag:hdr-left', kind: 'tag', x: 0, y: 92, label: 'hdr:related', color: COLORS.neutral, labelMode: 'inside' })
  rels.forEach(({ other: oid, rel }, i) => {
    const other = ix.concept.get(oid)!
    const n: GNode = { ...conceptNode(ix, other, 0, 128 + i * 40, 9, undefined, 'inside'), w: 236, h: 28, sub: rel.type, id: other.id }
    nodes.push(n)
    const vx = -n.w! / 2 - 14
    edges.push({ id: `l:${rel.id}`, from: cid, to: n.id, d: `M-30,30 C${vx},70 ${vx},${n.y} ${-n.w! / 2},${n.y}`, kind: 'relation', status: rel.lifecycle.toLowerCase(), title: rel.type })
  })
  return { nodes, edges, rings: [], bounds: boundsOf(nodes, 80) }
}

/** L2: the person's highlights on this concept sit above it, the first thing you read (prototype `withExcerpts`). */
export function withHighlights(s: Scene, cid: string, exs: Excerpt[], moreLabel: (n: number) => string): Scene {
  if (!exs.length) return s
  const W = 290, H = 62, GAP = 14
  const nodes = [...s.nodes], edges = [...s.edges]
  let y = -80 - H / 2
  const shown = exs.slice(0, CAP.excerpts)
  shown.forEach((e, i) => {
    nodes.push({
      id: `hl:${e.id}`, kind: 'excerpt', x: 0, y, w: W, h: H, label: e.quote, lines: wrap(`“${e.quote}”`, 44),
      sub: e.created_at.slice(0, 10), color: COLORS.amber, state: e.intent.toLowerCase(), labelMode: 'inside',
    })
    edges.push({ id: `hle:${e.id}`, from: `hl:${e.id}`, to: i === 0 ? cid : `hl:${shown[i - 1].id}`, d: `M0,${y + H / 2} L0,${i === 0 ? -44 : y + H / 2 + GAP}`, kind: 'highlight' })
    y -= H + GAP
  })
  if (exs.length > shown.length) {
    nodes.push({ id: `more:hl:${cid}`, kind: 'tag', x: 0, y: y + H / 2 + 6, label: `amber:${moreLabel(exs.length - shown.length)}`, color: COLORS.amber, labelMode: 'inside' })
    y -= 22
  }
  nodes.push({ id: 'tag:hl', kind: 'tag', x: 0, y: y + H / 2 - 4, label: 'hdr:yours', color: COLORS.amber, labelMode: 'inside' })
  const [x0, y0, x1, y1] = s.bounds
  return { ...s, nodes, edges, bounds: [Math.min(x0, -W / 2 - 60), Math.min(y0, y - 30), x1, y1] }
}

