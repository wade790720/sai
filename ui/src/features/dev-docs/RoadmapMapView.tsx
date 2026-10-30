import { Background, Controls, Handle, Position, ReactFlow, type Node, type NodeProps } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { useMemo, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation, useOutletContext } from 'react-router-dom'
import { atlasSystems } from '../docs/atlasData'
import { atlasCapabilityHref } from '../docs/atlasModel'
import { useDocsHref } from '../docs/docsLinks'
import type { DocsBundle } from '../docs/types'
import { buildRoadmapMap, hasGoals, isRoadmapV2, primaryGoal, type RoadmapFilter, type RoadmapNode, type RoadmapV2 } from './roadmapMap'
import { SourceActions } from './SourceActions'
import './devDocsLocales'
import './roadmap-map.css'

const ROADMAP = 'docs/source/ROADMAP.yaml'
const FILTERS: RoadmapFilter[] = ['shipped', 'all', 'future']
const STATUSES = ['shipped', 'in_progress', 'planned', 'future'] as const
const isPending = (n: { acceptance?: unknown }) => n.acceptance === 'owner_pending' || n.acceptance === 'live_pending'

/** A goal column: the Owner's question at the top; the column body is the background of its nodes. */
function GoalNode({ data }: NodeProps) {
  return (
    <div className={`rm-goal__head${data.focus ? ' is-focus' : ''}`}>
      <strong>{String(data.title)}</strong>
      <span>{String(data.question)}</span>
    </div>
  )
}
/** A status row label down the left edge. */
function BandNode({ data }: NodeProps) {
  const { t } = useTranslation('devDocs')
  return <div className="rm-band__label">{t(`status.${data.status}`)}</div>
}
/** A capability: its title, plus 「待驗收」 / 「代驗」 (how it was accepted) and 「原型」 badges. */
function CapNode({ data, targetPosition = Position.Top, sourcePosition = Position.Bottom }: NodeProps) {
  const { t } = useTranslation('devDocs')
  return (
    <>
      <Handle type="target" position={targetPosition} isConnectable={false} />
      <span className="rm-node__title">{String(data.label)}</span>
      {isPending(data) && <span className="rm-badge is-pending">{t('badge.pending')}</span>}
      {data.acceptance === 'fable_verified' && <span className="rm-badge is-verified">{t('badge.verified')}</span>}
      {data.maturity === 'prototype' && <span className="rm-badge">{t('badge.prototype')}</span>}
      <Handle type="source" position={sourcePosition} isConnectable={false} />
    </>
  )
}
const nodeTypes = { goal: GoalNode, band: BandNode, cap: CapNode }

/** A ticket id, linked when its Notion page is known. */
function Ticket({ ticket }: { ticket: NonNullable<RoadmapNode['tickets']>[number] }) {
  if (typeof ticket === 'string') return <span className="rm-ticket">{ticket}</span>
  return ticket.url ? <a className="rm-ticket" href={ticket.url} target="_blank" rel="noreferrer">{ticket.id}</a> : <span className="rm-ticket">{ticket.id}</span>
}
const ticketList = (list: RoadmapNode['tickets']) => (list?.length ? list.map((tk) => <Ticket key={typeof tk === 'string' ? tk : tk.id} ticket={tk} />) : '—')

/**
 * ROADMAP v3 as a read-only goal × progress map. Columns are the Owner's goals,
 * rows are how far from today (future at the top, shipped at the bottom), colour
 * is the status. Arrows run from a foundation to what it paves the way for.
 * Selecting a node lights its whole chain and opens a side panel.
 */
export function RoadmapMapView() {
  const location = useLocation()
  const bundle = useOutletContext<DocsBundle & { roadmap?: unknown }>()
  const { t } = useTranslation('devDocs')
  const roadmap = isRoadmapV2(bundle.roadmap) ? bundle.roadmap : null
  if (!roadmap) return <div className="docs-view"><h1 tabIndex={-1} data-reading-heading>{t('mapTitle')}</h1><p className="docs-empty">{t('mapMissing')}</p></div>
  let focusId: string | undefined
  try { if (location.hash.startsWith('#capability-')) focusId = decodeURIComponent(location.hash.slice(12)) } catch { /* malformed external anchor */ }
  return <RoadmapMap key={focusId ?? 'overview'} roadmap={roadmap} lines={bundle.sources?.[ROADMAP]?.headings ?? []} focusId={focusId} />
}

