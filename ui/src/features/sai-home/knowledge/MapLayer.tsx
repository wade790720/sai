import { memo, useMemo, type ReactNode } from 'react'
import type { TFunction } from 'i18next'
import { trunc, X_CLAIM, X_EV, X_SRC, type GEdge, type GNode, type Scene } from './scenes'

interface MapProps {
  scene: Scene
  sceneKey: string
  /** 'morph': entered by the continuous zoom; the scene skips its own enter animation. */
  dir: 'in' | 'out' | 'morph'
  focusId: string | null
  selected: string | null
  lod: number
  onNode: (n: GNode) => void
  onHover: (h: { id: string; sx: number; sy: number } | null) => void
  t: TFunction
}

const polar = (r: number, a: number) => ({ x: r * Math.cos(a), y: r * Math.sin(a) })
const arc = (r: number, a0: number, a1: number) => {
  const p = polar(r, a0), q = polar(r, a1)
  return `M${p.x},${p.y} A${r},${r} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${q.x},${q.y}`
}

/** Memoised so pan and zoom (a parent CSS transform) never re-render the SVG (V2 renderer). */
export const MapLayer = memo(function MapLayer({ scene, sceneKey, dir, focusId, selected, lod, onNode, onHover, t }: MapProps) {
  const adj = useMemo(() => {
    const m = new Map<string, Set<string>>()
    for (const e of scene.edges) {
      if (!m.has(e.from)) m.set(e.from, new Set())
      if (!m.has(e.to)) m.set(e.to, new Set())
      m.get(e.from)!.add(e.to)
      m.get(e.to)!.add(e.from)
    }
    return m
  }, [scene])
  const lit = useMemo(() => {
    if (!focusId) return null
    const s = new Set<string>([focusId])
    adj.get(focusId)?.forEach((x) => s.add(x))
    return s
  }, [focusId, adj])
  const edgeDim = (e: GEdge) => !!lit && !(lit.has(e.from) && lit.has(e.to))
  const y0 = scene.bounds[1]

  return (
    <svg className="k2-svg" viewBox="-2000 -2000 4000 4000" width={4000} height={4000} role="group" aria-label={t('label')}>
      <g key={sceneKey} className={`k2-scene enter-${dir}`}>
        {scene.rings.map((r) => (
          <g key={r.r} className={`k2-ring ${r.dashed ? 'dashed' : ''}`}>
            <circle r={r.r} />
            {r.label && (
              <>
                <path id={`sn-k-ring-${r.r}`} d={arc(r.r + 10, -Math.PI / 2 - 0.9, -Math.PI / 2 + 0.9)} fill="none" />
                <text className="ring-label"><textPath href={`#sn-k-ring-${r.r}`} startOffset="50%" textAnchor="middle">{t(`rings.${r.label}`)}</textPath></text>
              </>
            )}
          </g>
        ))}

        {sceneKey.startsWith('concept:') && (
          <g className="k2-col-heads">
            {([[X_CLAIM, 'claims'], [X_EV, 'evidence'], [X_SRC, 'sources']] as const).map(([x, k]) => (
              <text key={k} x={x} y={y0 + 40} textAnchor="middle">{t(`headers.${k}`)}</text>
            ))}
            {!scene.nodes.some((n) => n.kind === 'claim' || n.kind === 'evidence') && <text x={X_CLAIM} y={4} textAnchor="middle" className="k2-empty-col">{t('headers.noClaims')}</text>}
          </g>
        )}

        <g className="k2-edges">
          {scene.edges.map((e) => (
            <path key={e.id} d={e.d} className={`edge e-${e.kind} st-${e.status ?? ''} ${edgeDim(e) ? 'dim' : lit ? 'lit' : ''}`} style={e.color ? { ['--c' as string]: e.color } : undefined}>
              {e.title && <title>{e.title}</title>}
            </path>
          ))}
        </g>

        {scene.nodes.map((n, i) => (
          <NodeView key={n.id} n={n} i={i} dimmed={!!lit && !lit.has(n.id)} selected={selected === n.id} showLabel={lod >= 1 || !!lit?.has(n.id)} onNode={onNode} onHover={onHover} t={t} />
        ))}
      </g>
    </svg>
  )
})

