import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { runtimeConfirmSelfItem, runtimeDeleteContext, runtimeRejectSelfItem, type Excerpt, type SelfItemView } from '../../../lib/runtimeApi'
import { SaiCore } from '../../home/SaiCore'
import type { SaiCoreState } from '../../home/coreStateParams'
import { useHighlights } from '../highlight/HighlightStore'
import { COLS, DOT, PHONE_W, R1, R2, R3, depth, fitView, litDots, toggleExpanded } from './orbitLayout'
import { PALETTES, readTheme, writeTheme, type Theme } from './orbitTheme'
import { cardSections } from './partCard'
import { RecentActivity } from './RecentActivity'
import { splitProjects, splitSelf, useHomeLive, type HomeLive, type PartId } from './useHomeLive'
import { useToast } from './Toast'
import { ViewPanel } from './ViewPanel'
import { targetForOrbitItem, type SelfTarget } from '../self/model'

interface Item {
  id: string; label: string; count: number; leaves: string[]; open?: 'chat'; /** the person's highlights: amber */ hl?: boolean
  /** Self items Sai inferred and the person has not confirmed: one item, reviewed in the inspector. */
  guesses?: SelfItemView[]
  /** Projects not touched for 30 days: one item, each archived from the inspector (PROJECT-LIFECYCLE). */
  archived?: SelfItemView[]
  /** When each record was last touched: one dot each, lit within 60 days. No timestamps: no dot grid (RELATION-GRID-FIX). */
  at?: (string | undefined)[]
}
export interface Cluster { id: PartId; label: string; total: number; items: Item[]; /** a small count on the part: skills waiting for review */ badge?: number }

const ORDER: PartId[] = ['knowledge', 'sources', 'memory', 'experience', 'projects', 'skills']
const KNOWLEDGE_KINDS = ['CONCEPT', 'CLAIM', 'RELATION', 'EVIDENCE']
const MEMORY_CATEGORIES = ['PROFILE', 'PREFERENCE', 'VALUE', 'GOAL', 'INTEREST', 'CONSTRAINT', 'LANGUAGE']
const SECTOR = (52 * Math.PI) / 180
/** Amber: the person's highlights, the same color everywhere on the page. */
const HL = '#e8c26a'