/** size fixes the canvas (server render in tests); the page leaves it to the window. */
export function RoadmapMap({ roadmap, lines, size, focusId }: { roadmap: RoadmapV2; lines: { title: string; line: number }[]; size?: { width: number; height: number }; focusId?: string }) {
  const { t } = useTranslation('devDocs')
  const [filter, setFilter] = useState<RoadmapFilter>('all')
  const [selected, setSelected] = useState<string | null>(() => roadmap.nodes.some(n => n.id === focusId) ? focusId! : null)
  const [horizon, setHorizon] = useState<string | null>(null)
  const horizons = roadmap.horizons ?? []
  const { nodes, edges } = useMemo(() => buildRoadmapMap(roadmap, filter, selected, horizon), [roadmap, filter, selected, horizon])
  const byId = useMemo(() => new Map(roadmap.nodes.map((n) => [n.id, n])), [roadmap])
  const goals = useMemo(() => new Map((hasGoals(roadmap) ? roadmap.goals : []).map((g) => [g.id, g])), [roadmap])
  const horizonTitle = (id?: string) => horizons.find((h) => h.id === id)?.title ?? id ?? '—'
  const node = selected ? byId.get(selected) : undefined
  const counts = useMemo(() => roadmap.nodes.reduce<Record<string, number>>((acc, n) => ({
    ...acc,
    [n.status]: (acc[n.status] ?? 0) + 1,
    pending: (acc.pending ?? 0) + (isPending(n) ? 1 : 0),
    verified: (acc.verified ?? 0) + (n.acceptance === 'fable_verified' ? 1 : 0),
  }), {}), [roadmap])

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
          {STATUSES.map((s) => <li key={s} className={`is-${s}`}><i aria-hidden />{t(`status.${s}`)} {counts[s] ?? 0}</li>)}
          <li className="is-in_progress is-pending"><i aria-hidden />{t('badge.pending')} {counts.pending ?? 0}</li>
          <li className="is-shipped is-verified"><i aria-hidden />{t('badge.verified')} {counts.verified ?? 0}</li>
        </ul>
      </div>
      <p className="rm-lead">{t('mapLead')}</p>
      {horizons.length > 0 && (
        <div className="rm-horizons">
          <div className="docs-toggle" role="group" aria-label={t('mapHorizon')}>
            <button type="button" aria-pressed={horizon === null} className={horizon === null ? 'is-active' : ''} onClick={() => setHorizon(null)}>{t('horizonAll')}</button>
            {horizons.map((h) => (
              <button key={h.id} type="button" aria-pressed={horizon === h.id} className={horizon === h.id ? 'is-active' : ''} onClick={() => setHorizon(horizon === h.id ? null : h.id)} title={h.proves}>{h.title}</button>
            ))}
          </div>
          {horizon && <p className="rm-horizon__proves">{horizons.find((h) => h.id === horizon)?.proves}{horizons.find((h) => h.id === horizon)?.criterion ? ` ${t('horizonCriterion')}${horizons.find((h) => h.id === horizon)?.criterion}` : ''}</p>}
        </div>
      )}
      <NowStrip roadmap={roadmap} onSelect={setSelected} />
      <div className="rm-body">
        <div className="rm-canvas">
          <ReactFlow
            key={filter}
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
            minZoom={0.1}
            proOptions={{ hideAttribution: true }}
          >
            <Background gap={24} size={1} color="rgba(255,255,255,0.05)" />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
        {node && <NodePanel node={node} line={lines.find((l) => l.title === node.id)?.line} byId={byId} goalTitle={(id) => goals.get(id)?.title ?? id} horizonTitle={horizonTitle} onSelect={setSelected} />}
      </div>
      <InProgressTable nodes={roadmap.nodes.filter((n) => n.status === 'in_progress')} onSelect={setSelected} />
    </div>
  )
}

/** What is being solved right now: the in-progress nodes that name a problem, under the goal they serve. */
function NowStrip({ roadmap, onSelect }: { roadmap: RoadmapV2; onSelect: (id: string) => void }) {
  const { t } = useTranslation('devDocs')
  const working = roadmap.nodes.filter((n) => n.status === 'in_progress' && n.problem)
  const goals = hasGoals(roadmap) ? roadmap.goals : [{ id: '', title: '', question: '' }]
  if (working.length === 0) return null
  return (
    <section className="rm-now" aria-labelledby="rm-now-title">
      <h2 id="rm-now-title">{t('now')}</h2>
      <div className="rm-now__grid">
        {goals.map((g) => {
          const list = working.filter((n) => primaryGoal(n) === g.id)
          return list.length === 0 ? null : (
            <div key={g.id} className="rm-now__goal">
              <h3>{g.title}</h3>
              <ul>
                {list.map((n) => <li key={n.id}><button type="button" className="rm-link" onClick={() => onSelect(n.id)}>{n.title}</button><span>{n.problem}</span></li>)}
              </ul>
            </div>
          )
        })}
      </div>
    </section>
  )
}

