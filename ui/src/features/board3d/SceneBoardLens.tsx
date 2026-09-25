import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import type { SaiScene } from '../../lib/sai-docs/types'
import { SceneMapLens } from '../scene-map/SceneMapLens'
import { BlueprintLayer } from './BlueprintLayer'
import {
  BoardCanvas,
  PRESETS,
  type CameraGoal,
  type ChipLabel,
} from './BoardCanvas'
import { computeBase } from './boardBase'
import { CHIPS, chipById, PROVIDER_IDS } from './boardModel'
import type { ChipPhase } from './boardEngine'
import { useBoardLive } from './useBoardLive'
import { moduleById, moduleCounts } from '../runtime/moduleRegistry'
import './board3d.css'

// WORLD-UI-003-VERIFY-001: counts come from the registry, not the chip list.
const COUNTS = moduleCounts(CHIPS.map((c) => c.id))

/**
 * `/map` as a 3D circuit board.
 *
 * Left → right is a request's journey; chips light while a real run passes
 * through them. The architecture from the docs floats above as a separate
 * layer because it is a plan, not telemetry (see BlueprintLayer).
 */

interface Props {
  scene: SaiScene
  selectedId: string | null
  onSelect: (id: string | null) => void
  onEnter: (path: string) => void
}

const STAGE_ROWS = ['request', 'context', 'capability', 'router', 'response', 'growth'] as const

function supportsWebGL(): boolean {
  try {
    const c = document.createElement('canvas')
    return Boolean(c.getContext('webgl2') || c.getContext('webgl'))
  } catch {
    return false
  }
}

function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** "12 秒前" that ticks by itself. Kept out of BoardView on purpose: a
 *  per-second re-render of the view re-rendered the 3D canvas too, which
 *  (frameloop="demand") meant a frame every second on an idle board. */
function Ago({ iso }: { iso: string | null | undefined }) {
  const { t } = useTranslation('board')
  const now = useNow(1000)
  if (!iso) return null
  const s = Math.max(0, Math.round((now - Date.parse(iso)) / 1000))
  const when =
    s < 90 ? t('sec', { n: s }) : s < 5400 ? t('min', { n: Math.round(s / 60) }) : t('hour', { n: Math.round(s / 3600) })
  return <>{t('ago', { when })}</>
}

function useNow(ms: number): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), ms)
    return () => clearInterval(id)
  }, [ms])
  return now
}

const keyOf = (chipId: string) => chipId.replace(':', '_')

export function SceneBoardLens(props: Props) {
  const [webgl] = useState(supportsWebGL)
  const { t } = useTranslation('board')
  if (!webgl) {
    return (
      <>
        <p className="b3d__fallback">{t('fallback')}</p>
        <SceneMapLens {...props} />
      </>
    )
  }
  return <BoardView {...props} />
}

