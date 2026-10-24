import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { PALETTES, type Theme } from './orbitTheme'

/**
 * The View strip under the composer: theme and recenter only (the part counts
 * are on the orb). Clicking Sai Core shows it; Sai Core again or Esc slides it away.
 */
export function ViewPanel({ open, onClose, onRecenter, theme, onTheme }: {
  open: boolean
  onClose: () => void
  onRecenter: () => void
  theme: Theme
  onTheme: (theme: Theme) => void
}) {
  const { t } = useTranslation('saiShell')
  useEffect(() => {
    if (!open) return
    // Capture: the composer's own Escape (clear text, hide) must not also fire.
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); onClose() } }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [open, onClose])
  return (
    <aside className={`sn-panel ${open ? 'open' : ''}`} aria-label={t('view.title')} aria-hidden={!open} inert={!open}>
      <span className="p-label">{t('view.theme')}</span>
      <div className="p-themes" role="radiogroup" aria-label={t('view.theme')}>
        {(Object.keys(PALETTES) as Theme[]).map((th) => (
          <button type="button" key={th} role="radio" aria-checked={theme === th} className={theme === th ? 'on' : ''} onClick={() => onTheme(th)}>
            <span className="sw">{Object.values(PALETTES[th]).map((c) => <i key={c} style={{ background: c }} />)}</span>
            <span className="nm">{t(`theme.${th}`)}</span>
          </button>
        ))}
      </div>
      <button type="button" className="p-btn" onClick={onRecenter}>{t('view.recenter')}</button>
      <button type="button" className="p-close" aria-label={t('view.hide')} onClick={onClose}>×</button>
    </aside>
  )
}