/** The in-progress nodes, what each is solving, and their tickets (no branch data is stored). */
function InProgressTable({ nodes, onSelect }: { nodes: RoadmapNode[]; onSelect: (id: string) => void }) {
  const { t } = useTranslation('devDocs')
  return (
    <section className="rm-dev" aria-labelledby="rm-dev-title">
      <h2 id="rm-dev-title">{t('devTable')}</h2>
      {nodes.length === 0 ? <p className="docs-empty">{t('devEmpty')}</p> : (
        <div className="reader-table" tabIndex={0}>
          <table>
            <thead><tr><th>{t('devCols.node')}</th><th>{t('devCols.problem')}</th><th>{t('devCols.tickets')}</th></tr></thead>
            <tbody>
              {nodes.map((n) => (
                <tr key={n.id}>
                  <td><button type="button" className="rm-link" onClick={() => onSelect(n.id)}>{n.title}</button></td>
                  <td>{n.problem ?? '—'}</td>
                  <td>{ticketList(n.tickets)}{isPending(n) && <span className="rm-badge is-pending">{t('badge.pending')}</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function NodePanel({ node, line, byId, goalTitle, horizonTitle, onSelect }: { node: RoadmapNode; line?: number; byId: Map<string, RoadmapNode>; goalTitle: (id: string) => string; horizonTitle: (id?: string) => string; onSelect: (id: string) => void }) {
  const { t } = useTranslation('devDocs')
  const { i18n } = useTranslation()
  const docsHref = useDocsHref()
  const enables = [...byId.values()].filter((n) => n.depends_on?.includes(node.id))
  const row = (label: string, value: ReactNode) => <><dt>{label}</dt><dd>{value}</dd></>
  const ids = (list: string[]) => list.map((id) => <button key={id} type="button" className="rm-link" onClick={() => onSelect(id)}>{byId.get(id)?.title ?? id}</button>)
  return (
    <aside className="rm-panel" aria-label={node.title}>
      <h2>{node.title}</h2>
      {atlasSystems.some(s => s.capabilities.includes(node.id)) && <Link to={docsHref(atlasCapabilityHref(node.id))}>{i18n.resolvedLanguage?.startsWith('en') ? 'How this capability works · Atlas' : '這個能力如何運作 · Atlas'}</Link>}
      <p className={`rm-status is-${node.status}`}>
        <i aria-hidden />{t(`status.${node.status}`)}
        {isPending(node) && <span className="rm-badge is-pending">{t('badge.pending')}</span>}
        {node.acceptance === 'fable_verified' && <span className="rm-badge is-verified">{t('badge.verified')}</span>}
        {node.maturity && <span className="rm-badge">{t('badge.prototype')}</span>}
      </p>
      {line && <SourceActions source={{ source_path: ROADMAP, line }} />}
      {node.why && <p className="rm-why">{node.why}</p>}
      {node.problem && <p className="rm-problem"><strong>{t('panel.problem')}</strong>{node.problem}</p>}
      <dl>
        {node.horizon && row(t('panel.horizon'), horizonTitle(node.horizon))}
        {node.serves?.length ? row(t('panel.serves'), node.serves.map((g) => <span key={g} className="rm-serve">{goalTitle(g)}</span>)) : null}
        {node.acceptance && row(t('panel.acceptance'), <>{t(`acceptanceLabel.${node.acceptance}`)}{node.accepted_on && ` · ${node.accepted_on}`}{node.acceptance_note && <span className="rm-note">{node.acceptance_note}</span>}</>)}
        {row(t('panel.dependsOn'), node.depends_on?.length ? ids(node.depends_on) : '—')}
        {row(t('panel.dependents'), enables.length ? ids(enables.map((n) => n.id)) : '—')}
        {row(t('panel.tickets'), ticketList(node.tickets))}
        {row(t('panel.decisions'), node.decisions?.length ? node.decisions.join(', ') : '—')}
        {row(t('panel.since'), node.since ?? '—')}
        {row(t('panel.layer'), node.layer)}
        {node.state_key && row(t('panel.stateKey'), [node.state_key].flat().map((k) => <code key={k} className="rm-key">{k}</code>))}
        {node.evidence?.length ? row(t('panel.evidence'), node.evidence.map((e) => <span key={e} className="rm-evidence">{e}</span>)) : null}
      </dl>
    </aside>
  )
}
