import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { runtimeAttachPlacement, runtimeDetachPlacement, runtimeLibrarySources, runtimeUniverse, runtimeWorldGraph, type Excerpt, type PersonalUniverseView, type PersonalWorldGraph } from '../../../lib/runtimeApi'
import { SaiCore } from '../../home/SaiCore'
import type { SaiCoreState } from '../../home/coreStateParams'
import { useHighlights } from '../highlight/HighlightStore'
import { KnowledgeInspector, UNFILED } from './KnowledgeInspector'
import { MapLayer } from './MapLayer'
import { buildKnowledgeIndex, HIGHLIGHT_LIMIT, isEmptyKnowledge, movePlan, sourceNames, UNIVERSE_LIMIT, type KnowledgeIndex } from './model'
import { LibraryView } from './library/LibraryView'
import { CAP, conceptsShown, domainsShown, MORE_DOMAINS, moreId, sceneConcept, trunc, sceneDomain, sceneUniverse, withHighlights, type GNode, type Scene } from './scenes'
import './knowledge.css'
import './library/library.css'

type Level = { kind: 'universe' } | { kind: 'domain' | 'concept'; id: string }
interface View { x: number; y: number; k: number }
export interface Crumb { label: string; act: () => void }

const levelKey = (l: Level) => (l.kind === 'universe' ? 'universe' : `${l.kind}:${l.id}`)
const polar = (r: number, a: number) => ({ x: r * Math.cos(a), y: r * Math.sin(a) })
const INSPECTOR_W = 340

/**
 * Knowledge as a zoom level of the V4 home (plan M3), on real data.
 * Entered from the orbit by the continuous zoom: every domain starts at the
 * point the orbit's Knowledge part was, then glides to its place (prototype notes §7).
 */
