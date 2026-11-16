import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  runtimeActivateStaged, runtimeDriveConnect, runtimeDriveDisconnect, runtimeDriveImport, runtimeDrivePicker, runtimeDriveStatus,
  type DrivePickerSession, type DriveStatus,
} from '../../../lib/runtimeApi'
import { useToast } from '../shell/Toast'
import { ActivateConsent } from '../collection/ActivateConsent'

/** What the first version reads (Owner decision, ADR-072). */
const MIME_TYPES = 'application/vnd.google-apps.document,application/pdf,text/plain,text/markdown'

type PickerResult = { action: string; docs?: { id: string }[] }
interface PickerBuilder {
  addView(v: unknown): PickerBuilder
  enableFeature(f: unknown): PickerBuilder
  setOAuthToken(t: string): PickerBuilder
  setDeveloperKey(k: string): PickerBuilder
  setAppId(id: string): PickerBuilder
  setCallback(cb: (r: PickerResult) => void): PickerBuilder
  build(): { setVisible(v: boolean): void }
}
type PickerNs = {
  PickerBuilder: new () => PickerBuilder
  DocsView: new () => { setMimeTypes(m: string): unknown }
  Feature: { MULTISELECT_ENABLED: unknown }
  Action: { PICKED: string }
}
type GoogleWindow = Window & {
  gapi?: { load(name: string, opts: { callback: () => void; onerror: () => void }): void }
  google?: { picker: PickerNs }
}

const libraryChanged = () => window.dispatchEvent(new Event('sai:library'))

let pickerScript: Promise<PickerNs> | null = null
/** Google Picker is browser-only JS; loaded the first time the person picks. */
function loadPicker(): Promise<PickerNs> {
  pickerScript ??= new Promise<PickerNs>((resolve, reject) => {
    const w = window as GoogleWindow
    const fail = () => { pickerScript = null; reject(new Error('picker_load')) }
    const script = document.createElement('script')
    script.src = 'https://apis.google.com/js/api.js'
    script.async = true
    script.onload = () => w.gapi?.load('picker', { callback: () => (w.google ? resolve(w.google.picker) : fail()), onerror: fail })
    script.onerror = fail
    document.head.appendChild(script)
  })
  return pickerScript
}

function openPicker(ns: PickerNs, session: DrivePickerSession, onPicked: (ids: string[]) => void) {
  const view = new ns.DocsView()
  view.setMimeTypes(MIME_TYPES)
  new ns.PickerBuilder()
    .addView(view)
    .enableFeature(ns.Feature.MULTISELECT_ENABLED)
    .setOAuthToken(session.oauth_token)
    .setDeveloperKey(session.developer_key)
    .setAppId(session.app_id)
    .setCallback((r) => { if (r.action === ns.Action.PICKED) onPicked((r.docs ?? []).map((d) => d.id)) })
    .build()
    .setVisible(true)
}

/**
 * "Google Drive" in Settings (LIVING-002B): connect, pick files, see what was
 * staged, Activate each one, disconnect. An import grows nothing by itself.
 */
