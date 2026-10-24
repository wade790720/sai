import { useTranslation } from 'react-i18next'
import type { SaiCoreState } from '../../home/coreStateParams'
import type { Cluster } from './HomeOrbit'
import { PALETTES, type Theme } from './orbitTheme'
import type { PartId } from './useHomeLive'

/** The View panel. The model name appears here and nowhere else on the main screen. */
export function ViewPanel({ open, onClose, coreState, model, clusters, palette, selectedPart, onFocusPart, onRecenter, theme, onTheme }: {
  open: boolean
  onClose: () => void
  coreState: SaiCoreState
  model: { provider: string; model: string } | null
  clusters: Cluster[]
  palette: Record<PartId, string>
  selectedPart: PartId | null
  onFocusPart: (id: PartId) => void
  onRecenter: () => void
  theme: Theme
  onTheme: (theme: Theme) => void
}) {
  const { t } = useTranslation('saiShell')
  return (
    <aside className={`sn-panel ${open ? 'open' : ''}`} aria-label={t('view.title')} aria-hidden={!open} inert={!open}>
      <div className="p-head"><span>{t('view.title')}</span><button type="button" aria-label={t('view.hide')} onClick={onClose}>×</button></div>

      <div className="p-label">{t('view.coreState')}</div>
      <div className={`p-state is-${coreState}`}><i />{t(`core.${coreState}`)}</div>

      <div className="p-label">{t('view.model')}</div>
      {model ? (
        <div className="p-model"><i /><span>{model.provider}</span><b>{model.model}</b></div>
      ) : (
        <p className="p-empty">{t('view.noModel')}</p>
      )}

      <div className="p-label">{t('view.parts')}</div>
      <div className="p-parts">
        {clusters.map((c) => (
          <button type="button" key={c.id} style={{ ['--c' as string]: palette[c.id] }} className={selectedPart === c.id ? 'on' : ''} onClick={() => onFocusPart(c.id)}>
            <i />{c.label}<span>{c.total}</span>
          </button>
        ))}
      </div>
      <button type="button" className="p-btn" onClick={onRecenter}>{t('view.recenter')}</button>

      <div className="p-label">{t('view.theme')}</div>
      <div className="p-themes" role="radiogroup" aria-label={t('view.theme')}>
        {(Object.keys(PALETTES) as Theme[]).map((th) => (
          <button type="button" key={th} role="radio" aria-checked={theme === th} className={theme === th ? 'on' : ''} onClick={() => onTheme(th)}>
            <span className="sw">{Object.values(PALETTES[th]).map((c) => <i key={c} style={{ background: c }} />)}</span>
            <span className="nm">{t(`theme.${th}`)}</span>
            {theme === th && <em>{t('view.inUse')}</em>}
          </button>
        ))}
      </div>
      <p className="p-hint">{t('view.hint')}</p>
    </aside>
  )
}