export function KnowledgeView({ coreState, morphFrom, onHome, onCrumbs, onAskSource }: {
  coreState: SaiCoreState
  /** Screen point of the orbit's Knowledge part; null for a deep link. */
  morphFrom: { x: number; y: number } | null
  onHome: () => void
  onCrumbs: (crumbs: Crumb[]) => void
  /** 「問這份」: the open conversation carries this source on its next send. */
  onAskSource?: (source: { id: string; title: string; summary: string }) => void
}) {
  const { t } = useTranslation('saiKnowledge')
  const { t: tShell } = useTranslation('saiShell')
  const { items: highlights, inspect, inspecting, reloadConcepts } = useHighlights()
  const [pane, setPane] = useState<'map' | 'library'>('map')
  const libraryDrawer = useRef(false)
  const [libraryEscape, setLibraryEscape] = useState(0)
  const onLibraryDrawer = useCallback((open: boolean) => { libraryDrawer.current = open }, [])
  const [data, setData] = useState<{ universe: PersonalUniverseView | null; graph: PersonalWorldGraph | null; names: Map<string, string>; failed: boolean } | null>(null)
  const [size, setSize] = useState({ w: window.innerWidth, h: window.innerHeight })
  // K-2: a touch screen has no wheel; its legend names only what works there.
  const touch = useMemo(() => window.matchMedia?.('(hover: none)').matches ?? false, [])
  const [level, setLevel] = useState<Level>({ kind: 'universe' })
  const [dir, setDir] = useState<'in' | 'out' | 'morph'>(morphFrom ? 'morph' : 'in')
  const [selected, setSelected] = useState<string | null>(null)
  const [hover, setHover] = useState<{ id: string; sx: number; sy: number } | null>(null)
  const [view, setView] = useState<View>({ x: 0, y: 0, k: 0.7 })
  const vpRef = useRef<HTMLDivElement>(null)
  const drag = useRef<{ sx: number; sy: number; ox: number; oy: number; moved: boolean } | null>(null)
  const suppressClick = useRef(false)
  const [attempt, setAttempt] = useState(0)
  // KNOWLEDGE-NODE-EDIT: a placement change waits here for the person's Confirm.
  const [move, setMove] = useState<{ cid: string; to: string; busy?: boolean; failed?: boolean } | null>(null)

  useEffect(() => {
    let alive = true
    // Each read fails on its own: a missing graph still shows the Knowledge objects, unplaced.
    // The library gives each source its title; without it a source shows its key.
    void Promise.allSettled([runtimeUniverse(), runtimeWorldGraph(), runtimeLibrarySources()]).then(([u, g, s]) => {
      if (alive) setData({
        universe: u.status === 'fulfilled' ? u.value : null, graph: g.status === 'fulfilled' ? g.value : null,
        names: sourceNames(s.status === 'fulfilled' ? s.value.sources : []), failed: u.status === 'rejected',
      })
    })
    return () => { alive = false }
  }, [attempt])
  useEffect(() => {
    const element = vpRef.current
    if (!element) return
    const resize = () => setSize({ w: element.clientWidth, h: element.clientHeight })
    const observer = new ResizeObserver(resize)
    observer.observe(element)
    resize()
    return () => observer.disconnect()
  }, [])

  const ix: KnowledgeIndex = useMemo(
    () => buildKnowledgeIndex({ universe: data?.universe ?? null, graph: data?.graph ?? null, highlights, unplacedLabel: t('unplaced'), sourceNames: data?.names }),
    [data, highlights, t],
  )
  // A level can point at something that is gone after a re-read.
  const safeLevel: Level = useMemo(() => (
    (level.kind === 'domain' && !ix.domain.has(level.id)) || (level.kind === 'concept' && !ix.concept.has(level.id)) ? { kind: 'universe' } : level
  ), [level, ix])
  const key = levelKey(safeLevel)
  const more = useCallback((n: number) => t('more', { count: n }), [t])
  const scene: Scene = useMemo(() => {
    if (safeLevel.kind === 'domain') return sceneDomain(ix, safeLevel.id, more)
    if (safeLevel.kind === 'concept') return withHighlights(sceneConcept(ix, safeLevel.id, more), safeLevel.id, ix.highlightsOf.get(safeLevel.id) ?? [], more)
    return sceneUniverse(ix, (n) => t('moreDomains', { count: n }))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ix, key, more, t])
  const sceneRef = useRef(scene)
  useEffect(() => { sceneRef.current = scene })
  const selectedRef = useRef(selected)
  useEffect(() => { selectedRef.current = selected })

  const fit = useCallback((bd: Scene['bounds']): View => {
    const [x0, y0, x1, y1] = bd
    const left = selectedRef.current && size.w >= 1100 ? INSPECTOR_W : 0
    // K-2: on a phone the legend takes the top and the dock the bottom; the map keeps readable text (k >= 0.75) and pans instead of shrinking to fit.
    const phone = size.w < 760
    const aw = size.w - left - (phone ? 32 : 160), ah = size.h - (phone ? 340 : 210)
    const k = Math.min(1.2, Math.max(phone ? 0.75 : 0.28, Math.min(aw / (x1 - x0), ah / (y1 - y0))))
    return { k, x: -((x0 + x1) / 2) * k + left / 2 + (phone ? 0 : 40), y: -((y0 + y1) / 2) * k + (phone ? 100 : -10) }
  }, [size])
  useLayoutEffect(() => { setView(fit(scene.bounds)) }, [key, fit, data]) // eslint-disable-line react-hooks/exhaustive-deps

  const go = useCallback((next: Level, d: 'in' | 'out') => { setDir(d); setHover(null); setLevel(next) }, [])
  const open = useCallback((id: string) => {
    if (ix.domain.has(id)) go({ kind: 'domain', id }, 'in')
    else if (ix.concept.has(id)) go({ kind: 'concept', id }, 'in')
  }, [ix, go])
  const goUp = useCallback(() => {
    if (safeLevel.kind === 'concept') go({ kind: 'domain', id: ix.domainOf.get(safeLevel.id)! }, 'out')
    else if (safeLevel.kind === 'domain') go({ kind: 'universe' }, 'out')
    else onHome()
  }, [safeLevel, ix, go, onHome])

  const reveal = useCallback((id: string) => {
    setSelected(id)
    if (ix.domain.has(id) || ix.concept.has(id)) { open(id); return }
    const ev = ix.evidence.get(id)
    const claim = ix.claim.get(id) ?? (ev ? ix.claim.get(ev.targetId) : undefined)
    const cid = claim?.conceptIds[0] ?? (ev && ix.concept.has(ev.targetId) ? ev.targetId : undefined)
    if (cid) go({ kind: 'concept', id: cid }, 'in')
  }, [ix, open, go])

  const onNode = useCallback((n: GNode) => {
    if (suppressClick.current) return
    if (n.kind === 'excerpt') { inspect(n.id.slice(3)); return }
    setSelected(n.id)
    if (n.navigable) open(n.id)
  }, [open, inspect])

  // Wheel zoom toward the cursor (V2 renderer); drag pans.
  useEffect(() => {
    const el = vpRef.current
    if (!el) return
    const onWheel = (ev: WheelEvent) => {
      ev.preventDefault()
      setView((v) => {
        const k = Math.min(3, Math.max(0.2, v.k * Math.exp(-ev.deltaY * 0.0015)))
        const cx = size.w / 2 + v.x, cy = size.h / 2 + v.y
        const rect = el.getBoundingClientRect()
        const x = ev.clientX - rect.left, y = ev.clientY - rect.top
        const px = (x - cx) / v.k, py = (y - cy) / v.k
        return { k, x: x - size.w / 2 - px * k, y: y - size.h / 2 - py * k }
      })
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [size])
  const onPointerDown = (ev: React.PointerEvent) => {
    if (ev.button !== 0) return
    drag.current = { sx: ev.clientX, sy: ev.clientY, ox: view.x, oy: view.y, moved: false }
    const move = (e: PointerEvent) => {
      const d = drag.current
      if (!d) return
      const dx = e.clientX - d.sx, dy = e.clientY - d.sy
      if (!d.moved && Math.hypot(dx, dy) < 4) return
      d.moved = true
      setView((v) => ({ ...v, x: d.ox + dx, y: d.oy + dy }))
    }
    // pointercancel (touch taken over by the browser) ends the drag like pointerup.
    const up = () => {
      suppressClick.current = !!drag.current?.moved
      drag.current = null
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      window.removeEventListener('pointercancel', up)
      window.setTimeout(() => { suppressClick.current = false }, 0)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    window.addEventListener('pointercancel', up)
  }

  // Esc: close what is open, then up one level, then back Home. The highlight inspector closes itself first:
  // capture phase, so this runs before its own (bubbling) listener re-renders the page.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = document.activeElement
      // A focused dropdown (components/Listbox Select) keeps Escape for itself, as the native <select> did.
      if (e.key !== 'Escape' || inspecting || el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement || el?.getAttribute('role') === 'combobox') return
      // An open dialog (the report reader) owns Escape.
      if (document.querySelector('[aria-modal="true"]')) return
      if (pane === 'library') {
        if (libraryDrawer.current) setLibraryEscape((n) => n + 1)
        else setPane('map')
        return
      }
      if (move) setMove(null)
      else if (selected) setSelected(null)
      else goUp()
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [selected, goUp, inspecting, move, pane])

  // Continuous zoom: before the first paint, put each domain on the orbit's Knowledge point (small);
  // after the paint, let it glide into place. setTimeout, not rAF: rAF is throttled in background windows.
  const morphed = useRef(false)
  useLayoutEffect(() => {
    if (!morphFrom || !data || morphed.current) return
    morphed.current = true
    const v = fit(sceneRef.current.bounds)
    const els: SVGGElement[] = []
    for (const n of sceneRef.current.nodes) {
      if (n.kind !== 'domain' && n.kind !== 'more') continue
      const g = document.querySelector<SVGGElement>(`.sn-k-root g[data-id="${CSS.escape(n.id)}"]`)
      if (!g) continue
      const tx = size.w / 2 + v.x + n.x * v.k, ty = size.h / 2 + v.y + n.y * v.k
      Object.assign(g.style, { transition: 'none', transformBox: 'fill-box', transformOrigin: 'center', translate: `${(morphFrom.x - tx) / v.k}px ${(morphFrom.y - ty) / v.k}px`, scale: '0.14' })
      els.push(g)
    }
    if (!els.length) return
    const finish = () => els.forEach((g) => Object.assign(g.style, { transition: '', translate: '', scale: '', transformBox: '', transformOrigin: '' }))
    void els[0].getBoundingClientRect()
    const glide = window.setTimeout(() => {
      els.forEach((g) => Object.assign(g.style, { transition: 'translate 1000ms cubic-bezier(.22,1,.36,1), scale 1000ms cubic-bezier(.22,1,.36,1)', translate: '0px 0px', scale: '1' }))
    }, 40)
    const done = window.setTimeout(finish, 1200)
    // Interrupted (a resize, leaving): the domains go straight to their place instead of staying small.
    return () => { window.clearTimeout(glide); window.clearTimeout(done); finish() }
  }, [morphFrom, data, fit, size])

  // The breadcrumb in the page header: Home › Knowledge › Domain › Concept.
  useEffect(() => {
    const crumbs: Crumb[] = [{ label: tShell('nav.knowledge'), act: () => go({ kind: 'universe' }, 'out') }]
    if (safeLevel.kind !== 'universe') {
      const dom = safeLevel.kind === 'domain' ? safeLevel.id : ix.domainOf.get(safeLevel.id)!
      crumbs.push({ label: ix.domain.get(dom)?.label ?? '', act: () => go({ kind: 'domain', id: dom }, 'out') })
      if (safeLevel.kind === 'concept') crumbs.push({ label: ix.concept.get(safeLevel.id)?.label ?? '', act: () => undefined })
    }
    onCrumbs(crumbs)
  }, [key, ix, onCrumbs, go, tShell]) // eslint-disable-line react-hooks/exhaustive-deps

  // Focus follows the view: into the inspector when it opens, back to what opened it on close,
  // and to the main node of a new level (the scene remounts, so the old focus is gone).
  const focusMain = useCallback(() => {
    const id = safeLevel.kind === 'universe' ? null : safeLevel.id
    const el = id ? document.querySelector<SVGGElement>(`.sn-k-root .k2-scene g[data-id="${CSS.escape(id)}"]`) : null
    ;(el ?? vpRef.current)?.focus({ preventScroll: true })
  }, [safeLevel])
  const opener = useRef<HTMLElement | SVGElement | null>(null)
  const wasOpen = useRef(false)
  useEffect(() => {
    if (selected && !wasOpen.current) {
      const el = document.activeElement
      // The opener may already be gone (a node that also changed the level): then the body has focus.
      opener.current = (el instanceof HTMLElement || el instanceof SVGElement) && el !== document.body ? el : null
      window.setTimeout(() => document.querySelector<HTMLElement>('.sn-k-root .k2-inspector .i-close')?.focus(), 0)
    } else if (!selected && wasOpen.current) {
      const back = opener.current
      opener.current = null
      if (back?.isConnected) back.focus({ preventScroll: true })
      else focusMain()
    }
    wasOpen.current = !!selected
  }, [selected, focusMain])
  const shownKey = useRef(key)
  useEffect(() => {
    if (shownKey.current === key) return
    shownKey.current = key
    if (!selectedRef.current) focusMain()
  }, [key, focusMain])

  const changed = useCallback(() => { setAttempt((n) => n + 1); void reloadConcepts() }, [reloadConcepts])
  const confirmMove = async () => {
    if (!move) return
    const plan = movePlan(ix, move.cid, move.to)
    setMove({ ...move, busy: true, failed: false })
    try {
      await runtimeAttachPlacement(plan.attach.knowledgeRef, plan.attach.domainRef)
      for (const p of plan.detach) await runtimeDetachPlacement(p, 'moved to another domain by the user')
      setMove(null)
    } catch {
      setMove({ ...move, busy: false, failed: true })
    }
    changed()
  }
  const failed = !!data?.failed
  const empty = !!data && !failed && isEmptyKnowledge(ix)
  const hoverNode = hover ? scene.nodes.find((x) => x.id === hover.id) : undefined
  const cx = size.w / 2 + view.x, cy = size.h / 2 + view.y

  return (
    <div className={`sn-k-root ${morphFrom ? 'via-morph' : ''}`} onClick={() => { if (!suppressClick.current) setSelected(null) }}>
      <div className="sn-k-tabs" role="tablist" aria-label={tShell('library.panes')} onClick={(event) => event.stopPropagation()}>
        <button type="button" role="tab" aria-selected={pane === 'map'} data-testid="k-pane-map" onClick={() => setPane('map')}>{tShell('library.paneMap')}</button>
        <button type="button" role="tab" aria-selected={pane === 'library'} data-testid="k-pane-library" onClick={() => setPane('library')}>{tShell('library.paneLibrary')}</button>
      </div>
      {pane === 'library' && <LibraryView closeToken={libraryEscape} onDrawer={onLibraryDrawer} onAsk={onAskSource} />}
      <div className="sn-k-map" hidden={pane !== 'map'}>
      {!data && <p role="status" className="sn-k-empty">{t('common:app.loading')}</p>}
      <div className="sn-k-zoom" onClick={(event) => event.stopPropagation()}>
        <button type="button" aria-label={t('zoomIn')} onClick={() => setView((v) => ({ ...v, k: Math.min(3, v.k * 1.2) }))}>+</button>
        <button type="button" aria-label={t('zoomOut')} onClick={() => setView((v) => ({ ...v, k: Math.max(0.2, v.k / 1.2) }))}>-</button>
        <button type="button" onClick={() => setView(fit(scene.bounds))}>{t('fitMap')}</button>
      </div>
      <div ref={vpRef} className="k2-viewport" tabIndex={-1} aria-label={t('label')} onPointerDown={onPointerDown} style={{ backgroundPosition: `${cx}px ${cy}px`, backgroundSize: `${40 * view.k}px ${40 * view.k}px` }}>
        <div className="k2-world" style={{ transform: `translate(${cx}px, ${cy}px) scale(${view.k})` }}>
          {data && !failed && <MapLayer scene={scene} sceneKey={key} dir={dir} focusId={hover?.id ?? null} selected={selected} lod={view.k >= 0.5 ? 1 : 0} onNode={onNode} onHover={setHover} t={t} />}
          {data && !failed && <HighlightLayer scene={scene} level={safeLevel} ix={ix} onPick={inspect} t={t} />}
        </div>
      </div>

      {/* Outside the scaled layer: the WebGL canvas measures its real size (prototype notes §7.5). */}
      {safeLevel.kind === 'universe' && (
        <button type="button" className="k2-core" aria-label="Sai Core" style={{ left: cx - 150 * view.k, top: cy - 150 * view.k, width: 300 * view.k, height: 300 * view.k }}
          onClick={(e) => { e.stopPropagation(); setSelected('core') }}>
          <SaiCore state={coreState} className="k2-core-canvas" />
        </button>
      )}

      {failed && (
        <div className="sn-k-empty" role="alert" style={{ top: cy + 130 * view.k }} onClick={(e) => e.stopPropagation()}>
          <h2>{t('error.title')}</h2>
          <p>{t('error.body')}</p>
          <button type="button" onClick={() => { setData(null); setAttempt((a) => a + 1) }}>{t('error.retry')}</button>
        </div>
      )}
      {empty && (
        <div className="sn-k-empty" data-testid="k-empty" style={{ top: cy + 130 * view.k }} onClick={(e) => e.stopPropagation()}>
          <h2>{t('empty.title')}</h2>
          <p>{t('empty.body')}</p>
          {ix.totals.highlights > 0 && <p className="hl">{t('empty.highlights', { count: ix.totals.highlights })}</p>}
        </div>
      )}

      <div className="sn-k-legend" onClick={(e) => e.stopPropagation()}>
        <b data-testid="k-hl-count" data-count={ix.totals.highlights}><i className="hl" />{t('legend.highlights', { count: ix.totals.highlights })}</b>
        <span>{t('legend.hint')}</span>
        {ix.totals.unfiled > 0 && (
          <button type="button" data-testid="k-unfiled" data-count={ix.totals.unfiled} className={selected === UNFILED ? 'on' : ''} onClick={() => setSelected(UNFILED)}>
            <i className="hl" />{t('legend.unfiled', { count: ix.totals.unfiled })}
          </button>
        )}
        {!empty && (
          <div className="lc">
            <span><svg viewBox="-10 -10 20 20" aria-hidden><circle r={8.5} className="lg-confirm" /><circle r={5.5} className="lg-concept" /></svg>{t('states.confirmed')} · {ix.totals.confirmed}</span>
            <span><svg viewBox="-10 -10 20 20" aria-hidden><circle r={5.5} className="lg-candidate" /></svg>{t('states.candidate')} · {ix.totals.concepts - ix.totals.confirmed}</span>
          </div>
        )}
        {ix.capped.knowledge && <span className="note">{t('notice.cappedKnowledge', { count: UNIVERSE_LIMIT })}</span>}
        {ix.capped.highlights && <span className="note">{t('notice.cappedHighlights', { count: HIGHLIGHT_LIMIT })}</span>}
        {data && !failed && !data.graph && <span className="note">{t('notice.noPlacement')}</span>}
        <span className="keys">{t(touch ? 'hintTouch' : 'hint')}</span>
      </div>

      {hover && hoverNode && hoverNode.kind !== 'tag' && (
        <div className="k2-tip" style={{ left: hover.sx + 14, top: hover.sy + 14, ['--c' as string]: hoverNode.color }}>
          <div className="t-kind">{t(`kinds.${hoverNode.kind}`)}{hoverNode.state && hoverNode.kind !== 'excerpt' ? ` · ${t(`states.${hoverNode.state}`)}` : ''}</div>
          <div className="t-label">{trunc(hoverNode.label, 80)}</div>
        </div>
      )}

      <aside className={`k2-inspector ${selected ? 'open' : ''}`} aria-hidden={!selected} onClick={(e) => e.stopPropagation()}>
        {selected && (
          <KnowledgeInspector id={selected} ix={ix} here={key} t={t} onClose={() => setSelected(null)} onReveal={reveal} onOpen={open} onHighlight={inspect} onChanged={changed} onMove={(cid, to) => setMove({ cid, to })} />
        )}
      </aside>

      {move && ix.concept.has(move.cid) && (
        <div className="sn-k-move" role="dialog" aria-label={t('move.title')} onClick={(e) => e.stopPropagation()}>
          <p>{t('move.bar', { concept: trunc(ix.concept.get(move.cid)!.label, 40), from: ix.domain.get(ix.domainOf.get(move.cid)!)?.label ?? '', to: ix.domain.get(move.to)?.label ?? '' })}</p>
          {move.failed && <p className="err">{t('move.failed')}</p>}
          <button type="button" className="primary" autoFocus disabled={move.busy} onClick={() => void confirmMove()}>{t('move.confirm')}</button>
          <button type="button" disabled={move.busy} onClick={() => setMove(null)}>{t('move.cancel')}</button>
        </div>
      )}
      </div>
    </div>
  )
}

/** Amber dots: each highlight on the concept it is filed under (L1), or on that concept's domain (L0). */
function HighlightLayer({ scene, level, ix, onPick, t }: {
  scene: Scene; level: Level; ix: KnowledgeIndex; onPick: (id: string) => void; t: TFunction
}) {
  const byHost = useMemo(() => {
    const m = new Map<string, Excerpt[]>()
    if (level.kind === 'concept') return m
    const shownDomains = new Set(domainsShown(ix).shown.map((d) => d.id))
    const shownConcepts = level.kind === 'domain' ? new Set(conceptsShown(ix, level.id).shown.map((c) => c.id)) : null
    for (const [cid, list] of ix.highlightsOf) {
      const dom = ix.domainOf.get(cid)!
      let host: string
      if (level.kind === 'universe') host = shownDomains.has(dom) ? dom : MORE_DOMAINS
      else if (dom !== level.id) continue
      else host = shownConcepts!.has(cid) ? cid : moreId(dom)
      m.set(host, [...(m.get(host) ?? []), ...list])
    }
    return m
  }, [ix, level])
  if (level.kind === 'concept') return null
  const nodes = new Map(scene.nodes.map((n) => [n.id, n]))
  const out: React.ReactNode[] = []
  for (const [host, list] of byHost) {
    const n = nodes.get(host)
    if (!n) continue
    const base = (n.angle ?? 0) + (level.kind === 'domain' ? Math.PI : 0)
    const step = level.kind === 'universe' ? 0.24 : 0.5
    const dots = list.slice(0, CAP.dots)
    const slots = dots.length + (list.length > dots.length ? 1 : 0)
    const off = (n.r ?? 20) + (level.kind === 'universe' ? 17 : 11)
    dots.forEach((e, j) => {
      const p = polar(off, base + (j - (slots - 1) / 2) * step)
      out.push(
        <g key={e.id} transform={`translate(${n.x + p.x},${n.y + p.y})`} className={`sn-k-hl i-${e.intent.toLowerCase()}`} role="button" tabIndex={0}
          aria-label={`${t('kinds.excerpt')}: ${trunc(e.quote, 80)}`}
          onClick={(ev) => { ev.stopPropagation(); onPick(e.id) }}
          onKeyDown={(ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); ev.stopPropagation(); onPick(e.id) } }}>
          <circle r={6.2} className="dot" />
          <title>{`“${trunc(e.quote, 120)}”`}</title>
        </g>,
      )
    })
    if (list.length > dots.length) {
      const p = polar(off, base + (slots - 1 - (slots - 1) / 2) * step)
      out.push(<text key={`n:${host}`} x={n.x + p.x} y={n.y + p.y} dy="0.35em" textAnchor="middle" className="sn-k-hl-more">+{list.length - dots.length}</text>)
    }
  }
  return <svg className="k2-svg sn-k-hl-layer" viewBox="-2000 -2000 4000 4000" width={4000} height={4000}>{out}</svg>
}