function BoardView({ scene, selectedId, onSelect, onEnter }: Props) {
  const { t } = useTranslation('board')
  const live = useBoardLive()
  const { engine, snap, system, providers, connection } = live

  const [chip, setChip] = useState<string | null>(null)
  const [layer, setLayer] = useState(0)
  const [showLabels, setShowLabels] = useState(true)
  // WORLD-UI-003: /map answers "what is Sai made of?". Lighting the board
  // from live runs is an opt-in overlay (per viewer); what THIS turn used
  // lives under Sai Core on Home.
  const [liveOverlay, setLiveState] = useState(() => {
    try {
      return localStorage.getItem('sai.map.live') === 'on'
    } catch {
      return false
    }
  })
  const setLiveOverlay = (on: boolean) => {
    setLiveState(on)
    try {
      localStorage.setItem('sai.map.live', on ? 'on' : 'off')
    } catch {
      /* storage unavailable: the toggle still works for this visit */
    }
  }
  const [goal, setGoal] = useState<CameraGoal>({ ...PRESETS.iso, nonce: 0 })
  const [reduced] = useState(prefersReducedMotion)

  const fly = useCallback((preset: keyof typeof PRESETS) => {
    setGoal((g) => ({ ...PRESETS[preset], nonce: g.nonce + 1 }))
  }, [])

  const base = useMemo(
    () => computeBase(system, providers, connection === 'down'),
    [system, providers, connection],
  )

  const cardOf = (id: string) => providers?.providers.find((p) => p.id === id)

  const labels = useMemo(() => {
    const out: Record<string, ChipLabel> = {}
    for (const c of CHIPS) {
      let sub = ''
      if (c.kind === 'provider') sub = cardOf(c.id.slice(9))?.model ?? ''
      else if (c.id.startsWith('store:') || c.id === 'events') {
        const s = system?.stores.find((x) => x.id === (c.id === 'events' ? 'events' : c.id.slice(6)))
        sub = s ? String(s.count) : ''
      } else if (c.id === 'loop' && system) sub = t(`loop.${system.loop.state}`)
      else if (c.id === 'runtime' && system?.runtime.port) sub = `:${system.runtime.port}`
      out[c.id] = { name: t(`chip.${keyOf(c.id)}`), sub }
    }
    return out
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [t, system, providers])

  const captions = useMemo(
    () => [
      { id: 'stores', x: -6.5, z: -7.6, text: t('cap.stores') },
      { id: 'engines', x: 6.4, z: -7.6, text: t('cap.engines') },
      { id: 'processes', x: -8.6, z: 7.6, text: t('cap.processes') },
    ],
    [t],
  )

  function selectChip(id: string | null) {
    setChip(id)
    if (id) {
      onSelect(null)
      const c = chipById.get(id)
      if (c) {
        setGoal((g) => ({
          // long lens (MAP-3D-002): stand further back for the same framing
          pos: [c.x, 12.5, c.z + 15],
          target: [c.x, 0, c.z],
          nonce: g.nonce + 1,
        }))
      }
    }
  }

  function selectBlueprint(id: string | null) {
    if (id) setChip(null)
    onSelect(id)
  }

  function setLevel(v: number) {
    if (layer === 0 && v > 0) fly('layers')
    else if (layer > 0 && v === 0) fly('iso')
    setLayer(v)
  }

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && chip) setChip(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [chip])

  const mode = connection === 'down' ? 'down' : connection === 'connecting' ? 'connecting' : snap.mode
  const last = snap.lastRun
  const cur = snap.current

  const engineName = (id?: string) => (id && PROVIDER_IDS.some((p) => p === id) ? t(`chip.provider_${id}`) : (id ?? ''))

  const activeEngines = PROVIDER_IDS.filter((p) => (snap.phases[`provider:${p}`] ?? 'idle') !== 'idle')

  return (
    <div className="b3d" role="region" aria-label={t('viewAria')}>
      <BoardCanvas
        engine={engine}
        snap={snap}
        base={base}
        labels={labels}
        captions={captions}
        selected={chip}
        onSelect={(id) => selectChip(id)}
        goal={goal}
        showLabels={showLabels}
        reduced={reduced}
        live={liveOverlay}
      >
        <BlueprintLayer
          scene={scene}
          level={layer}
          selectedId={selectedId}
          onSelect={selectBlueprint}
          onEnter={onEnter}
          showLabels={showLabels}
        />
      </BoardCanvas>

      {/* status strip */}
      <div className="b3d__panel b3d__status" aria-live="polite">
        {!liveOverlay && (
          <div className="b3d__status-main">
            <strong>{t('structure.title')}</strong>
            <span className="b3d__muted">
              {t('structure.sub', { total: COUNTS.total, standalone: COUNTS.standalone })}
            </span>
          </div>
        )}
        {liveOverlay && (
        <div className="b3d__status-main">
          <span className={`b3d__dot is-${mode}`} aria-hidden />
          <strong>{t(`status.${mode}`)}</strong>
          {(mode === 'live' || mode === 'replay') && cur && (
            <span className="b3d__muted">
              {t(`chip.${keyOf(cur.chip)}`)}
              {cur.meta.provider && !cur.chip.startsWith('provider:') && ` · ${engineName(cur.meta.provider)}`}
              {cur.meta.model && ` · ${cur.meta.model}`}
            </span>
          )}
          {mode === 'idle' && (
            <span className="b3d__muted">
              {last ? (
                <>
                  {t('lastRun')} <Ago iso={last.endedAt ?? last.startedAt} />
                  {(last.provider ? ` · ${engineName(last.provider)}` : '') +
                    (last.model ? ` ${last.model}` : '') +
                    (last.latencyMs ? ` · ${Math.round(last.latencyMs)} ms` : '') +
                    (last.failed ? ` · ${t('failedRun')}` : last.degraded ? ` · ${t('fellBack')}` : '')}
                </>
              ) : (
                t('noRun')
              )}
            </span>
          )}
          <button
            type="button"
            className="b3d__btn"
            disabled={!last || snap.mode !== 'idle'}
            onClick={() => engine.replay(performance.now())}
            title={t('replayHint')}
          >
            ↻ {t('replay')}
          </button>
        </div>
        )}
        <div className="b3d__procs">
          <span>
            <i className={`b3d__led is-${system ? 'ok' : connection === 'down' ? 'bad' : 'off'}`} />
            {t('runtimeLabel')} {system ? t('up') : connection === 'down' ? t('down') : '…'}
          </span>
          <span>
            <i
              className={`b3d__led is-${
                system?.loop.state === 'RUNNING' ? 'ok' : system?.loop.state === 'STALE' ? 'warn' : 'off'
              }`}
            />
            {t('loopLabel')} {system ? t(`loop.${system.loop.state}`) : '…'}
          </span>
        </div>
      </div>

      {/* stage list — runtime, so only with the live overlay on */}
      {liveOverlay && (
      <aside className="b3d__panel b3d__stages" aria-label={t('stages')}>
        <h3>{t('stages')}</h3>
        <ol>
          {STAGE_ROWS.map((id) => {
            const phase: ChipPhase = snap.phases[id] ?? 'idle'
            return (
              <li key={id}>
                <button
                  type="button"
                  className={`b3d__row is-${phase}${chip === id ? ' is-open' : ''}`}
                  onClick={() => selectChip(id)}
                >
                  <i className={`b3d__led is-${phase}`} aria-hidden />
                  <span>{t(`chip.${id}`)}</span>
                  <em>{t(`phase.${phase}`)}</em>
                </button>
                {id === 'router' && activeEngines.length > 0 && (
                  <div className="b3d__engines" aria-label={t('engines')}>
                    {activeEngines.map((p) => {
                      const ph = snap.phases[`provider:${p}`] ?? 'idle'
                      return (
                        <button
                          type="button"
                          key={p}
                          className={`b3d__pill is-${ph}`}
                          onClick={() => selectChip(`provider:${p}`)}
                        >
                          {t(`chip.provider_${p}`)} · {t(`phase.${ph}`)}
                        </button>
                      )
                    })}
                  </div>
                )}
              </li>
            )
          })}
        </ol>
      </aside>
      )}

      {chip && (
        <ChipDetail
          chipId={chip}
          phase={snap.phases[chip] ?? 'idle'}
          onClose={() => setChip(null)}
          engine={engine}
          system={system}
          card={chip.startsWith('provider:') ? cardOf(chip.slice(9)) : undefined}
        />
      )}

      {/* controls */}
      <div className="b3d__panel b3d__bar">
        <div className="b3d__group" role="group" aria-label="view">
          {(['iso', 'top', 'side'] as const).map((v) => (
            <button key={v} type="button" className="b3d__btn" onClick={() => fly(v)}>
              {t(`view.${v}`)}
            </button>
          ))}
        </div>
        <label className="b3d__slider" title={t('layerHint')}>
          <span>{t('layer')}</span>
          <input
            type="range"
            min={0}
            max={100}
            value={Math.round(layer * 100)}
            onChange={(e) => setLevel(Number(e.target.value) / 100)}
          />
        </label>
        <label className="b3d__check">
          <input type="checkbox" checked={showLabels} onChange={(e) => setShowLabels(e.target.checked)} />
          {t('labels')}
        </label>
        <label className="b3d__check" title={t('structure.liveHint')}>
          <input type="checkbox" checked={liveOverlay} onChange={(e) => setLiveOverlay(e.target.checked)} />
          {t('structure.live')}
        </label>
        {liveOverlay && (
        <div className="b3d__legend" aria-hidden>
          {(['idle', 'active', 'done', 'failed', 'degraded'] as const).map((p) => (
            <span key={p}>
              <i className={`b3d__led is-${p}`} />
              {t(`legend.${p}`)}
            </span>
          ))}
        </div>
        )}
      </div>
      <p className="b3d__foot">
        {liveOverlay
          ? t('footnote')
          : [
              t('structure.foot'),
              ...COUNTS.nested.map((m) =>
                t('structure.nested', {
                  module: t(m.labelKey),
                  parent: t(moduleById.get(m.parent!)?.labelKey ?? m.parent!),
                }),
              ),
            ].join(' ')}
      </p>
    </div>
  )
}

