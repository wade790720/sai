import { lazy, Suspense, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LanguageSwitcher } from '../../../i18n/LanguageSwitcher'
import type { ProviderCard } from '../../../lib/runtimeApi'
import { DEV_MODE } from '../../../lib/devMode'
import { ProviderControl } from '../../settings/ProviderControl'
import { useToast } from '../../../components/Toast'
import { DATA_NOTE_IDS, isKeyId, saveModelKey, type KeyId } from './modelKeys'
import { Panel, Stack } from '../../../components/layout'
import { Button } from '../../../components/Button'
import { Input } from '../../../components/Input'
import { Link } from '../../../components/Link'
import { ArchiveFolder } from './ArchiveFolder'
import { DataSkips } from './DataSkips'
import { ExtensionPairing } from './ExtensionPairing'
import { GoogleDriveSource } from './GoogleDriveSource'
import { OutboundSwitches } from './OutboundSwitches'
import './sai-setup.css'

type KeyCard = ProviderCard & { id: KeyId }

// DEV-DOCS-PORTAL-001: the editor choice for "open in editor"; a static condition, so a production build drops it.
const EditorSetting = DEV_MODE
  ? lazy(() => import('../../dev-docs/EditorSetting').then((m) => ({ default: m.EditorSetting })))
  : null

/** The model chain (each key behind its 編輯), language, outbound switches, the browser extension and Google Drive. Decision F: no runtime process controls. */
export function SettingsView({ onReplayFirstRun }: { onReplayFirstRun: () => void }) {
  const { t } = useTranslation('saiSetup')
  return (
    <div className="sn-set-page">
      <h1>{t('settings.title')}</h1>
      <DataSkips />

      {/* The key form sits in each provider's editor, behind 編輯. */}
      <ProviderControl
        lead={t('keys.lead')}
        renderKey={(card, reload) =>
          isKeyId(card.id) && card.credential
            ? <KeyRow key={`${card.id}:${card.configured}`} card={card as KeyCard} onSaved={reload} />
            : null}
      />

      <Stack gap={6} as="section" aria-labelledby="sn-set-lang">
        <h2 id="sn-set-lang">{t('language.title')}</h2>
        <LanguageSwitcher shared />
      </Stack>

      <ArchiveFolder />

      <Panel gap={10} aria-labelledby="sn-set-out">
        <h2 id="sn-set-out">{t('outbound.title')}</h2>
        <OutboundSwitches />
      </Panel>

      <section aria-labelledby="sn-set-ext">
        <h2 id="sn-set-ext">{t('extension.title')}</h2>
        <p>{t('extension.lead')}</p>
        <ExtensionPairing />
      </section>

      <section aria-labelledby="sn-set-drive">
        <h2 id="sn-set-drive">{t('drive.title')}</h2>
        <p>{t('drive.lead')}</p>
        <GoogleDriveSource />
      </section>

      {EditorSetting && <Suspense fallback={null}><EditorSetting /></Suspense>}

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
  const placeholder = t('keys.placeholder', { provider: card.label })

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
        <span className="sn-set-reason">{t('keys.dataTo', { provider: card.label, host: hostOf(card.endpoint) })}</span>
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
          <Button onClick={() => setEditing(true)} aria-label={t('keys.replaceLabel', { provider: card.label })}>{t('keys.replace')}</Button>
        </span>
      )}
    </div>
  )
}