function NodeView({ n, i, dimmed, selected, showLabel, onNode, onHover, t }: {
  n: GNode; i: number; dimmed: boolean; selected: boolean; showLabel: boolean
  onNode: (n: GNode) => void; onHover: MapProps['onHover']; t: TFunction
}) {
  if (n.kind === 'core') return null
  const interactive = n.kind !== 'tag'
  const hover = (e: React.PointerEvent) => onHover({ id: n.id, sx: e.clientX, sy: e.clientY })
  const cls = ['k2-node', `k-${n.kind}`, n.state ? `s-${n.state}` : '', ...(n.flags ?? []).map((f) => `f-${f}`), dimmed ? 'dim' : '', selected ? 'sel' : '', n.navigable ? 'nav' : ''].join(' ')
  const name = n.kind === 'excerpt' ? `${t('kinds.excerpt')}: ${trunc(n.label, 80)}` : `${t(`kinds.${n.kind}`)}: ${n.label}${n.state && n.kind !== 'domain' ? ` · ${t(`states.${n.state}`)}` : ''}`
  return (
    <g
      transform={`translate(${n.x},${n.y})`}
      data-id={n.id}
      className={cls}
      style={{ ['--c' as string]: n.color, ['--d' as string]: `${Math.min(i, 40) * 14}ms` }}
      tabIndex={interactive ? 0 : undefined}
      role={interactive ? 'button' : undefined}
      aria-label={interactive ? name : undefined}
      onClick={interactive ? (e) => { e.stopPropagation(); onNode(n) } : undefined}
      onKeyDown={interactive ? (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.stopPropagation(); onNode(n) } } : undefined}
      onPointerEnter={interactive ? hover : undefined}
      onPointerMove={interactive ? hover : undefined}
      onPointerLeave={interactive ? () => onHover(null) : undefined}
    >
      <g className="pop">{shape(n, selected, showLabel, t)}</g>
    </g>
  )
}

function radialLabel(n: GNode, off: number, show: boolean) {
  const a = n.angle ?? 0
  const deg = (a * 180) / Math.PI
  const flip = Math.cos(a) < -0.001
  return (
    <text className={`label ${show ? '' : 'hidden'}`} transform={`rotate(${flip ? deg + 180 : deg})`} x={flip ? -off : off} textAnchor={flip ? 'end' : 'start'} dy="0.35em">
      {n.label}
    </text>
  )
}

function centredLines(lines: string[], y0: number, cls = 'in-label', lh = 15) {
  return lines.map((l, j) => <text key={j} className={cls} y={y0 + (j - (lines.length - 1) / 2) * lh} dy="0.35em" textAnchor="middle">{l}</text>)
}