export function GoogleDriveSource() {
  const { t } = useTranslation('saiSetup')
  const toast = useToast()
  const [status, setStatus] = useState<DriveStatus | null>(null)
  const [unread, setUnread] = useState(false)
  const [waiting, setWaiting] = useState(false)
  const [busy, setBusy] = useState(false)
  // LIB-ACTIVATE-GROWTH-GRANT-001: the staged run whose Activate is waiting on the growth consent.
  const [asking, setAsking] = useState<string | null>(null)
  // Runs activated without a grant: growth was skipped, and the row says so.
  const [skipped, setSkipped] = useState<Set<string>>(() => new Set())

  const read = useCallback(() => runtimeDriveStatus().then(
    (s) => { setStatus(s); setUnread(false); return s },
    () => { setUnread(true); return null },
  ), [])
  useEffect(() => { void read() }, [read])

  // While the Google consent tab is open: check every 3 s, stop after 10 minutes (the state's lifetime).
  useEffect(() => {
    if (!waiting) return
    const poll = window.setInterval(() => void read().then((s) => { if (s?.connected) setWaiting(false) }), 3000)
    const stop = window.setTimeout(() => setWaiting(false), 600_000)
    return () => { window.clearInterval(poll); window.clearTimeout(stop) }
  }, [waiting, read])

  const run = async (fn: () => Promise<void>) => {
    setBusy(true)
    try { await fn() } catch { toast(t('drive.failed')) } finally { setBusy(false) }
  }
  const connect = () => run(async () => {
    window.open(await runtimeDriveConnect(), '_blank', 'noopener')
    setWaiting(true)
  })
  const importPicked = (ids: string[]) => run(async () => {
    let staged = 0
    for (const id of ids) {
      try { if ((await runtimeDriveImport(id)).status !== 'UNCHANGED') staged += 1 } catch { toast(t('drive.importFailed')) }
    }
    await read()
    libraryChanged()
    if (ids.length) toast(t('drive.staged', { count: staged }))
  })
  const pick = () => run(async () => {
    const [ns, session] = await Promise.all([loadPicker(), runtimeDrivePicker()])
    openPicker(ns, session, (ids) => void importPicked(ids))
  })
  const activate = (runId: string, grantId?: string) => run(async () => {
    await runtimeActivateStaged(runId, grantId)
    setSkipped((prev) => { const next = new Set(prev); if (grantId) next.delete(runId); else next.add(runId); return next })
    await read()
    libraryChanged()
    toast(t('drive.activated'))
  })
  const disconnect = () => run(async () => {
    const r = await runtimeDriveDisconnect()
    await read()
    toast(t(r.revoked ? 'drive.disconnected' : 'drive.disconnectedLocal'))
  })

  const connected = status?.connected ?? false
  return (
    <div className="sn-set-ext">
      <div className="sn-set-key">
        <span className={`sn-set-key__state${connected ? ' is-on' : ''}`}>
          <i aria-hidden />
          {unread ? t('drive.unknown') : !status?.configured ? t('drive.notConfigured') : connected ? t('drive.connected') : t('drive.notConnected')}
        </span>
        <span className="sn-set-key__form">
          {connected ? (
            <>
              <button type="button" className="d-btn d-btn-primary" disabled={busy || !status?.picker_configured} onClick={() => void pick()}>{t('drive.pick')}</button>
              <button type="button" className="d-btn d-btn-secondary" disabled={busy} onClick={() => void disconnect()}>{t('drive.disconnect')}</button>
            </>
          ) : status?.configured && (
            <button type="button" className="d-btn d-btn-primary" disabled={busy || waiting} onClick={() => void connect()}>{waiting ? t('drive.waiting') : t('drive.connect')}</button>
          )}
        </span>
      </div>
      {status && !status.configured && <p className="sn-set-reason">{t('drive.setupHint')}</p>}
      {connected && !status?.picker_configured && <p className="sn-set-reason">{t('drive.pickerHint')}</p>}
      {(status?.imports.length ?? 0) > 0 && (
        <ul className="sn-set-drive" aria-label={t('drive.listLabel')}>
          {status?.imports.map((f) => (
            <li key={f.external_id} className="sn-set-key">
              <span className="sn-set-key__name">{f.title}</span>
              <span className={`sn-set-key__state${f.active ? ' is-on' : ''}`}><i aria-hidden />{t(f.active ? 'drive.active' : 'drive.stagedState')}</span>
              <span className="sn-set-key__form">
                {!f.active && <button type="button" className="d-btn d-btn-secondary" disabled={busy} onClick={() => setAsking(f.run_id)}>{t('drive.activate')}</button>}
              </span>
              {f.active && skipped.has(f.run_id) && (
                <p className="sn-set-reason" data-testid="drive-growth-skipped">
                  <b>{t('growthConsent.skipped', { ns: 'saiShell' })}</b> {t('growthConsent.skippedHint', { ns: 'saiShell' })}
                </p>
              )}
              {asking === f.run_id && (
                <ActivateConsent runIds={[f.run_id]} busy={busy}
                  onConfirm={(grantId) => { setAsking(null); void activate(f.run_id, grantId) }}
                  onCancel={() => setAsking(null)} />
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
