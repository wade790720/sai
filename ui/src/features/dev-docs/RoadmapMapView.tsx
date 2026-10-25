import { Background, Controls, Handle, Position, ReactFlow, type Node, type NodeProps } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { useOutletContext } from 'react-router-dom'
import type { DocsBundle } from '../docs/types'
import { buildRoadmapMap, isRoadmapV2, type RoadmapDirection, type RoadmapFilter, type RoadmapNode, type RoadmapV2 } from './roadmapMap'
import { SourceActions } from './SourceActions'
import './devDocsLocales'
import './roadmap-map.css'

const ROADMAP = 'docs/source/ROADMAP.yaml'
const FILTERS: RoadmapFilter[] = ['shipped', 'all', 'future']

function LayerNode({ data }: NodeProps) {
  return <div className="rm-layer__label">{String(data.label)}</div>
}
/** A capability: its title, plus 「待驗收」 (built, not yet accepted by the Owner) and 「原型」 badges. */
function CapNode({ data, targetPosition = Position.Top, sourcePosition = Position.Bottom }: NodeProps) {
  const { t } = useTranslation('devDocs')
  return (
    <>
      <Handle type="target" position={targetPosition} isConnectable={false} />
      <span className="rm-node__title">{String(data.label)}</span>
      {data.acceptance === 'owner_pending' && <span className="rm-badge is-pending">{t('badge.pending')}</span>}
      {data.maturity === 'prototype' && <span className="rm-badge">{t('badge.prototype')}</span>}
      <Handle type="source" position={sourcePosition} isConnectable={false} />
    </>
  )
}
const nodeTypes = { layer: LayerNode, cap: CapNode }

/** A ticket id, linked when its Notion page is known. */
function Ticket({ ticket }: { ticket: NonNullable<RoadmapNode['tickets']>[number] }) {
  if (typeof ticket === 'string') return <span className="rm-ticket">{ticket}</span>
  return ticket.url ? <a className="rm-ticket" href={ticket.url} target="_blank" rel="noreferrer">{ticket.id}</a> : <span className="rm-ticket">{ticket.id}</span>
}
const ticketList = (list: RoadmapNode['tickets']) => (list?.length ? list.map((tk) => <Ticket key={typeof tk === 'string' ? tk : tk.id} ticket={tk} />) : '—')

/** The window decides the direction: layers left to right when wide, top to bottom otherwise. */
function useDirection(): RoadmapDirection {
  const wide = () => typeof window !== 'undefined' && window.innerWidth >= 1500
  const [direction, setDirection] = useState<RoadmapDirection>(wide() ? 'right' : 'down')
  useEffect(() => {
    const on = () => setDirection(wide() ? 'right' : 'down')
    window.addEventListener('resize', on)
    return () => window.removeEventListener('resize', on)
  }, [])
  return direction
}

/**
 * DEV-DOCS-PORTAL-001 P2: ROADMAP v2 as a read-only layered map. Colour is the
 * status (shipped green, in progress blue, planned yellow, future grey and
 * faded); nothing can be dragged or saved. A node opens a side panel.
 */
export function RoadmapMapView() {
  const bundle = useOutletContext<DocsBundle & { roadmap?: unknown }>()
  const { t } = useTranslation('devDocs')
  const roadmap = isRoadmapV2(bundle.roadmap) ? bundle.roadmap : null
  if (!roadmap) return <div className="docs-view"><h1 tabIndex={-1} data-reading-heading>{t('mapTitle')}</h1><p className="docs-empty">{t('mapMissing')}</p></div>
  return <RoadmapMap roadmap={roadmap} lines={bundle.sources?.[ROADMAP]?.headings ?? []} />
}