function shape(n: GNode, selected: boolean, showLabel: boolean, t: TFunction): ReactNode {
  const r = n.r ?? 10
  const w = n.w ?? 0, h = n.h ?? 0
  const sel = selected && n.w === undefined ? <circle r={r + 8} className="sel-ring" /> : null
  const selRect = selected && n.w !== undefined ? <rect x={-w / 2 - 5} y={-h / 2 - 5} width={w + 10} height={h + 10} rx={10} className="sel-ring" /> : null

  switch (n.kind) {
    case 'domain': {
      const total = (n.donut ?? []).reduce((s, d) => s + d.value, 0) || 1
      let a = -Math.PI / 2
      const gap = 0.05
      return (
        <>
          {sel}
          <circle r={r} className="body" />
          {(n.donut ?? []).map((d) => {
            const span = (d.value / total) * Math.PI * 2
            const p = d.value ? <path key={d.color} d={arc(r + 6, a + gap / 2, a + Math.max(span - gap / 2, gap))} className="donut" style={{ stroke: d.color }} /> : null
            a += span
            return p
          })}
          {centredLines(n.lines ?? [n.label], -7)}
          <text className="in-sub" y={(n.lines?.length ?? 1) * 8 + 5} dy="0.35em" textAnchor="middle">{n.sub}</text>
        </>
      )
    }
    case 'more':
      if (n.w !== undefined) {
        return (
          <>
            {selRect}
            <rect x={-w / 2} y={-h / 2} width={w} height={h} rx={h / 2} className="pill more" />
            <text className="pill-label" textAnchor="middle" dy="0.35em">{n.label}</text>
          </>
        )
      }
      return (
        <>
          {sel}
          <circle r={r} className="body" />
          {n.labelMode === 'radial' ? radialLabel(n, r + 10, true) : centredLines([n.label], 0, 'in-sub')}
        </>
      )
    case 'concept': {
      if (n.w !== undefined) {
        return (
          <>
            {selRect}
            <rect x={-w / 2} y={-h / 2} width={w} height={h} rx={h / 2} className="pill" />
            <circle cx={-w / 2 + 14} r={4.5} className="body" />
            <text className="pill-label" x={-w / 2 + 26} dy="0.35em">{trunc(n.label, 20)}</text>
            {n.sub && <text className="pill-sub" x={w / 2 - 10} dy="0.35em" textAnchor="end">{n.sub.toLowerCase().replace(/_/g, ' ')}</text>}
          </>
        )
      }
      const flags = n.flags ?? []
      return (
        <>
          {sel}
          {n.state === 'confirmed' && <circle r={r + 4.5} className="confirm-ring" />}
          <circle r={r} className="body" />
          {flags.includes('gaps') && <circle cx={r * 0.8} cy={-r * 0.8} r={3} className="flag-gaps" />}
          {n.labelMode === 'inside' && centredLines(n.lines ?? [n.label], 0, 'in-label dark')}
          {n.labelMode === 'radial' && radialLabel(n, r + 10, showLabel)}
        </>
      )
    }
    case 'claim':
      return (
        <>
          {selRect}
          <rect x={-w / 2} y={-h / 2} width={w} height={h} rx={8} className="card" />
          {(n.lines ?? []).map((l, j) => <text key={j} className="card-text" x={-w / 2 + 14} y={-h / 2 + 23 + j * 16}>{l}</text>)}
          {[...(n.flags ?? []), ...(n.state === 'candidate' ? ['candidate'] : [])].map((f, j) => (
            <text key={f} className={`card-flag fl-${f}`} x={w / 2 - 4} y={-h / 2 - 7 - j * 13} textAnchor="end">{f === 'candidate' ? t('states.candidate') : t(`flags.${f}`)}</text>
          ))}
        </>
      )
    case 'evidence':
      return (
        <>
          {selRect}
          <rect x={-w / 2} y={-h / 2} width={w} height={h} rx={h / 2} className="pill ev" />
          <circle cx={-w / 2 + 12} r={3.5} className="ev-dot" />
          <text className="pill-label" x={-w / 2 + 22} dy="0.35em">{t(`stance.${n.label}`, { defaultValue: n.label.toLowerCase() })}</text>
          <text className="pill-sub" x={w / 2 - 10} dy="0.35em" textAnchor="end">{trunc(n.sub ?? '', 14)}</text>
        </>
      )
    case 'source':
      return (
        <>
          {selRect}
          <rect x={-w / 2} y={-h / 2} width={w} height={h} rx={6} className="card src" />
          <text className="pill-label" x={-w / 2 + 12} dy="0.35em">{trunc(n.label, 32)}</text>
        </>
      )
    case 'excerpt':
      return (
        <>
          {selRect}
          <rect x={-w / 2} y={-h / 2} width={w} height={h} rx={8} className="card hl" />
          <rect x={-w / 2} y={-h / 2} width={4} height={h} rx={2} className="hl-bar" />
          {(n.lines ?? []).map((l, j) => <text key={j} className="hl-quote" x={-w / 2 + 16} y={-h / 2 + 21 + j * 15}>{l}</text>)}
          <text className="hl-src" x={-w / 2 + 16} y={h / 2 - 10}>{n.sub}</text>
          <circle cx={w / 2 - 12} cy={-h / 2 + 12} r={4} className={`hl-intent i-${n.state}`} />
        </>
      )
    case 'tag':
      if (n.label.startsWith('hdr:')) return <text className={`k2-hdr ${n.label === 'hdr:yours' ? 'amber' : ''}`} textAnchor="middle" dy="0.35em">{t(`headers.${n.label.slice(4)}`)}</text>
      if (n.label.startsWith('amber:')) return <text className="k2-hdr amber" textAnchor="middle" dy="0.35em">{n.label.slice(6)}</text>
      return null
    default:
      return null
  }
}
