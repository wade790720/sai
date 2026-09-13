import { memo, useMemo } from 'react'
import {
  Background,
  BaseEdge,
  Handle,
  Position,
  ReactFlow,
  ReactFlowProvider,
  getBezierPath,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
  type NodeTypes,
  type EdgeTypes,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import type { SaiScene, SceneNodeModel } from '../../lib/sai-docs/types'
import { externalRelations } from '../../lib/sai-docs/scene-registry'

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
  type: string
}
type RelationEdge = Edge<RelationEdgeData, 'relation'>

function CenterNode({ data }: NodeProps & { data: Extract<MapNodeData, { kind: 'center' }> }) {
  return (
    <div className="scene-node-center">
      <Handle type="source" id="s-top" position={Position.Top} className="sai-handle" />
      <Handle type="source" id="s-bottom" position={Position.Bottom} className="sai-handle" />
      <Handle type="source" id="s-left" position={Position.Left} className="sai-handle" />
      <Handle type="source" id="s-right" position={Position.Right} className="sai-handle" />
      <Handle type="target" id="t-top" position={Position.Top} className="sai-handle" />
      <div className="scene-node-center__ring scene-node-center__ring--outer" />
      <div className="scene-node-center__ring scene-node-center__ring--inner" />
      <div className="scene-node-center__body">
        <span className="scene-node-center__label">{data.scene.name}</span>
        <span className="scene-node-center__sub">{data.scene.type}</span>
      </div>
    </div>
  )
}

function ChildNode({ data, selected }: NodeProps & { data: Extract<MapNodeData, { kind: 'child' }> }) {
  return (
    <div
      className={`scene-node-child accent-${accentFor(data.type)} ${selected ? 'is-selected' : ''} ${
        data.enterPath ? 'is-enterable' : ''
      }`}
    >
      <Handle type="target" id="t-top" position={Position.Top} className="sai-handle" />
      <Handle type="target" id="t-bottom" position={Position.Bottom} className="sai-handle" />
      <Handle type="target" id="t-left" position={Position.Left} className="sai-handle" />
      <Handle type="target" id="t-right" position={Position.Right} className="sai-handle" />
      <Handle type="source" id="s-top" position={Position.Top} className="sai-handle" />
      <Handle type="source" id="s-bottom" position={Position.Bottom} className="sai-handle" />
      <Handle type="source" id="s-left" position={Position.Left} className="sai-handle" />
      <Handle type="source" id="s-right" position={Position.Right} className="sai-handle" />
      <span className="scene-node-child__dot" />
      <div className="scene-node-child__text">
        <span className="scene-node-child__label">{data.name}</span>
        <span className="scene-node-child__type">{data.type}</span>
      </div>
      {data.enterPath && <span className="scene-node-child__enter-hint">⏎</span>}
    </div>
  )
}

function SceneEdgeComponent({
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  data,
}: EdgeProps & { data?: { type: string } }) {
  const [path, labelX, labelY] = getBezierPath({
    sourceX,
    sourceY,
    targetX,
    targetY,
    sourcePosition,
    targetPosition,
    curvature: 0.22,
  })
  return (
    <>
      <BaseEdge path={path} style={{ stroke: 'rgba(227,232,235,0.16)', strokeWidth: 1 }} />
      {data?.type && (
        <text x={labelX} y={labelY} className="scene-edge__label" textAnchor="middle">
          {data.type}
        </text>
      )}
    </>
  )
}

const nodeTypes: NodeTypes = { center: memo(CenterNode), child: memo(ChildNode) }
const edgeTypes: EdgeTypes = { relation: memo(SceneEdgeComponent) }

function accentFor(type: string): 'system' | 'universe' | 'alert' | 'memory' | 'neutral' {
  if (type === 'universe' || type === 'router') return 'universe'
  if (type.includes('memory')) return 'memory'
  if (type === 'specialist' || type === 'stage') return 'system'
  return 'neutral'
}

function polar(cx: number, cy: number, r: number, deg: number) {
  const rad = ((deg - 90) * Math.PI) / 180
  return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad) }
}

const CX = 420
const CY = 280
const RADIUS = 220

function buildGraph(scene: SaiScene) {
  const nodes: MapNode[] = [
    {
      id: `__center__${scene.id}`,
      type: 'center',
      position: { x: CX - 60, y: CY - 60 },
      data: { kind: 'center', scene },
      draggable: false,
      selectable: false,
    },
  ]

  const count = Math.max(scene.nodes.length, 1)
  scene.nodes.forEach((child, i) => {
    const deg = (360 / count) * i
    const p = polar(CX, CY, RADIUS, deg)
    nodes.push({
      id: child.id,
      type: 'child',
      position: { x: p.x - 54, y: p.y - 18 },
      data: { kind: 'child', ...child },
      draggable: false,
    })
  })

  const centerId = `__center__${scene.id}`
  const nodeIds = new Set(scene.nodes.map((n) => n.id))
  const edges: RelationEdge[] = scene.relations
    .filter((r) => nodeIds.has(r.source) && nodeIds.has(r.target))
    .map((r) => ({
      id: `${r.source}-${r.target}-${r.type}`,
      source: r.source,
      target: r.target,
      sourceHandle: 's-bottom',
      targetHandle: 't-top',
      type: 'relation',
      data: { type: r.type },
    }))

  // Implicit "contains" edges from the scene center to every direct child.
  scene.nodes.forEach((child) => {
    edges.push({
      id: `contains-${child.id}`,
      source: centerId,
      target: child.id,
      sourceHandle: 's-bottom',
      targetHandle: 't-top',
      type: 'relation',
      data: { type: '' },
    })
  })

  return { nodes, edges }
}

interface SceneMapLensProps {
  scene: SaiScene
  selectedId: string | null
  onSelect: (id: string | null) => void
  onEnter: (path: string) => void
}

function MapInner({ scene, selectedId, onSelect, onEnter }: SceneMapLensProps) {
  const { nodes, edges } = useMemo(() => buildGraph(scene), [scene])

  const styledNodes = nodes.map((n) => ({
    ...n,
    selected: n.id === selectedId,
    style: {
      opacity: selectedId && n.type === 'child' && n.id !== selectedId ? 0.55 : 1,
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
        fitViewOptions={{ padding: 0.22 }}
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
        <Background gap={28} size={1} color="rgba(227,232,235,0.035)" />
      </ReactFlow>

      {extRelations.length > 0 && (
        <div className="scene-map__external">
          <span className="scene-map__external-title">External relations</span>
          {extRelations.map((r) => (
            <span key={`${r.source}-${r.target}-${r.type}`} className="scene-map__external-item">
              {r.source} → {r.target} <em>{r.type}</em>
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
