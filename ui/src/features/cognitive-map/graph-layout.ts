import type { SaiEdge, SaiNode } from './graph-data'
import type { GraphNodeId } from './types'
import type { ObservationState } from '../../types/sai'

const CX = 520
const CY = 340

function polar(cx: number, cy: number, r: number, deg: number) {
  const rad = ((deg - 90) * Math.PI) / 180
  return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad) }
}

/** Deterministic orbital layout — Core centered, systems inner, universes outer. */
export function layoutGraph(
  nodes: SaiNode[],
  edges: SaiEdge[],
  opts: {
    selectedId: string | null
    drilledUniverse: GraphNodeId | null
    activeUniverse: string
    observation?: ObservationState
  },
): { nodes: SaiNode[]; edges: SaiEdge[] } {
  const byId = new Map(nodes.map((n) => [n.id, { ...n, position: { ...n.position } }]))

  const systemOrbit: { id: GraphNodeId; deg: number }[] = [
    { id: 'universes', deg: 0 },
    { id: 'tools', deg: 51 },
    { id: 'memory', deg: 102 },
    { id: 'models', deg: 154 },
    { id: 'perception', deg: 205 },
    { id: 'agents', deg: 257 },
    { id: 'guardian', deg: 308 },
  ]

  const universeOrbit: { id: GraphNodeId; deg: number }[] = [
    { id: 'universe-general', deg: -28 },
    { id: 'universe-coding', deg: 0 },
    { id: 'universe-lol', deg: 28 },
    { id: 'universe-marketing', deg: 52 },
  ]

  const core = byId.get('sai-core')
  if (core) core.position = { x: CX - 52, y: CY - 52 }

  for (const s of systemOrbit) {
    const node = byId.get(s.id)
    if (!node) continue
    const p = polar(CX, CY, 210, s.deg)
    node.position = { x: p.x - 36, y: p.y - 22 }
  }

  const uniHub = byId.get('universes')
  const uniOrigin = uniHub
    ? { x: uniHub.position.x + 36, y: uniHub.position.y + 22 }
    : polar(CX, CY, 210, 0)

  for (const u of universeOrbit) {
    const node = byId.get(u.id)
    if (!node) continue
    const p = polar(uniOrigin.x, uniOrigin.y, 118, u.deg)
    node.position = { x: p.x - 40, y: p.y - 20 }
  }

  // Level-1 children around selected parent (or always around active systems when selected)
  const revealParents = new Set<string>()
  if (opts.selectedId) {
    const sel = byId.get(opts.selectedId)
    if (sel?.data.kind === 'system' || sel?.data.kind === 'universe') {
      revealParents.add(opts.selectedId)
    }
    if (sel?.data.parentId) revealParents.add(sel.data.parentId)
  }
  if (opts.drilledUniverse) revealParents.add(opts.drilledUniverse)

  // Default light reveal for active universe coding children only when drilled
  for (const node of byId.values()) {
    if (node.data.kind !== 'data') continue
    const parent = node.data.parentId
    if (!parent) continue
    const parentNode = byId.get(parent)
    const show =
      revealParents.has(parent) ||
      (opts.drilledUniverse === parent) ||
      (opts.selectedId === parent)

    if (!show) {
      node.hidden = true
      continue
    }
    node.hidden = false
    const siblings = [...byId.values()].filter(
      (n) => n.data.parentId === parent && n.data.kind === 'data',
    )
    const idx = siblings.findIndex((s) => s.id === node.id)
    const count = Math.max(siblings.length, 1)
    const span = Math.min(140, 28 * count)
    const start = -span / 2
    const deg = start + (span * idx) / Math.max(count - 1, 1)
    const origin = parentNode
      ? { x: parentNode.position.x + 36, y: parentNode.position.y + 18 }
      : { x: CX, y: CY }
    const p = polar(origin.x, origin.y, 96, deg + (parent === 'universes' ? 0 : 180))
    // For universe children under coding, fan below
    const fan = polar(origin.x, origin.y, 100, 90 + deg * 0.6)
    const use = parent.startsWith('universe-') || parent === 'tools' || parent === 'models' || parent === 'memory' || parent === 'perception'
      ? fan
      : p
    // Deterministic per-node jitter — perfectly even fan-outs read as an org chart, not a living network.
    let h = 0
    for (let i = 0; i < node.id.length; i++) h = (h * 31 + node.id.charCodeAt(i)) >>> 0
    const jx = ((h % 11) - 5) * 1.6
    const jy = (((h >> 4) % 11) - 5) * 1.6
    node.position = { x: use.x - 28 + jx, y: use.y - 12 + jy }
  }

  // Focus dimming via className / style opacity on nodes
  const connected = new Set<string>()
  if (opts.selectedId) {
    connected.add(opts.selectedId)
    for (const edge of edges) {
      if (edge.source === opts.selectedId || edge.target === opts.selectedId) {
        connected.add(edge.source)
        connected.add(edge.target)
      }
    }
  }

  const laidOut = [...byId.values()].map((node) => {
    const isSelected = node.id === opts.selectedId
    const isRelated = !opts.selectedId || connected.has(node.id)
    const isActiveUniverse =
      node.id === `universe-${opts.activeUniverse}` ||
      (opts.activeUniverse === 'coding' && node.id === 'universe-coding')
    const opacity = opts.selectedId ? (isRelated ? 1 : 0.28) : 1
    return {
      ...node,
      style: {
        ...node.style,
        opacity,
        transition: 'opacity 320ms var(--sai-ease)',
        zIndex: isSelected ? 10 : isActiveUniverse ? 5 : 1,
      },
      data: {
        ...node.data,
        activity:
          node.id === 'sai-core' && opts.observation === 'thinking'
            ? 'thinking'
            : isActiveUniverse && node.data.kind === 'universe'
              ? 'active'
              : node.data.activity,
      },
      selected: isSelected,
    }
  })

  const laidEdges = edges.map((edge) => {
    const related =
      !opts.selectedId ||
      edge.source === opts.selectedId ||
      edge.target === opts.selectedId
    const bothVisible =
      !laidOut.find((n) => n.id === edge.source)?.hidden &&
      !laidOut.find((n) => n.id === edge.target)?.hidden

    let state: 'inactive' | 'related' | 'active' | 'critical' = 'inactive'
    if (opts.selectedId && related) state = 'related'
    if (edge.data?.flow && related) state = 'active'
    if (edge.source === opts.selectedId || edge.target === opts.selectedId) {
      if (edge.data?.flow) state = 'active'
      else state = 'related'
    }

    return {
      ...edge,
      hidden: !bothVisible,
      data: {
        ...edge.data,
        state,
        flow: Boolean(edge.data?.flow && (state === 'active' || !opts.selectedId)),
      },
      style: {
        opacity: opts.selectedId ? (related ? 1 : 0.22) : 0.55,
        transition: 'opacity 320ms var(--sai-ease)',
      },
    }
  })

  return { nodes: laidOut, edges: laidEdges }
}