const polar = (r: number, a: number) => ({ x: r * Math.cos(a), y: r * Math.sin(a) })
const clusterAngle = (i: number) => -Math.PI / 2 + (i * Math.PI) / 3
function arcPath(r: number, a1: number, a2: number, readable = false) {
  const flip = readable && Math.sin((a1 + a2) / 2) > 0
  const [s, e] = flip ? [a2, a1] : [a1, a2]
  const p1 = polar(r, s), p2 = polar(r, e)
  return `M${p1.x},${p1.y} A${r},${r} 0 0 ${flip ? 0 : 1} ${p2.x},${p2.y}`
}
const curve = (r1: number, a1: number, r2: number, a2: number) => {
  const m = (r1 + r2) / 2, p1 = polar(r1, a1), c1 = polar(m, a1), c2 = polar(m, a2), p2 = polar(r2, a2)
  return `M${p1.x},${p1.y} C${c1.x},${c1.y} ${c2.x},${c2.y} ${p2.x},${p2.y}`
}
/** Real data only. Skills (M6b) counts enabled skills; pending reviews show as a badge, not in the total. */
function buildClusters(live: HomeLive, highlights: Excerpt[], t: TFunction): Cluster[] {
  const title = (c: { display_title?: string; title: string }) => c.display_title || c.title
  const knowledge = KNOWLEDGE_KINDS.map((kind) => {
    const of = live.knowledge.filter((c) => c.kind === kind)
    // A Knowledge candidate has no updated_at (only created_at): its capture time lights the dot.
    return { id: `k-${kind}`, label: t(`kind.${kind}`), count: of.length, leaves: of.slice(0, 6).map(title), at: of.map((c) => c.created_at) }
  }).filter((i) => i.count > 0)
  // Memory and Projects show only what the person declared or confirmed; Sai's guesses wait in one item.
  const mem = splitSelf(live.selfItems.filter((s) => MEMORY_CATEGORIES.includes(s.category)))
  const proj = splitSelf(live.selfItems.filter((s) => s.category === 'PROJECT'))
  const guessItem = (part: 'memory' | 'projects', guesses: SelfItemView[]): Item[] =>
    guesses.length ? [{ id: `${part}-guesses`, label: t('guesses.label', { count: guesses.length }), count: guesses.length, leaves: [], guesses, at: guesses.map((s) => s.updated_at) }] : []
  const memory: Item[] = [...MEMORY_CATEGORIES.map((cat) => {
    const of = mem.settled.filter((s) => s.category === cat)
    return { id: `m-${cat}`, label: t(`category.${cat}`), count: of.length, leaves: of.slice(0, 6).map((s) => s.title), at: of.map((s) => s.updated_at) }
  }).filter((i) => i.count > 0), ...guessItem('memory', mem.guesses)]
  const clip = (q: string) => (q.length > 40 ? `${q.slice(0, 39)}…` : q)
  const { runs, reflections } = live.outcomes
  // Cases are not listed by the runtime, so Experience counts Outcomes and Pattern records only.
  const experience = [
    { id: 'exp-reflections', label: t('parts.reflections'), count: reflections.length, leaves: reflections.slice(0, 6).map((o) => clip(o.result)), at: reflections.map((o) => o.created_at) },
    { id: 'exp-runs', label: t('parts.runOutcomes'), count: runs.length, leaves: runs.slice(0, 6).map((o) => clip(o.feedback || o.result)), at: runs.map((o) => o.created_at) },
    { id: 'exp-patterns', label: t('parts.patterns'), count: live.patterns, leaves: [] },
  ].filter((i) => i.count > 0)
  const skillsOf = (status: string) => live.skills.filter((s) => s.status === status)
  const skills = [
    { id: 'sk-on', label: t('parts.skillsOn'), count: skillsOf('ENABLED').length, leaves: skillsOf('ENABLED').slice(0, 6).map((s) => s.name), at: skillsOf('ENABLED').map((s) => s.updated_at) },
    { id: 'sk-pending', label: t('parts.skillsPending'), count: skillsOf('PENDING_REVIEW').length, leaves: skillsOf('PENDING_REVIEW').slice(0, 6).map((s) => s.name), at: skillsOf('PENDING_REVIEW').map((s) => s.updated_at) },
    { id: 'sk-off', label: t('parts.skillsOff'), count: skillsOf('DISABLED').length, leaves: skillsOf('DISABLED').slice(0, 6).map((s) => s.name), at: skillsOf('DISABLED').map((s) => s.updated_at) },
  ].filter((i) => i.count > 0)
  const { active: activeProjects, stale: staleProjects } = splitProjects(proj.settled, Date.now())
  const projects: Item[] = [
    ...activeProjects.map((s) => ({ id: `p-${s.id}`, label: s.title, count: 0, leaves: [] })),
    ...(staleProjects.length ? [{ id: 'projects-archived', label: t('parts.archived', { count: staleProjects.length }), count: staleProjects.length, leaves: [], archived: staleProjects, at: staleProjects.map((s) => s.updated_at) }] : []),
    ...guessItem('projects', proj.guesses),
  ]
  const items: Record<PartId, Item[]> = {
    // Always shown, even at 0: highlights are not Knowledge objects (ADR-064), so they are not in the total.
    knowledge: [{ id: 'k-highlights', label: t('parts.highlights', { count: highlights.length }), count: highlights.length, leaves: highlights.slice(0, 6).map((e) => clip(e.quote)), hl: true, at: highlights.map((e) => e.updated_at) }, ...knowledge],
    sources: [{ id: 'src-chats', label: t('parts.chats'), count: live.threads.length, leaves: [], open: 'chat', at: live.threads.map((th) => th.updated_at) }],
    memory,
    experience,
    projects,
    skills,
  }
  const totals: Record<PartId, number> = {
    knowledge: live.knowledge.filter((c) => KNOWLEDGE_KINDS.includes(c.kind)).length,
    sources: live.threads.length,
    memory: mem.settled.length,
    experience: experience.reduce((n, i) => n + i.count, 0),
    projects: activeProjects.length,
    skills: skillsOf('ENABLED').length,
  }
  return ORDER.map((id) => ({ id, label: t(`parts.${id}`), total: totals[id], items: items[id], badge: id === 'skills' ? skillsOf('PENDING_REVIEW').length : 0 }))
}

