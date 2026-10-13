import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { Network } from 'lucide-react'
import knowledgePayload from '../../generated/knowledge.bundle.json'
import {
  buildScene,
  enterGalaxy,
  enterSelection,
  findNode,
  goBack,
  initialNav,
  validateLayoutAgainstBundle,
} from './adapter/buildScene'
import { canEnterId } from './adapter/epistemics'
import { mergeRuntimeNodes } from './adapter/mergeRuntime'
import type { KnowledgeExportPayload, KnowledgeNavState } from './adapter/types'
import { usePersonalUniverse } from './usePersonalUniverse'
import { ConceptOrientation } from './ConceptOrientation'
import { ConceptWorkspace } from './ConceptWorkspace'
import { KnowledgeBreadcrumb } from './KnowledgeBreadcrumb'
import { KnowledgeInspector } from './KnowledgeInspector'
import { KnowledgeLegend } from './KnowledgeLegend'
import { openGlobalSearch } from '../search/openGlobalSearch'
import { PersonalUniversePanel } from './PersonalUniversePanel'
import { SceneObjectNav } from './SceneObjectNav'
import { KnowledgeCanvas } from './scene/KnowledgeCanvas'
import { useViewportMode } from './useViewportMode'
import { displayKnowledgeName } from '../../i18n/knowledgeDisplay'
import './knowledge-universe.css'
import { SphereNetworkView } from './SphereNetworkView'

const payload = knowledgePayload as KnowledgeExportPayload

function isTextEditingTarget(el: EventTarget | null): boolean {
  if (!(el instanceof HTMLElement)) return false
  const tag = el.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true
  if (el.isContentEditable) return true
  return Boolean(el.closest('[contenteditable="true"]'))
}

/**
 * Knowledge Observatory shell (K-003).
 *
 * The hierarchy is spatial at the top and structured at the bottom:
 *
 *   Universe  3D dominant — which domains exist
 *   Galaxy    3D, but readability outranks spectacle — which concepts matter
 *   Concept   no canvas at all — what Sai understands, as a reading task
 *   Claim     structured reasoning inside the concept workspace
 *   Evidence  progressive inspection inside a claim
 *
 * The canvas is deliberately unmounted at Concept level rather than hidden:
 * depth is where 3D stops earning its place, and an idle WebGL context
 * behind a reading view is pure cost.
 */