function ChipDetail({
  chipId,
  phase,
  onClose,
  engine,
  system,
  card,
}: {
  chipId: string
  phase: ChipPhase
  onClose: () => void
  engine: ReturnType<typeof useBoardLive>['engine']
  system: ReturnType<typeof useBoardLive>['system']
  card: NonNullable<ReturnType<typeof useBoardLive>['providers']>['providers'][number] | undefined
}) {
  const { t } = useTranslation('board')
  const now = useNow(1000)
  const def = chipById.get(chipId)
  const meta = engine.metaOf(chipId)
  const rows: [string, string][] = []

  const fmtMs = (n?: number | null) => (n == null ? '—' : `${Math.round(n)} ms`)
  const dur = (s?: number | null) =>
    s == null ? '—' : s < 90 ? t('sec', { n: s }) : s < 5400 ? t('min', { n: Math.round(s / 60) }) : t('hour', { n: Math.round(s / 3600) })
  const time = (iso?: string | null) => (iso ? new Date(iso).toLocaleTimeString() : '—')

  rows.push([t('field.state'), t(`phase.${phase}`)])

  if (def?.kind === 'provider') {
    if (card) {
      rows.push([t('field.health'), t(`health.${card.health}`)])
      rows.push([t('field.model'), card.model])
      rows.push([t('field.enabled'), card.enabled ? t('field.on') : t('field.off')])
      const r = card.route
      if (r) {
        rows.push([t('field.latency'), fmtMs(r.last_latency_ms)])
        if (r.last_error_category) {
          rows.push([t('field.error'), r.last_error_category])
          if (r.last_provider_error_code) rows.push([t('field.native'), r.last_provider_error_code])
        }
        if (r.cooldown_until) rows.push([t('field.cooldown'), time(r.cooldown_until)])
      }
    }
    if (meta?.errorCode) rows.push([t('field.lastEvent'), meta.errorCode])
  } else if (def?.kind === 'store') {
    const id = chipId === 'events' ? 'events' : chipId.slice(6)
    const s = system?.stores.find((x) => x.id === id)
    if (s) {
      rows.push([t('field.state'), t(`store.${s.state}`)])
      rows.push([t('field.count'), String(s.count)])
    }
  } else if (chipId === 'runtime' && system) {
    rows.push([t('field.pid'), String(system.runtime.pid ?? '—')])
    rows.push([t('field.uptime'), dur(system.runtime.uptime_s)])
    if (system.runtime.git_commit) rows.push([t('field.commit'), system.runtime.git_commit])
  } else if (chipId === 'loop' && system) {
    const l = system.loop
    rows.push([t('field.state'), t(`loop.${l.state}`)])
    if (l.ticks != null) rows.push([t('field.ticks'), String(l.ticks)])
    if (l.last_tick_at) rows.push([t('field.lastTick'), `${dur(Math.round((now - Date.parse(l.last_tick_at)) / 1000))}`])
    if (l.active_universe) rows.push([t('field.universe'), l.active_universe])
  } else if (meta) {
    if (meta.provider) rows.push([t('field.engine'), meta.provider])
    if (meta.model) rows.push([t('field.model'), meta.model])
    if (meta.latencyMs != null) rows.push([t('field.latency'), fmtMs(meta.latencyMs)])
  }

  const nativeMsg = card?.route?.last_safe_error_message
  // Ids contain ':' (provider:qwen), which i18next reads as a namespace, so
  // every key is built from keyOf(). Engines share one description.
  const key = keyOf(chipId)
  const desc = t(`desc.${key}`, {
    defaultValue: def?.kind === 'provider' ? t('desc.engine') : '',
  })

  return (
    <aside className="b3d__panel b3d__detail">
      <header>
        <div>
          <p className="b3d__eyebrow">{def?.kind}</p>
          <h3>{t(`chip.${keyOf(chipId)}`)}</h3>
        </div>
        <button type="button" onClick={onClose} aria-label="close">
          ×
        </button>
      </header>
      {desc && <p className="b3d__desc">{desc}</p>}
      <dl className="b3d__meta">
        {rows.map(([k, v], i) => (
          <div key={`${k}-${i}`}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      {nativeMsg && card?.route?.health !== 'AVAILABLE' && <p className="b3d__native">{nativeMsg}</p>}
      {def?.kind === 'provider' && (
        <Link className="b3d__link" to="/settings">
          {t('settingsLink')} →
        </Link>
      )}
    </aside>
  )
}
