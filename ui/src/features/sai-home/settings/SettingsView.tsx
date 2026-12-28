import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LanguageSwitcher } from '../../../i18n/LanguageSwitcher'
import type { ProviderCard } from '../../../lib/runtimeApi'
import { DEV_MODE } from '../../../lib/devMode'
import { ProviderControl } from '../../settings/ProviderControl'
import { useToast } from '../../../components/useToast'
import { DATA_NOTE_IDS, isKeyId, saveModelKey, type KeyId } from './modelKeys'
import { Panel, Stack } from '../../../components/layout'
import { Button } from '../../../components/Button'
import { Input } from '../../../components/Input'
import { Link } from '../../../components/Link'
import { ArchiveFolder } from './ArchiveFolder'
import { DataSkips } from './DataSkips'
import { driveArrival } from './driveArrival'
import { EraseData } from './EraseData'
import { GoogleDriveSource } from './GoogleDriveSource'
import { OutboundSwitches } from './OutboundSwitches'
import { providerName } from '../../../lib/engineName'
import './sai-setup.css'

type KeyCard = ProviderCard & { id: KeyId }

// DEV-DOCS-PORTAL-001: a static condition, so a production build drops it.
const EditorSetting = DEV_MODE
  ? lazy(() => import('../../dev-docs/EditorSetting').then((m) => ({ default: m.EditorSetting })))
  : null

/** Decision F: no runtime process controls. */
export function SettingsView({ onReplayFirstRun }: { onReplayFirstRun: () => void }) {
  const { t } = useTranslation('saiSetup')
  const page = useRef<HTMLDivElement>(null)
  const drive = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (!driveArrival.wanted()) return
    // The sections above load after the first paint and push this one down, so it is shown again until the person acts.
    const grown = new ResizeObserver(() => {
      driveArrival.shown()
      drive.current?.focus({ preventScroll: true })
      drive.current?.parentElement?.scrollIntoView({ block: 'start' })
    })
    grown.observe(page.current!)
    const acts = ['wheel', 'pointerdown', 'keydown'] as const
    const stop = () => { grown.disconnect(); acts.forEach((act) => window.removeEventListener(act, stop)) }
    acts.forEach((act) => window.addEventListener(act, stop, { passive: true }))
    return stop
  }, [])
  return (
    <div ref={page} className="sn-set-page">
      <h1>{t('settings.title')}</h1>
      <DataSkips />

      <ProviderControl
        lead={t('keys.lead')}
        renderKey={(card, reload) =>
          isKeyId(card.id) && card.credential
            ? <KeyRow key={`${card.id}:${card.configured}`} card={card as KeyCard} onSaved={reload} />
            : null}
      />

      <Stack gap={6} as="section" aria-labelledby="sn-set-lang">
        <h2 id="sn-set-lang">{t('language.title')}</h2>
        <LanguageSwitcher />
      </Stack>

      <ArchiveFolder />

      <Panel gap={10} aria-labelledby="sn-set-out">
        <h2 id="sn-set-out">{t('outbound.title')}</h2>
        <OutboundSwitches />
      </Panel>

      <section aria-labelledby="sn-set-drive">
        <h2 id="sn-set-drive" ref={drive} tabIndex={-1}>{t('drive.title')}</h2>
        <p>{t('drive.lead')}</p>
        <GoogleDriveSource />
      </section>

      {EditorSetting && <Suspense fallback={null}><EditorSetting /></Suspense>}

      <EraseData />

      <Link variant="quiet" className="sn-set-link" onClick={onReplayFirstRun}>{t('settings.replay')}</Link>
    </div>
  )
}

const hostOf = (url: string) => { try { return new URL(url).host } catch { return url } }

function KeyRow({ card, onSaved }: { card: KeyCard; onSaved: () => Promise<void> }) {
  const { t } = useTranslation('saiSetup')
  const toast = useToast()
  const [editing, setEditing] = useState(!card.configured)
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const name = providerName(card.id, card.label, card.model, card.local)
  const placeholder = t('keys.placeholder', { provider: name })

  const save = async () => {
    setBusy(true)
    try {
      const ok = await saveModelKey(card.id, value)
      setValue('')
      toast(t(ok ? 'keys.saved' : 'keys.saveFailed'), ok ? 'info' : 'error')
      if (ok) await onSaved()
    } catch {
      toast(t('keys.saveFailed'), 'error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="sn-set-key">
      {DATA_NOTE_IDS.includes(card.id) && card.endpoint && (
        <span className="sn-set-reason">{t('keys.dataTo', { provider: name, host: hostOf(card.endpoint) })}</span>
      )}
      {editing ? (
        <form className="sn-set-key__form" onSubmit={(e) => { e.preventDefault(); if (value.trim()) void save() }}>
          <Input variant="password" autoComplete="off" spellCheck={false} value={value} onChange={(e) => setValue(e.target.value)} placeholder={placeholder} aria-label={placeholder} />
          {card.configured && <Button onClick={() => { setValue(''); setEditing(false) }}>{t('keys.cancel')}</Button>}
          <Button type="submit" variant="primary" disabled={busy || !value.trim()}>{busy ? t('keys.saving') : t('keys.save')}</Button>
        </form>
      ) : (
        <span className="sn-set-key__form">
          <span className="sn-set-key__mask">{t('keys.label')} <span aria-hidden>••••••••</span></span>
          <Button onClick={() => setEditing(true)} aria-label={t('keys.replaceLabel', { provider: name })}>{t('keys.replace')}</Button>
        </span>
      )}
    </div>
  )
}
