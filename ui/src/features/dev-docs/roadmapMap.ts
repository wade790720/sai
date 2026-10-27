import { MarkerType, Position, type Edge, type Node } from '@xyflow/react'

/** ROADMAP v3 (docs/source/ROADMAP.yaml), as the bundle carries it. */
export type RoadmapStatus = 'shipped' | 'in_progress' | 'planned' | 'future'
export type RoadmapAcceptance = 'owner_pending' | 'fable_verified' | 'live_pending'
export interface RoadmapLayer { id: string; title: string; summary?: string }
/** What the Owner is trying to get. Every node serves at least one goal; the map is laid out by goal. */
export interface RoadmapGoal { id: string; title: string; question: string; summary?: string }
export interface RoadmapNode {
  id: string
  title: string
  layer: string
  status: RoadmapStatus
  /** Goals this capability serves; the first one is where the map places it. */
  serves?: string[]
  /** Why it exists, one line. */
  why?: string
  /** While unfinished: the problem it is solving right now. */
  problem?: string
  since?: string
  /** An id, or {id, url} when the ticket's Notion page is known. */
  tickets?: (string | { id: string; url?: string })[]
  decisions?: string[]
  evidence?: string[]
  depends_on?: string[]
  state_key?: string | string[]
  acceptance?: RoadmapAcceptance
  accepted_on?: string
  acceptance_note?: string
  /** Labelled 「原型」. */
  maturity?: 'prototype'
  /** Which version of the approved plan delivers it (a horizons id). */
  horizon?: string
}
/** One version of the plan: what it proves, and the criterion that says it is done. */
export interface RoadmapHorizon { id: string; title: string; proves?: string; criterion?: string }
export interface RoadmapV2 { layers: RoadmapLayer[]; nodes: RoadmapNode[]; goals?: RoadmapGoal[]; horizons?: RoadmapHorizon[] }

/** The three toggles: only shipped (how Sai works today), everything, only the future. */
export type RoadmapFilter = 'shipped' | 'all' | 'future'

export const NODE_W = 188
export const NODE_H = 38
const GAP = 10
const PAD = 14
const GOAL_HEAD_H = 64
const BAND_LABEL_W = 70
const BAND_GAP = 18
const COL_GAP = 26
/** One node per row: six goal columns then fit a laptop canvas at a readable scale (two across halves it). */
const ACROSS = 1
/** Rows top to bottom: the foundation first, what is furthest away at the bottom (Owner 2026-10-27). */
export const BANDS: RoadmapStatus[] = ['shipped', 'in_progress', 'planned', 'future']

export const isRoadmapV2 = (value: unknown): value is RoadmapV2 =>
  !!value && Array.isArray((value as RoadmapV2).layers) && Array.isArray((value as RoadmapV2).nodes)
export const hasGoals = (map: RoadmapV2): map is RoadmapV2 & { goals: RoadmapGoal[] } => Array.isArray(map.goals) && map.goals.length > 0

export const visibleIn = (filter: RoadmapFilter, status: RoadmapStatus) =>
  filter === 'all' || (filter === 'shipped' ? status === 'shipped' : status === 'future')

export const primaryGoal = (n: RoadmapNode) => n.serves?.[0] ?? ''

/** Transitive depends_on (what it is built on) and the reverse (what it enables). */
export function chainOf(map: RoadmapV2, id: string): { up: Set<string>; down: Set<string> } {
  const byId = new Map(map.nodes.map((n) => [n.id, n]))
  const up = new Set<string>()
  const walkUp = (x: string) => { for (const d of byId.get(x)?.depends_on ?? []) if (!up.has(d)) { up.add(d); walkUp(d) } }
  walkUp(id)
  const down = new Set<string>()
  const walkDown = (x: string) => { for (const n of map.nodes) if (n.depends_on?.includes(x) && !down.has(n.id)) { down.add(n.id); walkDown(n.id) } }
  walkDown(id)
  return { up, down }
}

/**
 * Goal-first layout, plain arithmetic (no layout dependency): one column per goal, four status bands
 * top to bottom (shipped → in progress → planned → future), bands aligned across columns so a row reads
 * as one status everywhere. depends_on edges run from the foundation downward. With `focus`, the chain of
 * that node (what it builds on, what it enables) is lit and everything else dims. Read-only.
 */
