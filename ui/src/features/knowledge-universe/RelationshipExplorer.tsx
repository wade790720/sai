import { memo, useCallback, useMemo, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowRight, ExternalLink, Focus, Network, X } from 'lucide-react'
import {
  Background, Controls, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider,
  type Node, type NodeProps, type Edge, type NodeChange, type EdgeChange,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import type { BundleClaim, BundleRelation, BundleSource, KnowledgeExportPayload } from './adapter/types'
import {
  claimsForConcept, conceptsForSource, evidenceForClaim, neighborhood, scopeEntityKey, searchConcepts,
  type ExplorerIssue, type RelationshipBundle, type RelationshipConcept,
} from './adapter/relationshipExplorer'
import { relationshipDemoBundle, relationshipDemoDocuments, relationshipDemoLabels } from './adapter/relationshipDemo'
import { displayKnowledgeName } from '../../i18n/knowledgeDisplay'
import { useViewportMode } from './useViewportMode'
import './relationship-explorer.css'

type Selection = { kind: 'concept' | 'relation' | 'claim' | 'evidence' | 'source'; id: string }
type Overlay = ReturnType<typeof relationshipDemoLabels>
type Documents = ReturnType<typeof relationshipDemoDocuments>
type GraphNode = Node<{ label: string; recordId: string; proposed: boolean; proposedLabel: string }, 'knowledge'>

const KnowledgeNode = memo(function KnowledgeNode({ data, selected }: NodeProps<GraphNode>) {
  return (
    <div className={`kre-node nopan ${selected ? 'is-selected' : ''}`}>
      <Handle type="target" position={Position.Left} isConnectable={false} aria-hidden />
      <strong>{data.label}</strong>
      {data.proposed && <span>{data.proposedLabel}</span>}
      <Handle type="source" position={Position.Right} isConnectable={false} aria-hidden />
    </div>
  )
})
const NODE_TYPES = { knowledge: KnowledgeNode }

function isProposed(concept: RelationshipConcept) {
  return concept.metadata?.candidate === true || ['CANDIDATE', 'PROPOSED', 'PROVISIONAL', 'REJECTED', 'OBSERVED', 'UNCONFIRMED'].includes(String(concept.status || '').toUpperCase())
}
function safeWebLink(uri?: string | null): string | null {
  if (!uri) return null
  try {
    const url = new URL(uri)
    return ['https:', 'http:'].includes(url.protocol) && Boolean(url.hostname) && !url.username && !url.password ? url.href : null
  } catch { return null }
}

/** A read-only neighborhood over ONE loaded bundle. No fetch, model, store or
 * authoring operation exists here; the MOCK dataset is selected independently. */
export function RelationshipExplorer({ payload, conceptId, initialMode = 'bundle', onModeChange, onDatasetReady, onExit }: {
  payload: KnowledgeExportPayload
  conceptId: string
  initialMode?: 'bundle' | 'demo'
  onModeChange: (mode: 'bundle' | 'demo') => void
  onDatasetReady: (select: HTMLSelectElement | null) => void
  onExit: () => void
}) {
  const { t, i18n } = useTranslation('knowledge')
  const locale = i18n.language.startsWith('en') ? 'en' : 'zh-TW'
  const mode = initialMode
  const defaultId = mode === 'demo' ? 'concept.mock.scarcity' : conceptId
  const [focusId, setFocusId] = useState(initialMode === 'demo' ? 'concept.mock.scarcity' : conceptId)
  const [selection, setSelection] = useState<Selection>({ kind: 'concept', id: initialMode === 'demo' ? 'concept.mock.scarcity' : conceptId })
  const [hops, setHops] = useState<1 | 2>(1)
  const [query, setQuery] = useState('')
  const [domain, setDomain] = useState('')
  const [sourceId, setSourceId] = useState('')
  const [showGraph, setShowGraph] = useState(false)
  const mobile = useViewportMode() === 'mobile'
  const bundle: RelationshipBundle = mode === 'demo' ? relationshipDemoBundle : payload.bundle
  const labels: Overlay = useMemo(() => mode === 'demo' ? relationshipDemoLabels(locale) : Object.fromEntries(bundle.concepts.map((concept) => [concept.id, {
    name: displayKnowledgeName(concept.id, concept.canonical_name, t),
    // Existing bilingual display names remain a presentation overlay. Search
    // never writes translated names or aliases into canonical Knowledge.
    aliases: ['en', 'zh-TW'].map((language) => displayKnowledgeName(concept.id, concept.canonical_name, i18n.getFixedT(language, 'knowledgeEntities'))),
  }])), [mode, locale, bundle, t, i18n])
  const documents: Documents = useMemo(() => mode === 'demo' ? relationshipDemoDocuments(locale) : {}, [mode, locale])
  const domains = useMemo(() => [...new Set(bundle.concepts.flatMap((concept) => concept.domains || []))].sort(), [bundle])
  const view = useMemo(() => neighborhood(bundle, focusId, { hops, domainId: domain || undefined, sourceId: sourceId || undefined, query, limit: 12, labels }), [bundle, focusId, hops, domain, sourceId, query, labels])
  const matches = useMemo(() => query.trim() ? searchConcepts(bundle, query, labels).slice(0, 8) : [], [bundle, query, labels])
  const sourceConcepts = useMemo(() => sourceId ? conceptsForSource(bundle, sourceId) : [], [bundle, sourceId])
  const name = useCallback((id: string) => {
    const concept = bundle.concepts.find((record) => record.id === id)
    const source = bundle.sources.find((record) => record.id === id)
    return labels[id]?.name || labels[id]?.title || displayKnowledgeName(id, concept?.canonical_name || source?.title || id, t)
  }, [bundle, labels, t])
  const select = useCallback((next: Selection) => setSelection((current) => current.kind === next.kind && current.id === next.id ? current : next), [])
  const focusConcept = (id: string) => { setFocusId(id); select({ kind: 'concept', id }); setQuery('') }
  const changeMode = (next: 'bundle' | 'demo') => {
    onModeChange(next)
  }
  const reset = () => { setFocusId(defaultId); select({ kind: 'concept', id: defaultId }); setHops(1); setQuery(''); setDomain(''); setSourceId('') }

  const graph = useMemo(() => {
    const related = view.concepts.filter((concept) => concept.id !== focusId).sort((a, b) => a.id.localeCompare(b.id))
    const positions = new Map<string, { x: number; y: number }>()
    positions.set(focusId, { x: 270, y: Math.max(0, Math.ceil(related.length / 2) - 1) * 48 })
    const columns = [0, 540]
    const columnCounts = [0, 0]
    for (const concept of related) {
      const incoming = view.relations.some((relation) => relation.source_ref === concept.id && relation.target_ref === focusId)
      const outgoing = view.relations.some((relation) => relation.source_ref === focusId && relation.target_ref === concept.id)
      const column = incoming && !outgoing ? 0 : 1
      positions.set(concept.id, { x: columns[column], y: columnCounts[column]++ * 96 })
    }
    const nodes: GraphNode[] = view.concepts.map((concept) => ({
      id: scopeEntityKey(bundle, concept.id), type: 'knowledge', position: positions.get(concept.id) || { x: 270, y: 0 },
      selected: selection.kind === 'concept' && selection.id === concept.id,
      draggable: false, connectable: false,
      ariaLabel: name(concept.id),
      data: { label: name(concept.id), recordId: concept.id, proposed: isProposed(concept), proposedLabel: t('explorer.proposed') },
    }))
    const edges: Edge<{ recordId: string }>[] = view.relations.map((relation) => ({
      id: scopeEntityKey(bundle, relation.id), source: scopeEntityKey(bundle, relation.source_ref), target: scopeEntityKey(bundle, relation.target_ref),
      data: { recordId: relation.id }, selected: selection.kind === 'relation' && selection.id === relation.id,
      label: t(`explorer.relationTypes.${relation.relation_type}`, { defaultValue: relation.relation_type }),
      ariaLabel: `${name(relation.source_ref)} ${t(`explorer.relationTypes.${relation.relation_type}`, { defaultValue: relation.relation_type })} ${name(relation.target_ref)}`,
      markerEnd: { type: MarkerType.ArrowClosed, color: '#b3c0ff' },
      style: { stroke: '#8fa5b4', strokeWidth: 1.4, strokeDasharray: ['WEAK', 'INFERRED', 'HYPOTHESIZED', 'UNKNOWN'].includes(String(relation.status || 'UNKNOWN')) ? '5 4' : undefined },
      labelStyle: { fill: '#d8e1e8', fontSize: 11 }, labelBgStyle: { fill: '#111820' }, labelBgPadding: [5, 4],
      interactionWidth: 28,
    }))
    return { nodes, edges }
  }, [view, bundle, focusId, selection, name, t])
  // Controlled ReactFlow requires selection change handlers for keyboard Enter.
  // All authoring, movement and measurement changes are deliberately ignored.
  const onGraphNodesChange = useCallback((changes: NodeChange<GraphNode>[]) => {
    const selected = changes.find((change) => change.type === 'select' && change.selected)
    if (!selected || selected.type !== 'select') return
    const node = graph.nodes.find((record) => record.id === selected.id)
    if (node) select({ kind: 'concept', id: node.data.recordId })
  }, [graph.nodes, select])
  const onGraphEdgesChange = useCallback((changes: EdgeChange<Edge<{ recordId: string }>>[]) => {
    const selected = changes.find((change) => change.type === 'select' && change.selected)
    if (!selected || selected.type !== 'select') return
    const edge = graph.edges.find((record) => record.id === selected.id)
    if (edge?.data) select({ kind: 'relation', id: edge.data.recordId })
  }, [graph.edges, select])
  const context: RecordContext = { bundle, labels, documents, name, selection, select, focusConcept }

  return (
    <section className="kre" data-testid="relationship-explorer" data-mode={mode} data-scope-id={bundle.scope?.id || ''} data-bundle-id={bundle.id}
      aria-label={t('explorer.title')}
      onKeyDown={(event) => { if (event.key === 'Escape' && !event.defaultPrevented && !event.nativeEvent.isComposing) { event.preventDefault(); event.stopPropagation(); onExit() } }}>
      <header className="kre-header">
        <div><h3>{t('explorer.title')}</h3><p>{t('explorer.intro')}</p></div>
        <button type="button" className="kre-close" onClick={onExit} aria-label={t('explorer.close')}><X size={18} /><span>{t('explorer.reading')}</span></button>
      </header>
      <div className="kre-dataset" data-testid="explorer-dataset">
        <label>{t('explorer.dataset')}<select ref={onDatasetReady} data-testid="explorer-mode" value={mode} onChange={(event) => changeMode(event.target.value as 'bundle' | 'demo')}>
          <option value="bundle">{t('explorer.examples')}</option><option value="demo">{t('explorer.mockDemo')}</option>
        </select></label>
        <p><strong>{mode === 'demo' ? 'MOCK' : t('prototypeData')}</strong> {t(mode === 'demo' ? 'explorer.mockBoundary' : 'explorer.exampleBoundary')}</p>
        <p className="kre-scope">{t('explorer.scope')} <code>{bundle.scope?.id || t('explorer.unavailable')}</code> · <code>{bundle.id}</code></p>
      </div>
      <div className="kre-tools">
        <label className="kre-search">{t('explorer.search')}<input data-testid="explorer-search" type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder={t('explorer.searchPlaceholder')} /></label>
        <label>{t('explorer.domain')}<select data-testid="explorer-domain" value={domain} onChange={(event) => setDomain(event.target.value)}><option value="">{t('explorer.allDomains')}</option>{domains.map((item) => <option key={item} value={item}>{mode === 'demo' && ['MOCK Marketing', 'MOCK Psychology'].includes(item) ? t(`explorer.demoDomains.${item === 'MOCK Marketing' ? 'marketing' : 'psychology'}`) : displayKnowledgeName(`domain.${item.toLowerCase()}`, item, t)}</option>)}</select></label>
        <label>{t('explorer.sourceFirst')}<select data-testid="explorer-source" value={sourceId} onChange={(event) => {
          const id = event.target.value; setSourceId(id)
          if (id) { select({ kind: 'source', id }); const associated = conceptsForSource(bundle, id); if (associated[0]) setFocusId(associated[0].id) }
        }}><option value="">{t('explorer.allSources')}</option>{bundle.sources.map((source) => <option key={source.id} value={source.id}>{name(source.id)}</option>)}</select></label>
        <label>{t('explorer.focus')}<select data-testid="explorer-focus" value={focusId} onChange={(event) => focusConcept(event.target.value)}>{bundle.concepts.map((concept) => <option key={concept.id} value={concept.id}>{name(concept.id)}</option>)}</select></label>
      </div>
      {query.trim() && <div className="kre-search-results" data-testid="explorer-search-results"><span>{t('explorer.searchResults')}</span>{matches.length ? matches.map((concept) => <button key={concept.id} type="button" data-testid="explorer-search-result" data-record-id={concept.id} onClick={() => focusConcept(concept.id)}>{name(concept.id)}<Focus size={14} aria-hidden /></button>) : <p>{t('explorer.noSearchResults')}</p>}</div>}
      <div className="kre-controls">
        <div role="group" aria-label={t('explorer.depth')}><button type="button" data-testid="explorer-hop-1" aria-pressed={hops === 1} onClick={() => setHops(1)}>{t('explorer.oneHop')}</button><button type="button" data-testid="explorer-hop-2" aria-pressed={hops === 2} onClick={() => setHops(2)}>{t('explorer.twoHops')}</button></div>
        <span>{t('explorer.shown', { count: view.concepts.length, total: view.totalConcepts })}</span>
        <button type="button" data-testid="explorer-reset" onClick={reset}>{t('explorer.reset')}</button>
        {mobile && <button type="button" data-testid="explorer-graph-toggle" aria-expanded={showGraph} onClick={() => setShowGraph((current) => !current)}><Network size={16} aria-hidden />{t(showGraph ? 'explorer.hideGraph' : 'explorer.showGraph')}</button>}
      </div>
      {view.truncated && <p className="kre-notice" role="status">{t('explorer.truncated', { count: view.hiddenConcepts })}</p>}
      {sourceId && <p className="kre-source-association" data-testid="explorer-source-association">{t('explorer.sourceAssociation', { count: sourceConcepts.length })} {t('explorer.associationBoundary')}</p>}
      <div className="kre-workspace">
        <div className="kre-neighborhood">
          {(!mobile || showGraph) && graph.nodes.length > 0 && <div className="kre-graph" data-testid="explorer-graph"><div className="kre-graph-viewport" data-testid="explorer-graph-viewport"><ReactFlowProvider><ReactFlow
            nodes={graph.nodes} edges={graph.edges} nodeTypes={NODE_TYPES} colorMode="dark" fitView fitViewOptions={{ padding: 0.2 }} minZoom={0.25} maxZoom={1.5}
            nodesDraggable={false} nodesConnectable={false} edgesReconnectable={false} deleteKeyCode={null} connectOnClick={false}
            nodesFocusable edgesFocusable elementsSelectable panOnDrag zoomOnScroll={false} zoomOnDoubleClick={false} autoPanOnNodeFocus
            proOptions={{ hideAttribution: true }} onNodesChange={onGraphNodesChange} onEdgesChange={onGraphEdgesChange}
            onNodeClick={(_, node) => select({ kind: 'concept', id: node.data.recordId })}
            onEdgeClick={(_, edge) => edge.data && select({ kind: 'relation', id: edge.data.recordId })}
            ariaLabelConfig={{ 'node.a11yDescription.default': t('explorer.nodeKeyboard'), 'node.a11yDescription.keyboardDisabled': t('explorer.nodeKeyboard'), 'edge.a11yDescription.default': t('explorer.edgeKeyboard'), 'controls.ariaLabel': t('explorer.graphControls'), 'controls.zoomIn.ariaLabel': t('explorer.zoomIn'), 'controls.zoomOut.ariaLabel': t('explorer.zoomOut'), 'controls.fitView.ariaLabel': t('explorer.fitGraph'), 'handle.ariaLabel': t('explorer.recordedConnection') }}>
            <Background color="#28343e" gap={28} size={1} /><Controls showInteractive={false} />
          </ReactFlow></ReactFlowProvider></div><p className="kre-graph-note">{t('explorer.graphBoundary')}</p></div>}
          <div className="kre-list" data-testid="explorer-list">
            <h4>{t('explorer.concepts')}</h4>
            {view.concepts.length ? <ul>{view.concepts.map((concept) => <li key={concept.id}>
              <button type="button" data-testid="explorer-concept" data-record-id={concept.id} aria-pressed={selection.kind === 'concept' && selection.id === concept.id} onClick={() => select({ kind: 'concept', id: concept.id })}><span>{name(concept.id)}{isProposed(concept) && <small>{t('explorer.proposed')}</small>}</span></button>
              <button type="button" className="kre-focus-button" aria-label={t('explorer.focusAria', { name: name(concept.id) })} onClick={() => focusConcept(concept.id)}><Focus size={17} aria-hidden /></button>
            </li>)}</ul> : <p className="kre-empty">{t(sourceId && !sourceConcepts.length ? 'explorer.noSourceConcepts' : 'explorer.noNeighbors')}</p>}
            <h4>{t('explorer.relations')}</h4>
            {view.relations.length ? <ul>{view.relations.map((relation) => <li key={relation.id}><button type="button" data-testid="explorer-relation" data-record-id={relation.id} aria-pressed={selection.kind === 'relation' && selection.id === relation.id} onClick={() => select({ kind: 'relation', id: relation.id })}><span>{name(relation.source_ref)} <ArrowRight size={13} aria-hidden /> {name(relation.target_ref)}<small>{t(`explorer.relationTypes.${relation.relation_type}`, { defaultValue: relation.relation_type })}</small></span></button></li>)}</ul> : <p className="kre-empty">{t('explorer.noRelations')}</p>}
          </div>
        </div>
        <aside className="kre-detail" data-testid="explorer-detail" aria-label={t('explorer.detail')} aria-live="polite">
          <RecordDetail {...context} />
        </aside>
      </div>
      <IssueList issues={view.issues} context={context} />
      <p className="kre-footer">{t('explorer.limitations')}</p>
    </section>
  )
}

type RecordContext = {
  bundle: RelationshipBundle; labels: Overlay; documents: Documents; name: (id: string) => string
  selection: Selection; select: (selection: Selection) => void; focusConcept: (id: string) => void
}
function Facts({ rows }: { rows: Array<[string, string | number | null | undefined]> }) {
  const { t } = useTranslation('knowledge')
  return <dl className="kre-facts">{rows.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value === null || value === undefined || value === '' ? t('explorer.unavailable') : value}</dd></div>)}</dl>
}
function RecordLink({ context, kind, id, children }: { context: RecordContext; kind: Selection['kind']; id: string; children: ReactNode }) {
  return <button type="button" className="kre-record-link" data-testid={`explorer-${kind === 'source' ? 'source-link' : kind}`} data-record-id={id} onClick={() => context.select({ kind, id })}>{children}<ArrowRight size={14} aria-hidden /></button>
}
function ContextFacts({ bundle, refs }: { bundle: RelationshipBundle; refs?: string[] }) {
  const { t } = useTranslation('knowledge')
  return <div className="kre-contexts"><h5>{t('explorer.recordedContexts')}</h5>{refs?.length ? refs.map((id) => {
    const record = bundle.contexts?.find((item) => item.id === id)
    return <div key={id}>{record ? <><Facts rows={[[t('explorer.contextLabel'), record.label || id], [t('explorer.contextDomain'), record.domain]]} /><p>{t('explorer.contextConditions')}</p>{record.conditions?.length ? <ul>{record.conditions.map((condition, index) => <li key={`${id}-${index}`}>{condition}</li>)}</ul> : <p className="kre-note">{t('explorer.noConditions')}</p>}</> : <p className="kre-notice">{t('explorer.missingContext')} <code>{id}</code></p>}</div>
  }) : <p className="kre-note">{t('explorer.noContexts')}</p>}</div>
}
function IssueList({ issues, context }: { issues: ExplorerIssue[]; context?: RecordContext }) {
  const { t } = useTranslation('knowledge')
  if (!issues.length) return null
  return <details className="kre-issues" data-testid="explorer-issues"><summary>{t('explorer.issues', { count: issues.length })}</summary><ul>{issues.map((issue, index) => {
    const kind: Selection['kind'] | null = !context ? null : context.bundle.relations.some((record) => record.id === issue.recordId) ? 'relation' : context.bundle.evidence.some((record) => record.id === issue.recordId) ? 'evidence' : context.bundle.concepts.some((record) => record.id === issue.recordId) ? 'concept' : context.bundle.claims.some((record) => record.id === issue.recordId) ? 'claim' : null
    return <li key={`${issue.code}-${issue.recordId}-${index}`}><p>{t(`explorer.issue.${issue.code}`, { defaultValue: t('explorer.issue.UNKNOWN') })}</p><code>{issue.recordId}{issue.ref ? ` / ${issue.ref}` : ''}</code>{kind && context && <RecordLink context={context} kind={kind} id={issue.recordId}>{t('explorer.inspectRecord')}</RecordLink>}</li>
  })}</ul></details>
}
function RecordDetail(context: RecordContext) {
  const { t } = useTranslation('knowledge')
  const { bundle, selection, labels, name } = context
  if (selection.kind === 'source') return <SourcePane context={context} source={bundle.sources.find((record) => record.id === selection.id) || null} />
  if (selection.kind === 'claim') {
    const claim = bundle.claims.find((record) => record.id === selection.id)
    return claim ? <ClaimPane context={context} claim={claim} /> : <p>{t('explorer.unavailable')}</p>
  }
  if (selection.kind === 'evidence') {
    const evidence = bundle.evidence.find((record) => record.id === selection.id)
    if (!evidence) return <p>{t('explorer.unavailable')}</p>
    const source = bundle.sources.find((record) => record.id === evidence.source_ref)
    return <><h4>{t('explorer.evidence')}</h4><p>{labels[evidence.id]?.summary || evidence.summary}</p><Facts rows={[[t('explorer.stanceLabel'), t(`explorer.stance.${evidence.stance}`, { defaultValue: t('explorer.unknownStance') })], [t('explorer.independence'), evidence.independence_group], [t('explorer.observed'), evidence.observed_at]]} />{(labels[evidence.id]?.notes || evidence.notes) && <p>{labels[evidence.id]?.notes || evidence.notes}</p>}{Boolean(evidence.context_refs?.length) && <ContextFacts bundle={bundle} refs={evidence.context_refs} />}{!source && <p className="kre-notice">{t('explorer.missingSource')}</p>}<RecordLink context={context} kind="claim" id={evidence.claim_ref}>{t('explorer.recordedClaim')}</RecordLink><RecordLink context={context} kind="source" id={evidence.source_ref}>{name(evidence.source_ref)}</RecordLink><p className="kre-note">{t('explorer.attributionBoundary')}</p><details className="kre-identity"><summary>{t('explorer.recordIdentity')}</summary><code>{evidence.id}</code></details></>
  }
  if (selection.kind === 'relation') {
    const relation = bundle.relations.find((record) => record.id === selection.id)
    return relation ? <RelationPane context={context} relation={relation} /> : <p>{t('explorer.unavailable')}</p>
  }
  const concept = bundle.concepts.find((record) => record.id === selection.id)
  if (!concept) return <p>{t('explorer.unavailable')}</p>
  const claims = claimsForConcept(bundle, concept.id)
  return <>
    <h4>{name(concept.id)}</h4>
    {isProposed(concept) && <p className="kre-notice" data-testid="explorer-candidate-boundary">{t('explorer.candidateBoundary')}</p>}
    {(labels[concept.id]?.description || concept.description) && <p>{labels[concept.id]?.description || concept.description}</p>}
    <button type="button" className="kre-record-link" onClick={() => context.focusConcept(concept.id)}><Focus size={16} aria-hidden />{t('explorer.focusNeighborhood')}</button>
    <h5>{t('explorer.claims')}</h5>
    {claims.length ? claims.map((claim) => <RecordLink context={context} key={claim.id} kind="claim" id={claim.id}>{labels[claim.id]?.statement || claim.statement}</RecordLink>) : <p className="kre-empty">{t('explorer.noClaims')}</p>}
    <h5>{t('explorer.sources')}</h5>
    {(concept.source_refs || []).length ? concept.source_refs!.map((id) => <RecordLink context={context} key={id} kind="source" id={id}>{name(id)}</RecordLink>) : <p className="kre-empty">{t('explorer.noSources')}</p>}
    <p className="kre-note">{t('explorer.associationBoundary')}</p>
    <details className="kre-identity"><summary>{t('explorer.recordIdentity')}</summary><code>{scopeEntityKey(bundle, concept.id)}</code></details>
  </>
}
function RelationPane({ context, relation }: { context: RecordContext; relation: BundleRelation }) {
  const { t } = useTranslation('knowledge')
  const claims = context.bundle.claims.filter((claim) => [claim.subject_ref, claim.object_ref].includes(relation.source_ref) && [claim.subject_ref, claim.object_ref].includes(relation.target_ref))
  const status = relation.status ? t(`explorer.status.${String(relation.status).toUpperCase()}`, { defaultValue: String(relation.status) }) : null
  return <>
    <h4>{context.name(relation.source_ref)} <ArrowRight size={15} aria-hidden /> {context.name(relation.target_ref)}</h4>
    <p>{t(`explorer.relationTypes.${relation.relation_type}`, { defaultValue: relation.relation_type })}</p>
    <Facts rows={[[t('explorer.recordedStatus'), status], [t('explorer.recordedStrength'), relation.strength], [t('explorer.recordedConfidence'), relation.confidence]]} />
    <p className="kre-note">{t('explorer.fieldsBoundary')}</p>
    <h5>{t('explorer.recordedExplanation')}</h5><p>{context.labels[relation.id]?.notes || relation.notes || t('explorer.noExplanation')}</p>
    <h5>{t('explorer.claimsMentioningEnds')}</h5>
    {claims.length ? claims.map((claim) => <RecordLink context={context} key={claim.id} kind="claim" id={claim.id}>{context.labels[claim.id]?.statement || claim.statement}</RecordLink>) : <p className="kre-empty">{t('explorer.noRelationClaims')}</p>}
    <h5>{t('explorer.provenanceRefs')}</h5>
    {(relation.provenance_refs || []).length ? relation.provenance_refs!.map((id) => <RecordLink context={context} key={id} kind="source" id={id}>{context.name(id)}</RecordLink>) : <p className="kre-empty">{t('explorer.noProvenance')}</p>}
    <details className="kre-identity"><summary>{t('explorer.recordIdentity')}</summary><code>{relation.id}</code></details>
  </>
}
function ClaimPane({ context, claim }: { context: RecordContext; claim: BundleClaim }) {
  const { t } = useTranslation('knowledge')
  const rows = evidenceForClaim(context.bundle, claim.id)
  const valid = rows.filter((row) => row.validProof)
  const issues = rows.flatMap((row) => row.issues)
  return <>
    <h4>{t('explorer.claim')}</h4><p className="kre-statement">{context.labels[claim.id]?.statement || claim.statement}</p>
    <Facts rows={[[t('explorer.recordedStatus'), claim.status ? t(`explorer.status.${String(claim.status).toUpperCase()}`, { defaultValue: String(claim.status) }) : null]]} />
    <ContextFacts bundle={context.bundle} refs={claim.context_refs} />
    <p className="kre-note">{t('explorer.matchingAttributions', { count: valid.length })} {t('explorer.attributionBoundary')}</p>
    <IssueList issues={issues} context={context} />
    <h5>{t('explorer.evidence')}</h5>
    {rows.length ? rows.map((row) => <div className="kre-evidence-row" key={row.evidenceId} data-valid-attribution={row.validProof}>
      <p className="kre-stance">{row.evidence ? t(`explorer.stance.${row.evidence.stance}`, { defaultValue: t('explorer.unknownStance') }) : t('explorer.unavailable')}</p>
      {row.evidence ? <RecordLink context={context} kind="evidence" id={row.evidence.id}>{context.labels[row.evidence.id]?.summary || row.evidence.summary}</RecordLink> : <p>{t('explorer.missingEvidence')}</p>}
      <p>{row.validProof ? t('explorer.matchingAttribution') : t('explorer.excludedAttribution')}</p>
      {row.source ? <RecordLink context={context} kind="source" id={row.source.id}>{context.name(row.source.id)}</RecordLink> : <p className="kre-note">{t('explorer.missingSource')}</p>}
    </div>) : <p className="kre-empty">{t('explorer.noEvidence')}</p>}
    <details className="kre-identity"><summary>{t('explorer.recordIdentity')}</summary><code>{claim.id}</code></details>
  </>
}
function SourcePane({ context, source }: { context: RecordContext; source: BundleSource | null }) {
  const { t } = useTranslation('knowledge')
  if (!source) return <><h4>{t('explorer.sourceUnavailable')}</h4><p>{t('explorer.missingSource')}</p><code>{context.selection.id}</code></>
  const document = context.documents[source.id]
  const associated = conceptsForSource(context.bundle, source.id)
  const uri = safeWebLink(source.uri)
  const metadata = source.metadata || {}
  const authority = typeof metadata.authority === 'string' ? t(`explorer.authority.${metadata.authority}`, { defaultValue: metadata.authority }) : null
  return <>
    <h4>{context.name(source.id)}</h4>
    <Facts rows={[[t('explorer.sourceKind'), t(`explorer.sourceKinds.${source.source_kind}`, { defaultValue: source.source_kind || t('explorer.unavailable') })], [t('explorer.sourceAuthority'), authority], [t('explorer.citation'), source.citation], [t('explorer.locator'), document?.locator || context.labels[source.id]?.locator]]} />
    {(context.labels[source.id]?.notes || source.notes) && <p>{context.labels[source.id]?.notes || source.notes}</p>}
    {uri && <a className="kre-source-web" href={uri} target="_blank" rel="noopener noreferrer">{t('explorer.openSource')}<ExternalLink size={15} aria-hidden /></a>}
    <details className="kre-source-document" data-testid="explorer-source-document" open><summary>{t('explorer.originalMaterial')}</summary>{document?.available ? <><p className="kre-note">{t('explorer.syntheticDocument')}</p><div className="kre-document-text">{document.content}</div></> : <p>{t(source.source_kind === 'VIDEO' ? 'explorer.noTranscript' : 'explorer.noFullText')}</p>}</details>
    <h5>{t('explorer.associatedConcepts')}</h5>{associated.length ? associated.map((concept) => <RecordLink context={context} key={concept.id} kind="concept" id={concept.id}>{context.name(concept.id)}</RecordLink>) : <p className="kre-empty">{t('explorer.noSourceConcepts')}</p>}
    <p className="kre-note">{t('explorer.associationBoundary')}</p><details className="kre-identity"><summary>{t('explorer.recordIdentity')}</summary><code>{source.id}</code></details>
  </>
}
