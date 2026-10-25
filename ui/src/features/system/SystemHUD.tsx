import { Pause, Play } from 'lucide-react'
import { useTranslation } from 'react-i18next'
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
  const { t } = useTranslation('common')
  const universe = activeUniverse.charAt(0).toUpperCase() + activeUniverse.slice(1)
  const pauseLabel = observation === 'paused' ? t('hud.resume') : t('hud.pause')

  const viewLabels = {
    map: t('hud.viewMap'),
    activity: t('hud.viewActivity'),
    memory: t('hud.viewMemory'),
  } as const

  return (
    <>
      <div className="sai-hud sai-hud--tl">
        <div className="sai-hud__brand">
          <span className="sai-hud__name">{t('app.name')}</span>
          <span className="sai-hud__status">
            <span className={`sai-hud__dot ${online ? 'on' : 'off'}`} />
            {online ? t('hud.online') : t('hud.offline')}
            <span className="sai-hud__demo">{t('hud.demo')}</span>
          </span>
          <Link to="/settings" className="sai-hud__docs" title="AI 引擎">
            Engines
          </Link>
          {/* The /docs portal exists in a dev build only (DEV-DOCS-PORTAL-001). */}
          {import.meta.env.DEV && (
            <Link to="/docs" className="sai-hud__docs" title={t('nav.docsTitle')}>
              {t('nav.docs')}
            </Link>
          )}
          <Link to="/map" className="sai-hud__docs" title={t('nav.zoomTitle')}>
            {t('nav.zoom')}
          </Link>
          <Link to="/knowledge" className="sai-hud__docs" title={t('nav.knowTitle')}>
            {t('nav.know')}
          </Link>
        </div>
        <div className="sai-hud__views" role="tablist" aria-label={t('hud.view')}>
          {(['map', 'activity', 'memory'] as const).map((v) => (
            <button
              key={v}
              type="button"
              role="tab"
              aria-selected={view === v}
              className={view === v ? 'is-active' : ''}
              onClick={() => onView(v)}
              disabled={v !== 'map'}
              title={v !== 'map' ? t('hud.notOpen') : viewLabels[v]}
            >
              {viewLabels[v]}
              {v !== 'map' && <em>{t('hud.soon')}</em>}
            </button>
          ))}
        </div>
      </div>

      <div className="sai-hud sai-hud--tr">
        <Instrument label={t('hud.activeUniverse')} value={universe} />
        <Instrument label={t('hud.status')} value={observation} accent />
        <Instrument label={t('hud.model')} value={t('hud.modelDemo', { name: modelName })} />
        <button
          type="button"
          className="sai-hud__icon"
          onClick={onPause}
          title={pauseLabel}
          aria-label={pauseLabel}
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