export function buildRoadmapMap(map: RoadmapV2, filter: RoadmapFilter, focus: string | null = null, horizon: string | null = null): { nodes: Node[]; edges: Edge[] } {
  const goals = hasGoals(map) ? map.goals : [{ id: '', title: '', question: '' }]
  const members = (g: string, s: RoadmapStatus) => map.nodes.filter((n) => primaryGoal(n) === g && n.status === s && visibleIn(filter, n.status))
  const rowsFor = (s: RoadmapStatus) => Math.max(1, ...goals.map((g) => Math.ceil(members(g.id, s).length / ACROSS)))
  const bands = BANDS.filter((s) => visibleIn(filter, s))
  const bandH = Object.fromEntries(bands.map((s) => [s, PAD + rowsFor(s) * NODE_H + (rowsFor(s) - 1) * GAP + PAD])) as Record<RoadmapStatus, number>
  const colW = PAD * 2 + ACROSS * NODE_W + (ACROSS - 1) * GAP
  const chain = focus ? chainOf(map, focus) : null
  const byId = new Map(map.nodes.map((n) => [n.id, n]))
  // A chosen version lights its own nodes and dims the rest; a selected node's chain wins over it.
  const inHorizon = (id: string) => !horizon || byId.get(id)?.horizon === horizon
  const inChain = (id: string) => chain ? (id === focus || chain.up.has(id) || chain.down.has(id)) : inHorizon(id)
  const nodes: Node[] = []
  const shown = new Set<string>()

  // Band labels down the left.
  let y = GOAL_HEAD_H + BAND_GAP
  const bandY: Record<string, number> = {}
  for (const s of bands) {
    bandY[s] = y
    nodes.push({ id: `band:${s}`, type: 'band', position: { x: 0, y }, data: { status: s }, width: BAND_LABEL_W, height: bandH[s], style: { width: BAND_LABEL_W, height: bandH[s] }, className: `rm-band is-${s}`, selectable: false, draggable: false, zIndex: -1 })
    y += bandH[s] + BAND_GAP
  }
  const totalH = y - BAND_GAP

  goals.forEach((g, gi) => {
    const x = BAND_LABEL_W + COL_GAP + gi * (colW + COL_GAP)
    const focusNode = focus ? map.nodes.find((n) => n.id === focus) : undefined
    nodes.push({ id: `goal:${g.id}`, type: 'goal', position: { x, y: 0 }, data: { title: g.title, question: g.question, focus: !!focusNode?.serves?.includes(g.id) }, width: colW, height: totalH, style: { width: colW, height: totalH }, className: 'rm-goal', selectable: false, draggable: false, zIndex: -2 })
    for (const s of bands) {
      members(g.id, s).forEach((n, i) => {
        shown.add(n.id)
        const role = chain
          ? (n.id === focus ? ' is-focus' : chain.up.has(n.id) ? ' is-up' : chain.down.has(n.id) ? ' is-down' : ' is-dim')
          : (horizon && !inHorizon(n.id) ? ' is-dim' : '')
        nodes.push({
          id: n.id,
          type: 'cap',
          position: { x: x + PAD + (i % ACROSS) * (NODE_W + GAP), y: bandY[s] + PAD + Math.floor(i / ACROSS) * (NODE_H + GAP) },
          data: { label: n.title, status: n.status, acceptance: n.acceptance, maturity: n.maturity, also: (n.serves ?? []).slice(1).length },
          className: `rm-node is-${n.status}${n.acceptance === 'owner_pending' || n.acceptance === 'live_pending' ? ' is-pending' : ''}${n.acceptance === 'fable_verified' ? ' is-verified' : ''}${n.maturity ? ' is-prototype' : ''}${role}`,
          width: NODE_W,
          height: NODE_H,
          draggable: false,
          connectable: false,
          selected: n.id === focus,
          sourcePosition: Position.Bottom,
          targetPosition: Position.Top,
          zIndex: inChain(n.id) ? 2 : 1,
        })
      })
    }
  })

  const edges: Edge[] = map.nodes.flatMap((n) => (shown.has(n.id) ? (n.depends_on ?? []).filter((d) => shown.has(d)) : []).map((d) => {
    const lit = inChain(d) && inChain(n.id)
    return {
      id: `${d}->${n.id}`,
      source: d,
      target: n.id,
      className: `rm-edge${chain ? (lit ? ' is-lit' : ' is-dim') : horizon && !lit ? ' is-dim' : ''}`,
      markerEnd: { type: MarkerType.ArrowClosed, width: 12, height: 12 },
      zIndex: lit ? 3 : 0,
    }
  }))
  return { nodes, edges }
}
