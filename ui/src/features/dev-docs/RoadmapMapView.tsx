import { Background, Controls, ReactFlow, type Node, type NodeProps } from '@xyflow/react'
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
const nodeTypes = { layer: LayerNode }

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
  const counts = useMemo(() => roadmap.nodes.reduce<Record<string, number>>((acc, n) => ({ ...acc, [n.status]: (acc[n.status] ?? 0) + 1 }), {}), [roadmap])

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

/** What DevelopmentView's ticket list became (§3.3): the in-progress nodes, their tickets and branch. */
function InProgressTable({ nodes, onSelect }: { nodes: RoadmapNode[]; onSelect: (id: string) => void }) {
  const { t } = useTranslation('devDocs')
  return (
    <section className="rm-dev" aria-labelledby="rm-dev-title">
      <h2 id="rm-dev-title">{t('devTable')}</h2>
      {nodes.length === 0 ? <p className="docs-empty">{t('devEmpty')}</p> : (
        <div className="reader-table" tabIndex={0}>
          <table>
            <thead><tr><th>{t('devCols.node')}</th><th>{t('devCols.tickets')}</th><th>{t('devCols.branch')}</th></tr></thead>
            <tbody>
              {nodes.map((n) => (
                <tr key={n.id}>
                  <td><button type="button" className="rm-link" onClick={() => onSelect(n.id)}>{n.title}</button></td>
                  <td>{n.tickets?.length ? n.tickets.join(', ') : '—'}</td>
                  <td>{n.branch ? <code>{n.branch}</code> : '—'}</td>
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
      <p className={`rm-status is-${node.status}`}><i aria-hidden />{t(`status.${node.status}`)}</p>
      {line && <SourceActions source={{ source_path: ROADMAP, line }} />}
      <dl>
        {row(t('panel.layer'), node.layer)}
        {node.state_key && row(t('panel.stateKey'), <code>{node.state_key}</code>)}
        {row(t('panel.tickets'), node.tickets?.length ? node.tickets.join(', ') : '—')}
        {row(t('panel.decisions'), node.decisions?.length ? node.decisions.join(', ') : '—')}
        {row(t('panel.since'), node.since ?? '—')}
        {row(t('panel.dependsOn'), node.depends_on?.length ? ids(node.depends_on) : '—')}
        {row(t('panel.dependents'), dependents.length ? ids(dependents.map((n) => n.id)) : '—')}
      </dl>
    </aside>
  )
}