/** direction and size fix the layout and canvas (server render in tests); the page leaves both to the window. */
export function RoadmapMap({ roadmap, lines, direction: fixed, size }: { roadmap: RoadmapV2; lines: { title: string; line: number }[]; direction?: RoadmapDirection; size?: { width: number; height: number } }) {
  const { t } = useTranslation('devDocs')
  const auto = useDirection()
  const direction = fixed ?? auto
  const [filter, setFilter] = useState<RoadmapFilter>('all')
  const [selected, setSelected] = useState<string | null>(null)
  const { nodes, edges } = useMemo(() => buildRoadmapMap(roadmap, filter, direction), [roadmap, filter, direction])
  const byId = useMemo(() => new Map(roadmap.nodes.map((n) => [n.id, n])), [roadmap])
  const node = selected ? byId.get(selected) : undefined
  const counts = useMemo(() => roadmap.nodes.reduce<Record<string, number>>((acc, n) => ({ ...acc, [n.status]: (acc[n.status] ?? 0) + 1, pending: (acc.pending ?? 0) + (n.acceptance ? 1 : 0) }), {}), [roadmap])

  return (
    <div className="rm" data-testid="roadmap-map">
      <div className="rm-bar">
        <h1 tabIndex={-1} data-reading-heading>{t('mapTitle')}</h1>
        <div className="docs-toggle" role="group" aria-label={t('mapFilter')}>
          {FILTERS.map((f) => (
            <button key={f} type="button" aria-pressed={filter === f} className={filter === f ? 'is-active' : ''} onClick={() => setFilter(f)}>{t(`filter.${f}`)}</button>
          ))}
        </div>
        <ul className="rm-legend" aria-label={t('mapLegend')}>
          {(['shipped', 'in_progress', 'planned', 'future'] as const).map((s) => <li key={s} className={`is-${s}`}><i aria-hidden />{t(`status.${s}`)} {counts[s] ?? 0}</li>)}
          <li className="is-in_progress is-pending"><i aria-hidden />{t('badge.pending')} {counts.pending ?? 0}</li>
        </ul>
      </div>
      <div className="rm-body">
        <div className="rm-canvas">
          <ReactFlow
            key={`${filter}:${direction}`}
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            nodesDraggable={false}
            nodesConnectable={false}
            edgesFocusable={false}
            onNodeClick={(_, n: Node) => { if (byId.has(n.id)) setSelected(n.id) }}
            onPaneClick={() => setSelected(null)}
            fitView
            colorMode="dark"
            width={size?.width}
            height={size?.height}
            minZoom={0.15}
            proOptions={{ hideAttribution: true }}
          >
            <Background gap={24} size={1} color="rgba(255,255,255,0.05)" />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
        {node && <NodePanel node={node} line={lines.find((l) => l.title === node.id)?.line} byId={byId} onSelect={setSelected} />}
      </div>
      <InProgressTable nodes={roadmap.nodes.filter((n) => n.status === 'in_progress')} onSelect={setSelected} />
    </div>
  )
}

/** What DevelopmentView's ticket list became (§3.3): the in-progress nodes and their tickets (no branch data is stored). */
function InProgressTable({ nodes, onSelect }: { nodes: RoadmapNode[]; onSelect: (id: string) => void }) {
  const { t } = useTranslation('devDocs')
  return (
    <section className="rm-dev" aria-labelledby="rm-dev-title">
      <h2 id="rm-dev-title">{t('devTable')}</h2>
      {nodes.length === 0 ? <p className="docs-empty">{t('devEmpty')}</p> : (
        <div className="reader-table" tabIndex={0}>
          <table>
            <thead><tr><th>{t('devCols.node')}</th><th>{t('devCols.tickets')}</th></tr></thead>
            <tbody>
              {nodes.map((n) => (
                <tr key={n.id}>
                  <td><button type="button" className="rm-link" onClick={() => onSelect(n.id)}>{n.title}</button></td>
                  <td>{ticketList(n.tickets)}{n.acceptance && <span className="rm-badge is-pending">{t('badge.pending')}</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function NodePanel({ node, line, byId, onSelect }: { node: RoadmapNode; line?: number; byId: Map<string, RoadmapNode>; onSelect: (id: string) => void }) {
  const { t } = useTranslation('devDocs')
  const dependents = [...byId.values()].filter((n) => n.depends_on?.includes(node.id))
  const row = (label: string, value: ReactNode) => <><dt>{label}</dt><dd>{value}</dd></>
  const ids = (list: string[]) => list.map((id) => <button key={id} type="button" className="rm-link" onClick={() => onSelect(id)}>{byId.get(id)?.title ?? id}</button>)
  return (
    <aside className="rm-panel" aria-label={node.title}>
      <h2>{node.title}</h2>
      <p className={`rm-status is-${node.status}`}><i aria-hidden />{t(`status.${node.status}`)}{node.acceptance && <span className="rm-badge is-pending">{t('badge.pending')}</span>}{node.maturity && <span className="rm-badge">{t('badge.prototype')}</span>}</p>
      {line && <SourceActions source={{ source_path: ROADMAP, line }} />}
      <dl>
        {row(t('panel.layer'), node.layer)}
        {node.state_key && row(t('panel.stateKey'), [node.state_key].flat().map((k) => <code key={k} className="rm-key">{k}</code>))}
        {row(t('panel.tickets'), ticketList(node.tickets))}
        {row(t('panel.decisions'), node.decisions?.length ? node.decisions.join(', ') : '—')}
        {row(t('panel.since'), node.since ?? '—')}
        {node.evidence?.length ? row(t('panel.evidence'), node.evidence.map((e) => <span key={e} className="rm-evidence">{e}</span>)) : null}
        {row(t('panel.dependsOn'), node.depends_on?.length ? ids(node.depends_on) : '—')}
        {row(t('panel.dependents'), dependents.length ? ids(dependents.map((n) => n.id)) : '—')}
      </dl>
    </aside>
  )
}
