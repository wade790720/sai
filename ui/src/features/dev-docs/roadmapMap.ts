import { MarkerType, Position, type Edge, type Node } from '@xyflow/react'

/** ROADMAP v2 (docs/source/ROADMAP.yaml), as the bundle carries it. */
export type RoadmapStatus = 'shipped' | 'in_progress' | 'planned' | 'future'
export interface RoadmapLayer { id: string; title: string; summary?: string }
export interface RoadmapNode {
  id: string
  title: string
  layer: string
  status: RoadmapStatus
  since?: string
  /** An id, or {id, url} when the ticket's Notion page is known. */
  tickets?: (string | { id: string; url?: string })[]
  decisions?: string[]
  evidence?: string[]
  depends_on?: string[]
  state_key?: string | string[]
  /** Built and engineering-verified, not yet accepted by the Owner (drawn blue, outlined, 「待驗收」). */
  acceptance?: 'owner_pending'
  /** Labelled 「原型」. */
  maturity?: 'prototype'
}
export interface RoadmapV2 { layers: RoadmapLayer[]; nodes: RoadmapNode[] }

/** The three toggles: only shipped (how Sai works today), everything, only the future. */
export type RoadmapFilter = 'shipped' | 'all' | 'future'
/** Layers top to bottom ('down') on a narrow window, left to right ('right') on a wide one. */
export type RoadmapDirection = 'down' | 'right'

export const NODE_W = 196
export const NODE_H = 40
const GAP = 14
const PAD = 16
const LABEL_H = 34
const BAND_GAP = 28

export const isRoadmapV2 = (value: unknown): value is RoadmapV2 =>
  !!value && Array.isArray((value as RoadmapV2).layers) && Array.isArray((value as RoadmapV2).nodes)

export const visibleIn = (filter: RoadmapFilter, status: RoadmapStatus) =>
  filter === 'all' || (filter === 'shipped' ? status === 'shipped' : status === 'future')

/**
 * Lay the map out with plain arithmetic (no layout dependency): one band per
 * layer, its nodes in a grid inside the band (8 across when the layers run
 * down, 2 across when they run right), edges from each depends_on to its node.
 * Read-only: nothing is draggable or connectable.
 */
export function buildRoadmapMap(map: RoadmapV2, filter: RoadmapFilter, direction: RoadmapDirection): { nodes: Node[]; edges: Edge[] } {
  const across = direction === 'down' ? 8 : 2
  const nodes: Node[] = []
  const shown = new Set<string>()
  let offset = 0
  for (const layer of map.layers) {
    const members = map.nodes.filter((n) => n.layer === layer.id && visibleIn(filter, n.status))
    const cols = Math.max(1, Math.min(across, members.length))
    const rows = Math.max(1, Math.ceil(members.length / across))
    const w = PAD * 2 + cols * NODE_W + (cols - 1) * GAP
    const h = LABEL_H + PAD + rows * NODE_H + (rows - 1) * GAP
    const at = direction === 'down' ? { x: 0, y: offset } : { x: offset, y: 0 }
    nodes.push({
      id: `layer:${layer.id}`,
      type: 'layer',
      position: at,
      data: { label: layer.title },
      width: Math.max(w, NODE_W + PAD * 2),
      height: h,
      style: { width: Math.max(w, NODE_W + PAD * 2), height: h },
      className: 'rm-layer',
      selectable: false,
      draggable: false,
      zIndex: -1,
    })
    members.forEach((n, i) => {
      shown.add(n.id)
      nodes.push({
        id: n.id,
        position: { x: at.x + PAD + (i % across) * (NODE_W + GAP), y: at.y + LABEL_H + Math.floor(i / across) * (NODE_H + GAP) },
        type: 'cap',
        data: { label: n.title, status: n.status, acceptance: n.acceptance, maturity: n.maturity },
        className: `rm-node is-${n.status}${n.acceptance ? ' is-pending' : ''}${n.maturity ? ' is-prototype' : ''}`,
        width: NODE_W,
        height: NODE_H,
        draggable: false,
        connectable: false,
        sourcePosition: direction === 'down' ? Position.Bottom : Position.Right,
        targetPosition: direction === 'down' ? Position.Top : Position.Left,
      })
    })
    offset += (direction === 'down' ? h : Math.max(w, NODE_W + PAD * 2)) + BAND_GAP
  }
  const edges: Edge[] = map.nodes.flatMap((n) => (shown.has(n.id) ? (n.depends_on ?? []).filter((d) => shown.has(d)) : []).map((d) => ({
    id: `${d}->${n.id}`,
    source: d,
    target: n.id,
    className: 'rm-edge',
    markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14 },
  })))
  return { nodes, edges }
}
