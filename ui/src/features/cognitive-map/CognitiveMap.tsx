import {
  Background,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type EdgeTypes,
  type Node,
  type NodeTypes,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { useCallback, useEffect, useMemo } from 'react'
import { GRAPH_EDGES, GRAPH_NODES } from './graph-data'
import { layoutGraph } from './graph-layout'
import { CognitiveEdge } from './CognitiveEdge'
import { SaiCoreNode } from './nodes/SaiCoreNode'
import { SystemNode } from './nodes/SystemNode'
import { UniverseNode } from './nodes/UniverseNode'
import { DataNode } from './nodes/DataNode'
import type { CognitiveNodeData, GraphNodeId } from './types'
import type { ObservationState, UniverseId } from '../../types/sai'

const nodeTypes: NodeTypes = {
  core: SaiCoreNode,
  system: SystemNode,
  universe: UniverseNode,
  data: DataNode,
}

const edgeTypes: EdgeTypes = {
  cognitive: CognitiveEdge,
}

interface CognitiveMapProps {
  activeUniverse: UniverseId
  selectedId: string | null
  drilledUniverse: GraphNodeId | null
  onSelect: (id: string | null) => void
  onDrill: (id: GraphNodeId | null) => void
  decisionNear?: { nodeId: string; message: string; confidence: number; level: string } | null
  observation?: ObservationState
}

function MapInner({
  activeUniverse,
  selectedId,
  drilledUniverse,
  onSelect,
  onDrill,
  decisionNear,
  observation,
}: CognitiveMapProps) {
  const { setCenter, getNode, flowToScreenPosition } = useReactFlow()

  const { nodes, edges } = useMemo(
    () =>
      layoutGraph(GRAPH_NODES, GRAPH_EDGES, {
        selectedId,
        drilledUniverse,
        activeUniverse,
        observation,
      }),
    [selectedId, drilledUniverse, activeUniverse, observation],
  )

  useEffect(() => {
    if (!selectedId) return
    const node = getNode(selectedId)
    if (!node) return
    void setCenter(node.position.x + 40, node.position.y + 24, {
      zoom: 1.05,
      duration: 480,
    })
  }, [selectedId, getNode, setCenter])

  const onNodeClick = useCallback(
    (_: React.MouseEvent, node: Node<CognitiveNodeData>) => {
      onSelect(node.id)
    },
    [onSelect],
  )

  const onNodeDoubleClick = useCallback(
    (_: React.MouseEvent, node: Node<CognitiveNodeData>) => {
      if (node.data.kind === 'universe') {
        onDrill(node.id as GraphNodeId)
        onSelect(node.id)
      }
    },
    [onDrill, onSelect],
  )

  const onPaneClick = useCallback(() => {
    onSelect(null)
  }, [onSelect])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (drilledUniverse) onDrill(null)
        else onSelect(null)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [drilledUniverse, onDrill, onSelect])

  const decisionScreen = decisionNear
    ? (() => {
        const node = getNode(decisionNear.nodeId)
        if (!node) return null
        return flowToScreenPosition({
          x: node.position.x + 100,
          y: node.position.y - 4,
        })
      })()
    : null

  return (
    <div className="sai-map">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        fitView
        fitViewOptions={{ padding: 0.18 }}
        minZoom={0.55}
        maxZoom={1.6}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable
        panOnScroll
        zoomOnScroll
        onNodeClick={onNodeClick}
        onNodeDoubleClick={onNodeDoubleClick}
        onPaneClick={onPaneClick}
        proOptions={{ hideAttribution: true }}
      >
        <Background gap={28} size={1} color="rgba(227,232,235,0.035)" />
      </ReactFlow>

      {decisionNear && decisionScreen && (
        <div
          className="sai-thought"
          style={{ left: decisionScreen.x, top: decisionScreen.y }}
        >
          <div className="sai-thought__title">
            {decisionNear.nodeId.replace('universe-', '').toUpperCase()}
          </div>
          <div className="sai-thought__msg">{decisionNear.message}</div>
          <div className="sai-thought__meta">
            confidence {Math.round(decisionNear.confidence * 100)}% · {decisionNear.level} · Demo
          </div>
        </div>
      )}
    </div>
  )
}

export function CognitiveMap(props: CognitiveMapProps) {
  return (
    <ReactFlowProvider>
      <MapInner {...props} />
    </ReactFlowProvider>
  )
}
