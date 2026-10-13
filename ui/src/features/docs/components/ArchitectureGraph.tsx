import {
  Background,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  type Edge,
  type Node,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { useMemo, useState } from 'react'
import type { DocsBundle } from '../types'
import { StatusBadge } from './StatusBadge'

/**
 * The cognitive loop as a staged left-to-right flow (DOCS-003 visual pass).
 *
 * The previous version placed nodes on an `i % 3` grid and chained edges
 * through that grid in array order, so the connections crossed the canvas as
 * spaghetti and carried no meaning. Position now encodes which stage of the
 * loop a module belongs to, and every edge is a real hand-off.
 */
const STAGES = [
  { key: 'sense', x: 0, members: ['perception'] },
  { key: 'model', x: 176, members: ['world-state'] },
  { key: 'route', x: 352, members: ['universe-router', 'universes'] },
  { key: 'decide', x: 528, members: ['decision-orchestrator', 'interrupt-manager'] },
  { key: 'act', x: 704, members: ['user'] },
  { key: 'learn', x: 880, members: ['learning-engine', 'memory-manager'] },
] as const

const STAGE_LABEL: Record<string, string> = {
  sense: 'Sense',
  model: 'Model',
  route: 'Route',
  decide: 'Decide',
  act: 'Act',
  learn: 'Learn',
}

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

/** Hand-offs between stages, plus the one feedback edge that closes the loop. */
const LINKS: Array<[string, string, 'flow' | 'branch' | 'feedback']> = [
  ['perception', 'world-state', 'flow'],
  ['world-state', 'universe-router', 'flow'],
  ['universe-router', 'universes', 'branch'],
  ['universe-router', 'decision-orchestrator', 'flow'],
  ['decision-orchestrator', 'interrupt-manager', 'branch'],
  ['decision-orchestrator', 'user', 'flow'],
  ['user', 'learning-engine', 'flow'],
  ['learning-engine', 'memory-manager', 'branch'],
  ['memory-manager', 'decision-orchestrator', 'feedback'],
]

/** Restrained status tints. The word always travels with the colour. */
const STATUS_TINT: Record<string, string> = {
  verified: 'var(--sai-sem-confirmed)',
  partial: 'var(--sai-sem-attention)',
  'exists-unverified': 'var(--sai-sem-attention)',
  prototype: 'var(--sai-sem-knowledge)',
  planned: 'var(--sai-text-secondary)',
  'not-implemented': 'var(--sai-text-secondary)',
}

function statusTint(status?: string): string {
  return STATUS_TINT[String(status || '').toLowerCase()] || 'var(--sai-text-secondary)'
}

const NODE_W = 146

export function ArchitectureGraph({
  bundle,
  mode,
}: {
  bundle: DocsBundle
  mode: 'spec' | 'live'
}) {
  const [selected, setSelected] = useState<string | null>('world-state')

  const positions = useMemo(() => {
    const map = new Map<string, { x: number; y: number }>()
    for (const stage of STAGES) {
      // Centre each stage vertically so the flow reads along one spine.
      const span = (stage.members.length - 1) * 92
      stage.members.forEach((id, i) => {
        map.set(id, { x: stage.x, y: 108 - span / 2 + i * 92 })
      })
    }
    return map
  }, [])

  const { nodes, edges } = useMemo(() => {
    const ns: Node[] = []

    // Stage captions, as unselectable nodes: they name the loop in place
    // instead of forcing the reader to cross-reference a legend.
    for (const stage of STAGES) {
      ns.push({
        id: `stage-${stage.key}`,
        position: { x: stage.x, y: -10 },
        selectable: false,
        draggable: false,
        data: { label: STAGE_LABEL[stage.key] },
        className: 'docs-arch__stage',
        style: { width: NODE_W },
      })
    }

    for (const [id, pos] of positions) {
      const sys = bundle.state.systems[id]
      const status =
        mode === 'live' ? sys?.status ?? (id === 'user' ? 'verified' : 'planned') : 'verified'
      ns.push({
        id,
        position: pos,
        draggable: false,
        sourcePosition: Position.Right,
        targetPosition: Position.Left,
        data: {
          // A ReactNode label keeps name and status on separate lines. The
          // old template string joined them with \n, which HTML collapses —
          // hence the unreadable "Perception partial".
          label: (
            <span className="docs-archnode">
              <span className="docs-archnode__name">{LABELS[id] ?? id}</span>
              {mode === 'live' && status && (
                <span className="docs-archnode__status">
                  <span
                    className="docs-archnode__dot"
                    style={{ background: statusTint(status) }}
                    aria-hidden
                  />
                  {status}
                </span>
              )}
            </span>
          ),
        },
        className: `docs-archnode-shell${selected === id ? ' is-selected' : ''}`,
        style: {
          width: NODE_W,
          opacity: 1,
          borderLeftColor: statusTint(status),
        },
      })
    }

    const es: Edge[] = LINKS.map(([source, target, kind]) => {
      const active = selected === source || selected === target
      const feedback = kind === 'feedback'
      return {
        id: `e-${source}-${target}`,
        source,
        target,
        // The return path runs right-to-left across three stages. With the
        // handles now on the sides, smoothstep routes it as a clean channel
        // under the spine instead of a diagonal through the middle.
        type: feedback ? 'smoothstep' : 'default',
        pathOptions: feedback ? { borderRadius: 14, offset: 26 } : undefined,
        zIndex: feedback ? 0 : 1,
        style: {
          stroke: active
            ? 'var(--sai-sem-cognition-soft)'
            : feedback
              ? 'var(--sai-sem-attention)'
              : 'var(--sai-hairline-strong)',
          strokeWidth: active ? 1.6 : 1,
          strokeDasharray: feedback ? '5 4' : undefined,
        },
        markerEnd: {
          type: MarkerType.ArrowClosed,
          width: 13,
          height: 13,
          color: active ? 'var(--sai-sem-cognition-soft)' : 'var(--sai-text-secondary)',
        },
      }
    })

    return { nodes: ns, edges: es }
  }, [bundle, mode, selected, positions])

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
            nodes={nodes}
            edges={edges}
            fitView
            fitViewOptions={{ padding: 0.08 }}
            nodesDraggable={false}
            nodesConnectable={false}
            proOptions={{ hideAttribution: true }}
            onNodeClick={(_, n) => {
              if (!n.id.startsWith('stage-')) setSelected(n.id)
            }}
            onPaneClick={() => setSelected(null)}
            minZoom={0.55}
            maxZoom={1.3}
          >
            <Background gap={26} size={1} color="rgba(227,232,235,0.035)" />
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
