import {
  Background,
  ReactFlow,
  ReactFlowProvider,
  type Edge,
  type Node,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { useMemo, useState } from 'react'
import type { DocsBundle } from '../types'
import { StatusBadge } from './StatusBadge'

const FLOW = [
  'perception',
  'world-state',
  'universe-router',
  'universes',
  'decision-orchestrator',
  'interrupt-manager',
  'user',
  'learning-engine',
  'memory-manager',
]

const LABELS: Record<string, string> = {
  perception: 'Perception',
  'world-state': 'World State',
  'universe-router': 'Universe Router',
  universes: 'Universes',
  'decision-orchestrator': 'Decision',
  'interrupt-manager': 'Interrupt',
  user: 'User',
  'learning-engine': 'Learning',
  'memory-manager': 'Memory',
}

export function ArchitectureGraph({
  bundle,
  mode,
}: {
  bundle: DocsBundle
  mode: 'spec' | 'live'
}) {
  const [selected, setSelected] = useState<string | null>('world-state')

  const { nodes, edges } = useMemo(() => {
    const ns: Node[] = FLOW.map((id, i) => {
      const sys = bundle.state.systems[id]
      const status = mode === 'live' ? sys?.status ?? (id === 'user' ? 'verified' : 'planned') : 'verified'
      return {
        id,
        position: { x: 40 + (i % 3) * 180, y: 30 + Math.floor(i / 3) * 110 },
        data: { label: LABELS[id] ?? id, status },
        style: {
          background: 'rgba(8,11,11,0.92)',
          border: '1px solid rgba(227,232,235,0.1)',
          borderRadius: 10,
          padding: 10,
          color: '#E3E8EB',
          fontSize: 12,
          width: 150,
          opacity: selected && selected !== id ? 0.35 : 1,
        },
      }
    })
    const es: Edge[] = FLOW.slice(0, -1).map((id, i) => ({
      id: `e-${id}-${FLOW[i + 1]}`,
      source: id,
      target: FLOW[i + 1],
      style: {
        stroke:
          selected === id || selected === FLOW[i + 1]
            ? 'rgba(143,170,165,0.7)'
            : 'rgba(227,232,235,0.14)',
      },
    }))
    // memory feedback edge
    es.push({
      id: 'e-memory-decision',
      source: 'memory-manager',
      target: 'decision-orchestrator',
      style: { stroke: 'rgba(168,152,120,0.35)', strokeDasharray: '4 4' },
    })
    return { nodes: ns, edges: es }
  }, [bundle, mode, selected])

  const detail = selected
    ? {
        title: LABELS[selected] ?? selected,
        status: bundle.state.systems[selected]?.status,
        note: bundle.state.systems[selected]?.note,
        module: bundle.spec.core_modules.find((m) => m.id === selected),
      }
    : null

  return (
    <div className="docs-arch">
      <div className="docs-arch__canvas">
        <ReactFlowProvider>
          <ReactFlow
            nodes={nodes.map((n) => ({
              ...n,
              data: {
                ...n.data,
                label: `${String(n.data.label)}${mode === 'live' && n.data.status ? `\n${n.data.status}` : ''}`,
              },
            }))}
            edges={edges}
            fitView
            nodesDraggable={false}
            nodesConnectable={false}
            proOptions={{ hideAttribution: true }}
            onNodeClick={(_, n) => setSelected(n.id)}
            onPaneClick={() => setSelected(null)}
            minZoom={0.5}
            maxZoom={1.4}
          >
            <Background gap={24} color="rgba(227,232,235,0.04)" />
          </ReactFlow>
        </ReactFlowProvider>
      </div>
      {detail && (
        <aside className="docs-arch__detail">
          <h3>{detail.title}</h3>
          {detail.status && <StatusBadge status={detail.status} />}
          <p>{detail.note || detail.module?.title || 'See SPEC for role definition.'}</p>
          <p className="docs-muted">
            {mode === 'spec' ? 'SPEC view — designed structure' : 'LIVE view — IMPLEMENTATION STATE'}
          </p>
        </aside>
      )}
    </div>
  )
}
