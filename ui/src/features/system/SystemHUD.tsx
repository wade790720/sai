import { Pause, Play } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { ObservationState, UniverseId } from '../../types/sai'

interface SystemHUDProps {
  online: boolean
  activeUniverse: UniverseId
  observation: ObservationState
  modelName: string
  view: 'map' | 'activity' | 'memory'
  onView: (v: 'map' | 'activity' | 'memory') => void
  onPause: () => void
}

export function SystemHUD({
  online,
  activeUniverse,
  observation,
  modelName,
  view,
  onView,
  onPause,
}: SystemHUDProps) {
  const universe = activeUniverse.charAt(0).toUpperCase() + activeUniverse.slice(1)

  return (
    <>
      <div className="sai-hud sai-hud--tl">
        <div className="sai-hud__brand">
          <span className="sai-hud__name">SAI</span>
          <span className="sai-hud__status">
            <span className={`sai-hud__dot ${online ? 'on' : 'off'}`} />
            {online ? 'ONLINE' : 'OFFLINE'}
            <span className="sai-hud__demo">DEMO</span>
          </span>
          <Link to="/docs" className="sai-hud__docs" title="Living Documentation">
            DOCS
          </Link>
          <Link to="/map" className="sai-hud__docs" title="Semantic zoom architecture explorer">
            ZOOM
          </Link>
          <Link to="/knowledge" className="sai-hud__docs" title="3D Knowledge Universe">
            KNOW
          </Link>
        </div>
        <div className="sai-hud__views" role="tablist" aria-label="View">
          {(['map', 'activity', 'memory'] as const).map((v) => (
            <button
              key={v}
              type="button"
              role="tab"
              aria-selected={view === v}
              className={view === v ? 'is-active' : ''}
              onClick={() => onView(v)}
              disabled={v !== 'map'}
              title={v !== 'map' ? '尚未開放' : v}
            >
              {v}
              {v !== 'map' && <em>soon</em>}
            </button>
          ))}
        </div>
      </div>

      <div className="sai-hud sai-hud--tr">
        <Instrument label="Active Universe" value={universe} />
        <Instrument label="Status" value={observation} accent />
        <Instrument label="Model" value={`${modelName} · Demo`} />
        <button
          type="button"
          className="sai-hud__icon"
          onClick={onPause}
          title={observation === 'paused' ? 'Resume' : 'Pause'}
          aria-label={observation === 'paused' ? 'Resume' : 'Pause'}
        >
          {observation === 'paused' ? <Play size={14} /> : <Pause size={14} />}
        </button>
      </div>
    </>
  )
}

function Instrument({
  label,
  value,
  accent,
}: {
  label: string
  value: string
  accent?: boolean
}) {
  return (
    <div className="sai-instrument">
      <span>{label}</span>
      <strong className={accent ? 'accent' : ''}>{value}</strong>
    </div>
  )
}