type Placed = { id: string; kind: 'cluster' | 'item' | 'leaf'; cluster: Cluster; item?: Item; label: string; x: number; y: number; a: number; r: number }

/** The V4 orbit drawn from real runtime data. Clicking Sai Core shows or hides the View strip. */
export function HomeOrbit({ coreState, attentive, panelOpen, onTogglePanel, sideCard, onOpenChat, onOpenKnowledge, onOpenGrowth, onOpenProposals, onOpenSkills, onOpenSelf }: {
  coreState: SaiCoreState
  attentive: boolean
  panelOpen: boolean
  onTogglePanel: () => void
  /** The Home answer card is open on the right: the orbit fits beside it. */
  sideCard: boolean
  onOpenChat: () => void
  onOpenKnowledge: () => void
  onOpenGrowth: () => void
  /** The proposals badge: Growth, scrolled to its Adjustment Proposals. */
  onOpenProposals: () => void
  onOpenSkills: () => void
  /** SELF-DOCUMENT-001: a memory group opens the Self document on its section. */
  onOpenSelf: (target: SelfTarget) => void
}) {
  const { t } = useTranslation('saiShell')
  const live = useHomeLive()
  const toast = useToast()
  const [deciding, setDeciding] = useState<string | null>(null)
  const { items: highlightItems } = useHighlights()
  const [size, setSize] = useState({ w: window.innerWidth, h: window.innerHeight })
  const [view, setView] = useState(() => fitView(window.innerWidth, window.innerHeight, sideCard))
  const [animating, setAnimating] = useState(false)
  const [hover, setHover] = useState<{ id: string; sx: number; sy: number } | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  /** The one open item per cluster (part id → item id): neighbours' leaves never overlap. */
  const [expanded, setExpanded] = useState<Map<string, string>>(new Map())
  const [theme, setThemeState] = useState<Theme>(readTheme)
  const vp = useRef<HTMLDivElement>(null)
  const drag = useRef<{ sx: number; sy: number; ox: number; oy: number; moved: boolean } | null>(null)
  const suppress = useRef(false)
  const pal = PALETTES[theme]
  const clusters = useMemo(() => buildClusters(live, highlightItems, t), [live, highlightItems, t])
  const colorOf = (p: Placed) => (p.item?.hl ? HL : pal[p.cluster.id])
  const flowing = coreState !== 'idle'

  const setTheme = (next: Theme) => { setThemeState(next); writeTheme(next) }

  // A resized window, or the answer card opening or closing, fits the orbit again (a zoom or pan the person made is reset by that).
  useEffect(() => {
    const r = () => {
      setSize({ w: window.innerWidth, h: window.innerHeight })
      setView(fitView(window.innerWidth, window.innerHeight, sideCard))
    }
    r()
    window.addEventListener('resize', r)
    return () => window.removeEventListener('resize', r)
  }, [sideCard])
  useEffect(() => {
    const el = vp.current
    if (!el) return
    const onWheel = (ev: WheelEvent) => {
      ev.preventDefault()
      setAnimating(false)
      setView((v) => {
        const k = Math.min(2.6, Math.max(0.3, v.k * Math.exp(-ev.deltaY * 0.0015)))
        const cx = size.w / 2 + v.x, cy = size.h / 2 + v.y
        const px = (ev.clientX - cx) / v.k, py = (ev.clientY - cy) / v.k
        return { k, x: ev.clientX - size.w / 2 - px * k, y: ev.clientY - size.h / 2 - py * k }
      })
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [size])

  const animateTo = (v: typeof view) => { setAnimating(true); setView(v); window.setTimeout(() => setAnimating(false), 700) }

  const onPointerDown = (ev: React.PointerEvent) => {
    if (ev.button !== 0) return
    drag.current = { sx: ev.clientX, sy: ev.clientY, ox: view.x, oy: view.y, moved: false }
    const move = (e: PointerEvent) => {
      const d = drag.current
      if (!d) return
      const dx = e.clientX - d.sx, dy = e.clientY - d.sy
      if (!d.moved && Math.hypot(dx, dy) < 4) return
      d.moved = true
      setAnimating(false)
      setView((v) => ({ ...v, x: d.ox + dx, y: d.oy + dy }))
    }
    const up = () => {
      suppress.current = !!drag.current?.moved
      drag.current = null
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      window.setTimeout(() => { suppress.current = false }, 0)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  // On a phone item labels show on hover or tap only: horizontal labels at the item ring would run off the screen.
  const lod = view.k >= 0.95 ? 2 : view.k >= 0.5 && size.w >= PHONE_W ? 1 : 0
  const placed: Placed[] = []
  clusters.forEach((c, i) => {
    const a = clusterAngle(i)
    placed.push({ id: c.id, kind: 'cluster', cluster: c, label: c.label, ...polar(R1, a), a, r: R1 })
    c.items.forEach((it, j) => {
      const ai = a + SECTOR * ((j + 0.5) / c.items.length - 0.5)
      placed.push({ id: it.id, kind: 'item', cluster: c, item: it, label: it.label, ...polar(R2, ai), a: ai, r: R2 })
      // Leaves are drawn only close up: at k < 0.95 their labels would be unreadable and collide.
      if (lod >= 2 && expanded.get(c.id) === it.id) it.leaves.forEach((lf, m) => {
        const al = ai + 0.075 * (m - (it.leaves.length - 1) / 2)
        placed.push({ id: `${it.id}#${m}`, kind: 'leaf', cluster: c, item: it, label: lf, ...polar(R3, al), a: al, r: R3 })
      })
    })
  })
  const byId = new Map(placed.map((p) => [p.id, p]))
  const litCluster = hover ? byId.get(hover.id)?.cluster.id : null
  const dim = (c: Cluster) => !!litCluster && litCluster !== c.id

  // Lit dots fill the grid from the ring outward; the dim rest follow.
  // Read once per mount: a 60-day window does not move during a visit.
  const [now] = useState(Date.now)
  const dots = (p: Placed) => {
    const d = { lit: '', dim: '' }
    litDots(p.item!.at!, now).forEach((lit, i) => {
      const row = Math.floor(i / COLS), col = i % COLS
      const r = R2 + 14 + row * DOT
      const q = polar(r, p.a + ((col - (COLS - 1) / 2) * DOT) / r)
      d[lit ? 'lit' : 'dim'] += `M${q.x - 2.2},${q.y}a2.2,2.2 0 1,0 4.4,0a2.2,2.2 0 1,0 -4.4,0`
    })
    return d
  }

  const isOpen = (p: Placed) => expanded.get(p.cluster.id) === p.id
  // Opening an item from afar also zooms in on it: leaves are drawn only at k ≥ 0.95.
  const toggle = (p: Placed) => {
    setExpanded((s) => toggleExpanded(s, p.cluster.id, p.id))
    if (!isOpen(p) && view.k < 0.95) animateTo({ k: 1, x: -p.x, y: -p.y - 30 })
  }
  const open = (target: 'chat' | 'knowledge') => (target === 'chat' ? onOpenChat() : onOpenKnowledge())
  const click = (p: Placed) => {
    if (suppress.current) return
    if (p.kind === 'cluster' && p.cluster.id === 'knowledge') { onOpenKnowledge(); return }
    if (p.kind === 'cluster' && p.cluster.id === 'experience') { onOpenGrowth(); return }
    if (p.kind === 'cluster' && p.cluster.id === 'skills') { onOpenSkills(); return }
    // Only Memory opens the Self document; every other part keeps its own click (leaves still expand).
    const self = p.cluster.id !== 'memory' ? null : p.kind === 'cluster' ? {} : targetForOrbitItem(p.item!.id)
    if (self) { onOpenSelf(self); return }
    if (p.kind === 'item' && p.item!.open) { open(p.item!.open); return }
    if (p.kind === 'item' && p.item!.leaves.length) toggle(p)
    setSelected(p.kind === 'leaf' ? p.item!.id : p.id)
  }

  // Confirm / Not a project: the person's own decision on one of Sai's guesses (PATCH /v1/context/{id}).
  const decide = async (item: SelfItemView, confirm: boolean) => {
    setDeciding(item.id)
    try {
      await (confirm ? runtimeConfirmSelfItem(item.id) : runtimeRejectSelfItem(item.id))
      live.reload()
    } catch {
      toast(t('guesses.failed'))
    }
    setDeciding(null)
  }

  // Archive: the person retires a project (DELETE /v1/context/{id} keeps the row, status archived); Sai stops drafting from it.
  const archive = async (item: SelfItemView) => {
    setDeciding(item.id)
    try {
      await runtimeDeleteContext(item.id)
      live.reload()
    } catch {
      toast(t('archived.failed'))
    }
    setDeciding(null)
  }

  const sel = selected ? byId.get(selected) : undefined
  const cx = size.w / 2 + view.x, cy = size.h / 2 + view.y
  const hoverP = hover ? byId.get(hover.id) : undefined
  const tipMeta = (p: Placed) => {
    if (p.kind === 'cluster') return p.cluster.total ? t(`what.${p.cluster.id}`) : t('orbit.empty')
    if (p.kind === 'item' && p.item!.open) return t('orbit.clickOpen')
    if (p.kind === 'item' && p.item!.leaves.length) return t('orbit.clickExpand')
    return ''
  }

  return (
    <div className={`sn-orbit ${flowing ? 'is-flowing' : ''}`}>
      <div ref={vp} className="sn-vp" onPointerDown={onPointerDown} onClick={() => { if (!suppress.current) setSelected(null) }}
        style={{ backgroundPosition: `${cx}px ${cy}px`, backgroundSize: `${36 * view.k}px ${36 * view.k}px` }}>
        <div className={`sn-world ${animating ? 'animating' : ''}`} style={{ transform: `translate(${cx}px, ${cy}px) scale(${view.k})` }}>
          <svg className="sn-svg" viewBox="-820 -820 1640 1640" width={1640} height={1640} role="group" aria-label={t('orbit.label')}>
            <defs>
              <radialGradient id="sn-glow"><stop offset="0%" stopColor="#9b8cff" stopOpacity="0.16" /><stop offset="60%" stopColor="#7c93ff" stopOpacity="0.04" /><stop offset="100%" stopColor="#000" stopOpacity="0" /></radialGradient>
            </defs>
            <circle r={640} fill="url(#sn-glow)" />
            <g className="sn-rings"><circle r={R1} /><circle r={R2} /><circle r={R3} className="faint" /></g>
            <g>
              {Array.from({ length: 120 }, (_, i) => {
                const a = (i * 3 * Math.PI) / 180, p1 = polar(700, a), p2 = polar(i % 10 === 0 ? 724 : 710, a)
                return <line key={i} x1={p1.x} y1={p1.y} x2={p2.x} y2={p2.y} className={i % 10 === 0 ? 'sn-tick major' : 'sn-tick'} />
              })}
            </g>
            {/* Spins only while Sai is working: motion on this page always means a real event. */}
            <g className="sn-spin"><circle r={118} className="sn-inner-dash" /></g>
            <circle r={92} className={`sn-core-ring ${flowing ? 'on' : ''}`} />

            {clusters.map((c, i) => {
              const a = clusterAngle(i), half = SECTOR / 2 + 0.04
              return (
                <g key={c.id} className={`sn-sector ${dim(c) ? 'dim' : ''} ${c.total ? '' : 'empty'}`} style={{ ['--c' as string]: pal[c.id] }}>
                  <path d={arcPath(R2 - 16, a - half, a + half)} className="band" />
                  <path id={`sn-arc-${c.id}`} d={arcPath(R1 + 46, a - 0.5, a + 0.5, true)} fill="none" />
                  <text className="arc-label"><textPath href={`#sn-arc-${c.id}`} startOffset="50%" textAnchor="middle">{c.label.toUpperCase()}<tspan className="arc-count">{`  ·  ${c.total}`}</tspan></textPath></text>
                </g>
              )
            })}

            <g className={`sn-edges ${flowing ? 'flowing' : ''}`}>
              {placed.map((p) => {
                const parent = p.kind === 'item' ? byId.get(p.cluster.id) : p.kind === 'leaf' ? byId.get(p.item!.id) : null
                const d = !parent ? curve(96, p.a, p.r - 24, p.a) : p.kind === 'leaf' ? curve(R3 - 46, parent.a, R3, p.a) : curve(parent.r + 24, parent.a, p.r, p.a)
                return <path key={`e-${p.id}`} d={d} className={`sn-edge e-${p.kind} ${dim(p.cluster) ? 'dim' : ''}`} style={{ ['--c' as string]: colorOf(p) }} />
              })}
            </g>

            {placed.filter((p) => p.kind === 'item' && p.item!.at?.length).map((p) => {
              const d = dots(p)
              return (
                <g key={`d-${p.id}`} className={`sn-dots ${dim(p.cluster) ? 'dim' : ''}`} style={{ ['--c' as string]: colorOf(p) }}>
                  {d.lit && <path d={d.lit} className="lit" />}
                  {d.dim && <path d={d.dim} />}
                </g>
              )
            })}

            {/* Each pulse is one event that just appeared in Recent activity. */}
            {live.pulses.map((pl) => {
              const i = clusters.findIndex((c) => c.id === pl.part)
              const a = clusterAngle(i), s = polar(R1 - 26, a), e = polar(96, a)
              return (
                <circle key={pl.id} r={5} className="sn-pulse" style={{ fill: pal[pl.part], color: pal[pl.part] }}>
                  <animateMotion dur="1.3s" fill="freeze" path={`M${s.x},${s.y} L${e.x},${e.y}`} />
                  <animate attributeName="opacity" values="0;1;1;0" dur="1.3s" fill="freeze" />
                </circle>
              )
            })}

            {placed.map((p, idx) => {
              // H-4: labels stay horizontal; they sit past the node along its ray and are anchored to the side they point to.
              const cos = Math.cos(p.a), sin = Math.sin(p.a)
              const anchor = cos > 0.35 ? 'start' : cos < -0.35 ? 'end' : 'middle'
              const off = p.kind === 'item' ? (p.item!.at?.length ? depth(p.item!.at.length) + 6 : 16) : 11
              const isLit = litCluster === p.cluster.id
              const show = p.kind === 'item' ? lod >= 1 || isLit : p.kind === 'leaf' ? lod >= 2 || isLit : true
              const open = p.kind === 'item' && isOpen(p)
              const actionable = p.kind !== 'leaf'
              return (
                <g key={p.id} data-id={p.id} transform={`translate(${p.x},${p.y})`}
                  className={`sn-node k-${p.kind} ${dim(p.cluster) ? 'dim' : ''} ${selected === p.id ? 'sel' : ''} ${p.kind === 'cluster' && !p.cluster.total ? 'empty' : ''}`}
                  style={{ ['--c' as string]: colorOf(p), ['--d' as string]: `${p.kind === 'cluster' ? idx * 40 : 240 + (idx % 30) * 18}ms` }}
                  tabIndex={actionable ? 0 : undefined} role={actionable ? 'button' : undefined}
                  // The highlights and guesses labels already carry their count.
                  aria-label={actionable ? (p.item?.hl || p.item?.guesses || p.item?.archived ? p.label : `${p.label} · ${p.kind === 'cluster' ? p.cluster.total : p.item!.count}${p.cluster.badge && p.kind === 'cluster' ? ` · ${t('orbit.pending', { count: p.cluster.badge })}` : ''}`) : undefined}
                  onClick={(e) => { e.stopPropagation(); click(p) }}
                  onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.stopPropagation(); click(p) } }}
                  onPointerEnter={(e) => setHover({ id: p.id, sx: e.clientX, sy: e.clientY })}
                  onPointerMove={(e) => setHover({ id: p.id, sx: e.clientX, sy: e.clientY })}
                  onPointerLeave={() => setHover(null)}>
                  <g className="pop">
                    {selected === p.id && <circle r={p.kind === 'cluster' ? 32 : p.kind === 'item' ? 16 : 10} className="sel-ring" />}
                    {p.kind === 'cluster' && (<><circle r={24} className="body" /><circle r={24} className="ring" /><text className="count" dy="0.35em">{p.cluster.total}</text></>)}
                    {p.kind === 'cluster' && !!p.cluster.badge && (
                      <g className="sn-badge" transform="translate(19,-19)"><title>{t('orbit.pending', { count: p.cluster.badge })}</title><circle r={9} /><text dy="0.35em">{p.cluster.badge}</text></g>
                    )}
                    {p.kind === 'item' && (
                      <>
                        {!p.item!.open && p.item!.leaves.length > 0 && <circle r={11} className={`kids ${open ? 'open' : ''}`} />}
                        <circle r={22} className="hit" />
                        <circle r={6.5} className="body" />
                      </>
                    )}
                    {p.kind === 'leaf' && <circle r={4} className="body" />}
                    {p.kind !== 'cluster' && (
                      <text className={`label ${show ? '' : 'hidden'}`} x={cos * off} y={sin * off} textAnchor={anchor} dy={anchor !== 'middle' ? '0.35em' : sin > 0 ? '0.9em' : '-0.2em'}>
                        {p.label}
                        {p.kind === 'item' && !p.item!.open && p.item!.leaves.length > 0 && <tspan className="sub">{open ? '  −' : `  +${p.item!.leaves.length}`}</tspan>}
                      </text>
                    )}
                  </g>
                </g>
              )
            })}
          </svg>
        </div>
      </div>

      {/* Outside the scaled layer: the WebGL canvas measures its real size (prototype notes §7.5). */}
      <button
        type="button"
        className={`sn-core ${panelOpen ? 'on' : ''}`}
        style={{ left: cx - 140 * view.k, top: cy - 140 * view.k, width: 280 * view.k, height: 280 * view.k }}
        onClick={onTogglePanel}
        title={t('orbit.coreHint')}
        aria-label={t('orbit.core')}
        aria-expanded={panelOpen}
      >
        <SaiCore state={coreState} className="sn-core-canvas" attentive={attentive} />
      </button>
      {/* HOME-PROPOSALS-BADGE: under the orb, between its ring and the bottom part; hidden at 0. */}
      {live.proposals > 0 && (
        <button type="button" className="sn-proposals" style={{ left: cx, top: cy + 124 * view.k }} onClick={onOpenProposals}>
          {t('orbit.proposals', { count: live.proposals })}
        </button>
      )}

      {hover && hoverP && (
        <div className="sn-tip" style={{ left: hover.sx + 14, top: hover.sy + 14, ['--c' as string]: pal[hoverP.cluster.id] }}>
          <div className="t-kind">{hoverP.kind === 'cluster' ? t('orbit.part') : hoverP.cluster.label}{hoverP.kind === 'item' ? ` · ${hoverP.item!.count}` : ''}</div>
          <div className="t-label">{hoverP.label}</div>
          <div className="t-meta">{tipMeta(hoverP)}</div>
        </div>
      )}

      <aside className={`sn-insp ${sel ? 'open' : ''}`} onClick={(e) => e.stopPropagation()} aria-hidden={!sel}>
        {sel && (() => {
          const c = sel.cluster
          const list = sel.kind === 'cluster' ? c.items.map((i) => (i.count && !i.guesses ? `${i.label} · ${i.count}` : i.label)) : sel.item!.leaves
          const archived = sel.kind === 'item' ? sel.item!.archived : undefined
          if (archived) return (
            <div style={{ ['--c' as string]: pal[c.id] }}>
              <div className="i-head"><span className="i-kind">{c.label}</span><button type="button" className="i-close" onClick={() => setSelected(null)} aria-label={t('common.close')}>×</button></div>
              <h2>{sel.label}</h2>
              <div className="i-sec">{t('archived.what')}</div>
              <ul className="i-guesses">
                {archived.map((g) => (
                  <li key={g.id}>
                    <span className="g-title">{g.title}</span>
                    <span className="g-text">{t('archived.lastTouched', { date: (g.updated_at ?? '').slice(0, 10) })}</span>
                    <span className="g-acts">
                      <button type="button" disabled={deciding === g.id} onClick={() => void archive(g)}>{t('archived.archive')}</button>
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )
          const guesses = sel.kind === 'item' ? sel.item!.guesses : undefined
          if (guesses) return (
            <div style={{ ['--c' as string]: pal[c.id] }}>
              <div className="i-head"><span className="i-kind">{c.label}</span><button type="button" className="i-close" onClick={() => setSelected(null)} aria-label={t('common.close')}>×</button></div>
              <h2>{sel.label}</h2>
              <div className="i-sec">{t('guesses.what')}</div>
              {c.id === 'projects' && <div className="i-sec">{t('guesses.whereProjects')}</div>}
              <ul className="i-guesses">
                {guesses.map((g) => (
                  <li key={g.id}>
                    <span className="g-title">{g.title}</span>
                    {g.content && g.content !== g.title && <span className="g-text">{g.content}</span>}
                    <span className="g-acts">
                      <button type="button" className="primary" disabled={deciding === g.id} onClick={() => void decide(g, true)}>{t('guesses.confirm')}</button>
                      <button type="button" disabled={deciding === g.id} onClick={() => void decide(g, false)}>{t(c.id === 'projects' ? 'guesses.notProject' : 'guesses.notTrue')}</button>
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )
          return (
            <div style={{ ['--c' as string]: pal[c.id] }}>
              <div className="i-head"><span className="i-kind">{sel.kind === 'cluster' ? t('orbit.partOfSai') : c.label}</span><button type="button" className="i-close" onClick={() => setSelected(null)} aria-label={t('common.close')}>×</button></div>
              <h2>{sel.kind === 'cluster' ? c.label : sel.label}</h2>
              <p className="i-meta">{t('orbit.count', { count: sel.kind === 'cluster' ? c.total : sel.item!.count })}</p>
              {/* The prototype's labelled sections, the same for the part and each of its groups. */}
              {cardSections(c.id).map((s) => <div key={s.label} className={`i-sec ${s.how ? 'how' : ''}`}><span>{t(s.label)}</span>{t(s.text)}</div>)}
              <div className="i-sub">{t('card.inside')}</div>
              {list.length > 0 ? <ul className="i-list">{list.map((x, i) => <li key={`${i}:${x}`}>{x}</li>)}</ul> : <p className="i-empty">{t(`empty.${c.id}`)}</p>}
              <div className="i-actions">
                {sel.kind === 'cluster' && c.id === 'knowledge' && <button type="button" className="primary" onClick={onOpenKnowledge}>{t('orbit.openKnowledge')}</button>}
                {sel.kind === 'cluster' && c.id === 'sources' && <button type="button" className="primary" onClick={onOpenChat}>{t('orbit.openChats')}</button>}
                {c.id === 'experience' && <button type="button" className="primary" onClick={onOpenGrowth}>{t('orbit.openGrowth')}</button>}
                {c.id === 'skills' && <button type="button" className="primary" onClick={onOpenSkills}>{t('orbit.openSkills')}</button>}
                {sel.kind === 'item' && sel.item!.leaves.length > 0 && <button type="button" onClick={() => toggle(sel)}>{isOpen(sel) ? t('orbit.collapse') : t('orbit.expand')}</button>}
              </div>
            </div>
          )
        })()}
      </aside>

      <ViewPanel open={panelOpen} onClose={onTogglePanel} onRecenter={() => animateTo(fitView(size.w, size.h, sideCard))} theme={theme} onTheme={setTheme} />
      <RecentActivity events={live.events} palette={pal} />
    </div>
  )
}
