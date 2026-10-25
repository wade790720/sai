import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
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
  const unverified = !!choice?.unverified

  // While the badge shows: read the route every 2 s; the next real turn makes it AVAILABLE (or failed) and the badge goes.
  useEffect(() => {
    if (!open || !unverified) return
    const id = window.setInterval(() => { runtimeProviders().then(setView).catch(() => undefined) }, 2000)
    return () => window.clearInterval(id)
  }, [open, unverified])

  // MODEL-CHAIN-001: "qwen · deepseek-v4-pro (chain 2/4)" when the route is a chain.
  const chainText = choice?.chain ? t('view.chain', { provider: choice.provider, model: choice.model, ...choice.chain }) : null
  // check: false — saved only, never a test request: no click on Home spends money. Settings keeps its explicit test.
  const switchModel = async (model: string) => {
    if (!choice || model === choice.model) return
    setBusy(true)
    try {
      setView(await runtimeProviderSettings(choice.provider, { model, check: false }))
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
          <span className="p-model-col">
            <span className="p-model-row">
              {choice?.options
                ? <select value={choice.model} disabled={busy} onChange={(e) => void switchModel(e.target.value)} aria-label={t('view.model')} title={chainText ?? `${choice.provider} · ${choice.model}`}>
                    {choice.options.map((m) => <option key={m} value={m}>{m === choice.model && chainText ? chainText : m}</option>)}
                  </select>
                : <output aria-label={t('view.model')} title={t(choice ? 'view.modelReadOnly' : 'view.modelNone')}>{choice?.model ?? '—'}</output>}
              {unverified && <span className="p-unverified" role="status" title={t('view.unverifiedHint')}>{t('view.unverified')}</span>}
            </span>
            {/* Provider and route order are changed only in Settings. */}
            <Link className="p-more" to="/settings">{t('view.more')}</Link>
          </span>
        </span>
      )}
      <button type="button" className="p-btn" onClick={onRecenter}>{t('view.recenter')}</button>
      <button type="button" className="p-close" aria-label={t('view.hide')} onClick={onClose}>×</button>
    </aside>
  )
}
