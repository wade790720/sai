import { memo, useMemo } from 'react'
import {
  Background,
  BaseEdge,
  EdgeLabelRenderer,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  getBezierPath,
  getStraightPath,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
  type NodeTypes,
  type EdgeTypes,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import type { SaiScene, SceneNodeModel, SceneRelationModel } from '../../lib/sai-docs/types'
import { externalRelations } from '../../lib/sai-docs/scene-registry'
import { statusColor } from '../docs/components/StatusBadge'

/**
 * Orbit map: the scene's own identity at the centre, its children on a ring.
 *
 * Three things were wrong before and all three read as "ugly" on screen:
 *
 *  1. Every edge was pinned to `s-bottom` -> `t-top` regardless of where the
 *     two nodes actually sat, so a relation between two nodes on the same
 *     horizontal (Learning -> Memory) left the bottom of one and re-entered
 *     the top of the other as a loop-back curl.
 *  2. All containment spokes also left the centre's bottom handle, so seven
 *     radial lines converged into one knot underneath the core.
 *  3. Ring order was array order, so a relation could land on the far side of
 *     the circle and cross the whole canvas as a chord.
 *
 * Handles are now chosen from geometry, spokes leave the core in the
 * direction of their child, and the ring is ordered by relation adjacency so
 * related nodes end up as neighbours and their edges stay short.
 */

const NODE_W = 182
const NODE_H = 48
const CORE = 128
const CX = 470
const CY = 300
const RX = 336
const RY = 218

type Side = 'top' | 'bottom' | 'left' | 'right'

/** Which side of a `w`x`h` box faces a point `dx,dy` away from its centre?
 *  Normalised by the box aspect, otherwise a wide-and-short node sends nearly
 *  everything out of its top or bottom. */
function sideFacing(dx: number, dy: number, w: number, h: number): Side {
  if (Math.abs(dx) * h >= Math.abs(dy) * w) return dx >= 0 ? 'right' : 'left'
  return dy >= 0 ? 'bottom' : 'top'
}

interface CenterNodeData extends Record<string, unknown> {
  kind: 'center'
  scene: SaiScene
}
interface ChildNodeData extends Record<string, unknown>, SceneNodeModel {
  kind: 'child'
}
type MapNodeData = CenterNodeData | ChildNodeData
type MapNode = Node<MapNodeData, 'center' | 'child'>

interface RelationEdgeData extends Record<string, unknown> {
  label: string
  spoke: boolean
  active: boolean
}
type RelationEdge = Edge<RelationEdgeData, 'relation'>

function CenterNode({ data }: NodeProps & { data: Extract<MapNodeData, { kind: 'center' }> }) {
  return (
    <div className="scene-core">
      {(['top', 'bottom', 'left', 'right'] as const).map((side) => (
        <Handle
          key={side}
          type="source"
          id={`s-${side}`}
          position={Position[
            (side[0].toUpperCase() + side.slice(1)) as 'Top' | 'Bottom' | 'Left' | 'Right'
          ]}
          className="sai-handle"
        />
      ))}
      <Handle type="target" id="t-top" position={Position.Top} className="sai-handle" />
      <div className="scene-core__halo" />
      <div className="scene-core__ring scene-core__ring--outer" />
      <div className="scene-core__ring scene-core__ring--inner" />
      <div className="scene-core__body">
        <span className="scene-core__label">{data.scene.name}</span>
        <span className="scene-core__sub">{data.scene.type}</span>
      </div>
    </div>
  )
}

const SIDES = ['top', 'bottom', 'left', 'right'] as const
const POSITION_OF: Record<Side, Position> = {
  top: Position.Top,
  bottom: Position.Bottom,
  left: Position.Left,
  right: Position.Right,
}

function ChildNode({ data, selected }: NodeProps & { data: Extract<MapNodeData, { kind: 'child' }> }) {
  return (
    <div
      className={`scene-node accent-${accentFor(data.type)}${selected ? ' is-selected' : ''}${
        data.enterPath ? ' is-enterable' : ''
      }`}
      style={{ ['--node-status' as string]: statusColor(data.status) }}
    >
      {SIDES.map((side) => (
        <Handle
          key={`t-${side}`}
          type="target"
          id={`t-${side}`}
          position={POSITION_OF[side]}
          className="sai-handle"
        />
      ))}
      {SIDES.map((side) => (
        <Handle
          key={`s-${side}`}
          type="source"
          id={`s-${side}`}
          position={POSITION_OF[side]}
          className="sai-handle"
        />
      ))}
      <span className="scene-node__dot" />
      <div className="scene-node__text">
        <span className="scene-node__label">{data.name}</span>
        <span className="scene-node__type">{data.type}</span>
      </div>
      {data.enterPath && (
        <span className="scene-node__enter" aria-hidden>
          ›
        </span>
      )}
    </div>
  )
}

function SceneEdgeComponent({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  markerEnd,
  data,
}: EdgeProps & { data?: RelationEdgeData }) {
  const spoke = data?.spoke
  // A containment spoke is structure, not data flow: draw it as a straight
  // radius so the ring reads as a ring. Relations bow, so two of them between
  // the same pair of neighbours stay tellable apart.
  const [path, labelX, labelY] = spoke
    ? getStraightPath({ sourceX, sourceY, targetX, targetY })
    : getBezierPath({
        sourceX,
        sourceY,
        targetX,
        targetY,
        sourcePosition,
        targetPosition,
        curvature: 0.3,
      })

  return (
    <>
      <BaseEdge
        id={id}
        path={path}
        markerEnd={markerEnd}
        className={`scene-edge${spoke ? ' scene-edge--spoke' : ''}${
          data?.active ? ' is-active' : ''
        }`}
      />
      {data?.label && (
        <EdgeLabelRenderer>
          <span
            className={`scene-edge__label${data.active ? ' is-active' : ''}`}
            style={{ transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)` }}
          >
            {data.label}
          </span>
        </EdgeLabelRenderer>
      )}
    </>
  )
}

const nodeTypes: NodeTypes = { center: memo(CenterNode), child: memo(ChildNode) }
const edgeTypes: EdgeTypes = { relation: memo(SceneEdgeComponent) }

function accentFor(type: string): 'cognition' | 'universe' | 'memory' | 'system' | 'neutral' {
  const t = type.toLowerCase()
  if (t.includes('memory')) return 'memory'
  if (t === 'router' || t.includes('universe')) return 'universe'
  if (t === 'root-system' || t === 'cognitive-system') return 'cognition'
  if (t === 'system' || t === 'specialist' || t === 'stage') return 'system'
  return 'neutral'
}

/**
 * Order the ring so related children become neighbours.
 *
 * Greedy walk: start at the least-connected node that has any relation at all
 * (a chain endpoint rather than its middle), then step to the least-connected
 * unplaced neighbour. When the walk dead-ends, a node that hangs off the
 * chain as a branch is spliced in beside its anchor rather than appended —
 * otherwise Guardian lands opposite Universes and their edge, plus its label,
 * is dragged straight across the core. Unrelated children fall out at the end.
 *
 * A ring gives each node two neighbours, so a node with three or more
 * relations always leaves one long edge. That one is routed, not prevented.
 */
function ringOrder(nodes: SceneNodeModel[], relations: SceneRelationModel[]): SceneNodeModel[] {
  const ids = new Set(nodes.map((n) => n.id))
  const adjacent = new Map<string, Set<string>>(nodes.map((n) => [n.id, new Set<string>()]))
  for (const r of relations) {
    if (!ids.has(r.source) || !ids.has(r.target)) continue
    adjacent.get(r.source)!.add(r.target)
    adjacent.get(r.target)!.add(r.source)
  }
  const degree = (id: string) => adjacent.get(id)?.size ?? 0

  const remaining = new Map(nodes.map((n) => [n.id, n]))
  const out: SceneNodeModel[] = []
  const place = (node: SceneNodeModel, at = out.length) => {
    out.splice(at, 0, node)
    remaining.delete(node.id)
  }

  const connected = nodes.filter((n) => degree(n.id) > 0)
  let current = connected.length
    ? connected.reduce((a, b) => (degree(b.id) < degree(a.id) ? b : a))
    : nodes[0]
  if (!current) return nodes
  place(current)

  while (remaining.size) {
    // Least-connected neighbour first: walk the chain's thin branches out
    // while a hub still has ring slots left for the rest of its relations.
    // Taking the hub first is what put Learning three slots from Memory.
    const onward = [...(adjacent.get(current.id) ?? [])]
      .filter((id) => remaining.has(id))
      .sort((a, b) => degree(a) - degree(b))
    if (onward.length) {
      current = remaining.get(onward[0])!
      place(current)
      continue
    }

    // Dead end: splice the unplaced node with the most placed neighbours in
    // beside the latest of them, instead of appending it to the far side.
    const placedIndex = new Map(out.map((n, i) => [n.id, i]))
    let best: { node: SceneNodeModel; anchors: number[] } | null = null
    for (const node of remaining.values()) {
      const anchors = [...(adjacent.get(node.id) ?? [])]
        .map((id) => placedIndex.get(id))
        .filter((i): i is number => i !== undefined)
      if (anchors.length && (!best || anchors.length > best.anchors.length)) {
        best = { node, anchors }
      }
    }

    current = best ? best.node : [...remaining.values()][0]
    place(current, best ? Math.max(...best.anchors) + 1 : out.length)
  }
  return out
}

function buildGraph(scene: SaiScene, selectedId: string | null) {
  const ordered = ringOrder(scene.nodes, scene.relations)
  const centerId = `__center__${scene.id}`

  const nodes: MapNode[] = [
    {
      id: centerId,
      type: 'center',
      position: { x: CX - CORE / 2, y: CY - CORE / 2 },
      data: { kind: 'center', scene },
      draggable: false,
      selectable: false,
    },
  ]

  const at = new Map<string, { x: number; y: number }>()
  const count = Math.max(ordered.length, 1)
  ordered.forEach((child, i) => {
    const rad = ((360 / count) * i - 90) * (Math.PI / 180)
    const x = CX + RX * Math.cos(rad)
    const y = CY + RY * Math.sin(rad)
    at.set(child.id, { x, y })
    nodes.push({
      id: child.id,
      type: 'child',
      position: { x: x - NODE_W / 2, y: y - NODE_H / 2 },
      data: { kind: 'child', ...child },
      draggable: false,
    })
  })

  const edges: RelationEdge[] = []

  // Containment spokes — the core owns every child. Unlabelled on purpose:
  // the fact is already carried by the shape.
  for (const child of ordered) {
    const p = at.get(child.id)!
    const outward = sideFacing(p.x - CX, p.y - CY, CORE, CORE)
    const inward = sideFacing(CX - p.x, CY - p.y, NODE_W, NODE_H)
    edges.push({
      id: `contains-${child.id}`,
      source: centerId,
      target: child.id,
      sourceHandle: `s-${outward}`,
      targetHandle: `t-${inward}`,
      type: 'relation',
      zIndex: 0,
      data: { label: '', spoke: true, active: selectedId === child.id },
    })
  }

  // Real relations, with a direction the reader can see.
  for (const r of scene.relations) {
    const a = at.get(r.source)
    const b = at.get(r.target)
    if (!a || !b) continue
    const active = selectedId === r.source || selectedId === r.target
    edges.push({
      id: `${r.source}-${r.target}-${r.type}`,
      source: r.source,
      target: r.target,
      sourceHandle: `s-${sideFacing(b.x - a.x, b.y - a.y, NODE_W, NODE_H)}`,
      targetHandle: `t-${sideFacing(a.x - b.x, a.y - b.y, NODE_W, NODE_H)}`,
      type: 'relation',
      zIndex: 2,
      data: { label: r.type, spoke: false, active },
      markerEnd: {
        type: MarkerType.ArrowClosed,
        width: 12,
        height: 12,
        color: active ? 'rgba(155, 229, 218, 0.8)' : 'rgba(227, 232, 235, 0.3)',
      },
    })
  }

  return { nodes, edges }
}

interface SceneMapLensProps {
  scene: SaiScene
  selectedId: string | null
  onSelect: (id: string | null) => void
  onEnter: (path: string) => void
}

function MapInner({ scene, selectedId, onSelect, onEnter }: SceneMapLensProps) {
  const { nodes, edges } = useMemo(() => buildGraph(scene, selectedId), [scene, selectedId])

  const styledNodes = nodes.map((n) => ({
    ...n,
    selected: n.id === selectedId,
    style: {
      opacity: selectedId && n.type === 'child' && n.id !== selectedId ? 0.42 : 1,
      transition: 'opacity 280ms var(--sai-ease)',
    },
  }))

  const extRelations = externalRelations(scene)

  return (
    <div className="scene-map">
      <ReactFlow
        nodes={styledNodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        fitView
        fitViewOptions={{ padding: 0.14 }}
        minZoom={0.5}
        maxZoom={1.5}
        nodesDraggable={false}
        nodesConnectable={false}
        panOnScroll
        zoomOnScroll
        proOptions={{ hideAttribution: true }}
        onNodeClick={(_, node) => {
          if (node.type === 'child') onSelect(node.id)
        }}
        onNodeDoubleClick={(_, node) => {
          const data = node.data as MapNodeData
          if (data.kind === 'child' && data.enterPath) onEnter(data.enterPath)
        }}
        onPaneClick={() => onSelect(null)}
      >
        <Background gap={28} size={1} color="rgba(227,232,235,0.03)" />
      </ReactFlow>

      {extRelations.length > 0 && (
        <div className="scene-map__external">
          <span className="scene-map__external-title">External relations</span>
          {extRelations.map((r) => (
            <span key={`${r.source}-${r.target}-${r.type}`} className="scene-map__external-item">
              {r.source} <span aria-hidden>→</span> {r.target} <em>{r.type}</em>
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

export function SceneMapLens(props: SceneMapLensProps) {
  return (
    <ReactFlowProvider>
      <MapInner {...props} />
    </ReactFlowProvider>
  )
}
