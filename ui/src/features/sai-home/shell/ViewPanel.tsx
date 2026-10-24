import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeProviderModels, runtimeProviders, runtimeProviderSettings, type ControlCenter } from '../../../lib/runtimeApi'
import { modelChoice } from './modelChoice'
import { PALETTES, type Theme } from './orbitTheme'
import { useToast } from './Toast'

/**
 * The View strip under the composer: theme, the model in use, and recenter (the
 * part counts are on the orb). Clicking Sai Core shows it; Sai Core again or Esc slides it away.
 */
export function ViewPanel({ open, onClose, onRecenter, theme, onTheme }: {
  open: boolean
  onClose: () => void
  onRecenter: () => void
  theme: Theme
  onTheme: (theme: Theme) => void
}) {
  const { t } = useTranslation('saiShell')
  const toast = useToast()
  const [view, setView] = useState<ControlCenter | null>(null)
  const [catalog, setCatalog] = useState<{ provider: string; models: string[] } | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!open) return
    // Capture: the composer's own Escape (clear text, hide) must not also fire.
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); onClose() } }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [open, onClose])
  // Read on each open: Settings may have changed the route meanwhile. As in Settings, the live list only for a configured route.
  useEffect(() => {
    if (!open) return
    let alive = true
    runtimeProviders().then((v) => {
      if (!alive) return
      setView(v)
      const id = (v.next_route ?? v.active)?.provider
      if (v.providers.find((p) => p.id === id)?.configured && id) {
        runtimeProviderModels(id).then((c) => alive && setCatalog({ provider: id, models: c.models })).catch(() => undefined)
      }
    }).catch(() => undefined)
    return () => { alive = false }
  }, [open])
  const choice = view ? modelChoice(view, catalog && catalog.provider === (view.next_route ?? view.active)?.provider ? catalog.models : undefined) : null

  // The same call as Settings: the runtime applies it to the next turn and checks the new model once.
  const switchModel = async (model: string) => {
    if (!choice || model === choice.model) return
    setBusy(true)
    try {
      const res = await runtimeProviderSettings(choice.provider, { model })
      setView(res)
      if (res.check && !res.check.ok) toast(t('view.modelCheckFailed', { model }))
    } catch {
      toast(t('view.modelFailed'))
    }
    setBusy(false)
  }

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
      {/* No route yet (a fresh install, the sandbox demo): the runtime names no model, so none is invented here. */}
      {view && (
        <span className="p-model">
          <span className="p-label" aria-hidden>{t('view.model')}</span>
          {choice?.options
            ? <select value={choice.model} disabled={busy} onChange={(e) => void switchModel(e.target.value)} aria-label={t('view.model')} title={`${choice.provider} · ${choice.model}`}>
                {choice.options.map((m) => <option key={m} value={m}>{m}</option>)}
              </select>
            : <output aria-label={t('view.model')} title={t(choice ? 'view.modelReadOnly' : 'view.modelNone')}>{choice?.model ?? '—'}</output>}
        </span>
      )}
      <button type="button" className="p-btn" onClick={onRecenter}>{t('view.recenter')}</button>
      <button type="button" className="p-close" aria-label={t('view.hide')} onClick={onClose}>×</button>
    </aside>
  )
}