export function KnowledgeUniverseApp() {
  const { t } = useTranslation(['knowledge', 'common'])
  const location = useLocation()
  const navigate = useNavigate()
  const [nav, setNav] = useState<KnowledgeNavState>(initialNav)
  const [chromeOpen, setChromeOpen] = useState(false)
  const [inspectorExpanded, setInspectorExpanded] = useState(false)
  const railRef = useRef<HTMLElement>(null)
  const inspectorAnchorRef = useRef<HTMLDivElement>(null)
  const worldPanelRef = useRef<HTMLDetailsElement>(null)
  const reviewReturnRef = useRef<KnowledgeNavState | null>(null)
  const reviewFocusRequested = useRef(false)
  // WORLD-UI-001: the Personal World panel can fold away so the 3D board
  // gets the full height. Default open; the choice is a per-viewer
  // convenience, so localStorage (guarded) is enough.
  const [worldPanelOpen, setWorldPanelOpen] = useState(() => {
    try {
      return localStorage.getItem('sai.knowledge.worldPanel') !== 'closed'
    } catch {
      return true
    }
  })
  const toggleWorldPanel = (open: boolean) => {
    setWorldPanelOpen(open)
    try {
      localStorage.setItem('sai.knowledge.worldPanel', open ? 'open' : 'closed')
    } catch {
      /* storage unavailable: the toggle still works for this visit */
    }
  }
  const viewport = useViewportMode()
  const layoutErrors = useMemo(() => validateLayoutAgainstBundle(payload), [])
  const personalUniverse = usePersonalUniverse()
  const query = new URLSearchParams(location.search)
  const requestedConcept = query.get('concept')
  const requestedCandidate = query.get('candidate')
  const baseScene = useMemo(() => buildScene(payload, nav), [nav])
  // LIVING-003-LIVE-002B: confirmed runtime Knowledge folded onto the static
  // scene — Universe level only (see mergeRuntime.ts for why), and it never
  // needs a rebuild: the next `/v1/universe` read is enough. WORLD-001C adds
  // the Personal World graph (Domain Candidates + placements) to the same
  // merge step — `graph` is null whenever world.enabled is off, which
  // mergeRuntimeNodes already treats as "nothing to add."
  const scene = useMemo(
    () => mergeRuntimeNodes(baseScene, nav, personalUniverse.view, payload, personalUniverse.graph),
    [baseScene, nav, personalUniverse.view, personalUniverse.graph],
  )
  const selected = findNode(scene, nav.selectedId)
  const atConcept = nav.level === 'concept' && Boolean(nav.conceptId)
  const mobile = viewport === 'mobile'
  const canGoBack = nav.level !== 'universe'

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || (e.target instanceof HTMLElement && e.target.closest('[role="dialog"]')) || isTextEditingTarget(e.target)) return
      if (e.key === 'Escape' || e.key === 'Backspace') {
        e.preventDefault()
        setNav((n) => goBack(n))
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const openConcept = useCallback((conceptId: string) => {
    const lc = payload.layout.concepts.find((c) => c.knowledge_ref === conceptId)
    setNav({
      level: 'concept',
      domainId: lc?.cluster ?? null,
      conceptId,
      selectedId: conceptId,
    })
  }, [])

  useEffect(() => {
    if (requestedConcept && payload.bundle.concepts.some((concept) => concept.id === requestedConcept)) openConcept(requestedConcept)
    if (requestedCandidate) {
      setNav(initialNav())
      setWorldPanelOpen(true)
    }
  }, [requestedConcept, requestedCandidate, openConcept])

  // The existing review card selects its record in an effect. Readiness
  // therefore comes from that card's actual DOM commit, not a guessed frame.
  const onFocusedCandidateReady = useCallback((candidateId: string, closeButton: HTMLButtonElement) => {
    if (candidateId !== requestedCandidate || !reviewFocusRequested.current) return
    closeButton.closest('.sai-pu__inspector')?.scrollIntoView({ block: 'nearest', behavior: 'auto' })
    closeButton.focus({ preventScroll: true })
    reviewFocusRequested.current = false
  }, [requestedCandidate])

  function onSelect(id: string) {
    setNav((n) => ({ ...n, selectedId: id }))
    setInspectorExpanded(!mobile)
    // Reveal the selected strip even when a long mobile object list was
    // scrolled to its last item. Selection never moves keyboard focus.
    window.requestAnimationFrame(() => {
      if (mobile) inspectorAnchorRef.current?.scrollIntoView({ block: 'nearest', behavior: 'auto' })
      else if (railRef.current) railRef.current.scrollTop = 0
    })
  }

  function onReviewCandidate(candidateId: string) {
    reviewReturnRef.current = { ...nav }
    reviewFocusRequested.current = true
    setWorldPanelOpen(true)
    navigate(`/knowledge?candidate=${encodeURIComponent(candidateId)}`)
    window.requestAnimationFrame(() => worldPanelRef.current?.scrollIntoView({ block: 'nearest', behavior: 'auto' }))
  }

  function onDismissFocusedCandidate() {
    const returning = reviewReturnRef.current
    reviewReturnRef.current = null
    reviewFocusRequested.current = false
    if (returning) {
      setNav(returning)
      setInspectorExpanded(true)
    }
    navigate('/knowledge', { replace: true })
    if (returning) {
      window.requestAnimationFrame(() => {
        inspectorAnchorRef.current?.scrollIntoView({ block: 'nearest', behavior: 'auto' })
        inspectorAnchorRef.current?.querySelector<HTMLButtonElement>('[data-testid="inspector-review"]')?.focus({ preventScroll: true })
      })
    }
  }

  function onEnter(id?: string) {
    setNav((n) => {
      const withSel = id ? { ...n, selectedId: id } : n
      if (withSel.selectedId?.startsWith('concept.') && !withSel.domainId) {
        const lc = payload.layout.concepts.find((c) => c.knowledge_ref === withSel.selectedId)
        if (lc) {
          return {
            level: 'concept',
            domainId: lc.cluster,
            conceptId: withSel.selectedId,
            selectedId: withSel.selectedId,
          }
        }
      }
      return enterSelection(withSel)
    })
  }

  function onJump(level: KnowledgeNavState['level'] | 'root', id?: string) {
    if (level === 'root' || level === 'universe') {
      setNav(initialNav())
      return
    }
    if (level === 'galaxy' && id) {
      setNav(enterGalaxy(id))
      return
    }
    if (level === 'concept' && id) openConcept(id)
  }

  const onBack = () => setNav((n) => goBack(n))

  // Same rule enterSelection moves by — runtime Domains / Knowledge have no
  // interior yet, so they never get an "enter" affordance that does nothing.
  const canEnter = Boolean(selected) && canEnterId(nav, nav.selectedId)
  const canEnterNode = (id: string) => canEnterId(nav, id)

  const sceneTitle =
    nav.level === 'universe'
      ? t('title')
      : displayKnowledgeName(
          (nav.level === 'galaxy' ? nav.domainId : nav.conceptId) || '',
          scene.title,
          t,
        )

  // SAI-UX-006 changes the spatial presentation only. Original Concept reader,
  // candidate review route and its exact governance handoff remain available.
  if (!atConcept && !requestedCandidate && query.get('view') !== 'legacy') {
    return <SphereNetworkView
      scene={scene} nav={nav} selectedId={nav.selectedId}
      onSelect={onSelect} onClear={() => setNav(n => ({ ...n, selectedId: null }))}
      onEnter={onEnter} onBack={onBack} onRoot={() => setNav(initialNav())}
      canEnterNode={canEnterNode}
      detail={node => <KnowledgeInspector node={node} placementMethod={scene.placementMethod}
        canEnter={false} onEnter={() => {}} expanded={inspectorExpanded} onExpandedChange={setInspectorExpanded}
        onReviewCandidate={onReviewCandidate} runtimeDomain={personalUniverse.graph?.domains.find(d => d.id === node.id)} />}
      governance={<PersonalUniversePanel {...personalUniverse} focusCandidateId={requestedCandidate}
        onDismissFocus={onDismissFocusedCandidate} onFocusedCandidateReady={onFocusedCandidateReady} />}
    />
  }

  return (
    <div className={`ku-shell ku-shell--${nav.level} ku-shell--${viewport}`}>
      <header className="ku-header">
        <div className="ku-header__main">
          <KnowledgeBreadcrumb nav={nav} onJump={onJump} />
          {/* At Concept depth the breadcrumb already names the concept and the
              hero states it properly — a second h1 here was duplicate chrome. */}
          {!atConcept && <h1>{sceneTitle}</h1>}
          <p className="ku-dataset-notice" data-testid="knowledge-dataset-notice">{t('dataset.prototypeNotice')}</p>
        </div>

        {/* Secondary chrome recedes: search stays quiet, provenance/legend
            detail lives behind one disclosure instead of five chips. */}
        <div className="ku-header__meta">
          <Link className="ku-explorer-entry" data-testid="explorer-demo-entry" to="/knowledge?concept=concept.scarcity&explorer=demo"><Network size={16} aria-hidden />{t('explorer.demoEntry')}</Link>
          <button type="button" className="ku-search__input" onClick={openGlobalSearch} title={t('common:search.title')}>
            ⌕ {t('common:search.title')} <kbd>Ctrl/⌘ K</kbd>
          </button>
          <button
            type="button"
            className="ku-chrome-toggle"
            onClick={() => setChromeOpen((v) => !v)}
            aria-expanded={chromeOpen}
            title={t('visualSemantics')}
          >
            {t('viewOptions')}
          </button>
        </div>
      </header>

      {chromeOpen && (
        <div className="ku-chrome">
          <KnowledgeLegend />
          <p className="ku-muted">
            {t('subtitle')} · {scene.placementMethod} ·{' '}
            <Link to="/map">{t('common:nav.architectureZoom')}</Link>
          </p>
        </div>
      )}

      {layoutErrors.length > 0 && (
        <div className="ku-error" role="alert">
          {t('layoutFailed', { errors: layoutErrors.join('; ') })}
        </div>
      )}

      {/* LIVING-003. The 3D scene is built from a bundle generated at build
          time, so it cannot show what Sai learned five minutes ago. This reads
          the runtime — the same Personal Universe, the part of it that moves. */}
      {!atConcept && (
        <details
          ref={worldPanelRef}
          className="ku-world-panel"
          open={worldPanelOpen}
          onToggle={(e) => toggleWorldPanel(e.currentTarget.open)}
        >
          <summary>{worldPanelOpen ? t('worldPanelCollapse') : t('worldPanelExpand')}</summary>
          <PersonalUniversePanel {...personalUniverse} focusCandidateId={requestedCandidate} onDismissFocus={onDismissFocusedCandidate} onFocusedCandidateReady={onFocusedCandidateReady} />
        </details>
      )}

      {atConcept && nav.conceptId ? (
        /* Depth = structure. No canvas here by design. */
        <main className="ku-body ku-body--reading">
          <div className={`ku-reading ${['bundle', 'demo'].includes(query.get('explorer') || '') ? 'ku-reading--exploring' : ''}`}>
            <ConceptWorkspace payload={payload} conceptId={nav.conceptId} />
            {!['bundle', 'demo'].includes(query.get('explorer') || '') && <ConceptOrientation
              payload={payload}
              conceptId={nav.conceptId}
              domainId={nav.domainId}
              onJumpDomain={(id) => setNav(enterGalaxy(id))}
            />}
          </div>
        </main>
      ) : (
        <main className={`ku-body ${mobile ? 'ku-body--mobile' : ''}`}>
          {/* Spatial layers. On mobile the canvas is optional and the DOM
              list leads, so knowledge is never locked behind WebGL. */}
          {mobile ? (
            <details className="ku-mobile-preview">
              <summary>{t('spatialPreview')}</summary>
              <div className="ku-stage ku-stage--compact">
                <KnowledgeCanvas
                  scene={scene}
                  selectedId={nav.selectedId}
                  onSelect={onSelect}
                  onEnter={(id) => onEnter(id)}
                  onClear={() => setNav((n) => ({ ...n, selectedId: null }))}
                  canEnter={canEnterNode}
                  updating={personalUniverse.busy}
                  compact
                />
              </div>
            </details>
          ) : (
            <div className="ku-stage">
              <KnowledgeCanvas
                scene={scene}
                selectedId={nav.selectedId}
                onSelect={onSelect}
                onEnter={(id) => onEnter(id)}
                onClear={() => setNav((n) => ({ ...n, selectedId: null }))}
                canEnter={canEnterNode}
                updating={personalUniverse.busy}
              />
            </div>
          )}

          <aside ref={railRef} className="ku-rail">
            <div ref={inspectorAnchorRef} className="ku-selection-slot">
              <KnowledgeInspector
                node={selected || null}
                placementMethod={scene.placementMethod}
                canEnter={canEnter}
                onEnter={() => onEnter()}
                expanded={inspectorExpanded}
                onExpandedChange={setInspectorExpanded}
                onReviewCandidate={onReviewCandidate}
                runtimeDomain={personalUniverse.graph?.domains.find((domain) => domain.id === selected?.id)}
              />
            </div>
            <p className="ku-selection-announcement" role="status" aria-live="polite">
              {selected ? t('inspector.selected', { name: displayKnowledgeName(selected.id, selected.label, t) }) : ''}
            </p>
            <SceneObjectNav
              scene={scene}
              selectedId={nav.selectedId}
              canEnterSelected={canEnter}
              onSelect={onSelect}
              onEnter={onEnter}
              onBack={onBack}
              canGoBack={canGoBack}
            />
          </aside>
        </main>
      )}
    </div>
  )
}
