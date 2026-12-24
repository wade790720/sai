import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeDriveConnect, runtimeDriveDisconnect, runtimeDriveStatus, type DriveStatus } from '../../../lib/runtimeApi'
import { Button } from '../../../components/Button'
import { useToast } from '../../../components/useToast'

export function GoogleDriveSource() {
  const { t } = useTranslation('saiSetup')
  const toast = useToast()
  const [status, setStatus] = useState<DriveStatus | null>(null)
  const [unread, setUnread] = useState(false)
  const [waiting, setWaiting] = useState(false)
  const [busy, setBusy] = useState(false)

  const read = useCallback(() => runtimeDriveStatus().then(
    (s) => { setStatus(s); setUnread(false); return s },
    () => { setUnread(true); return null },
  ), [])
  useEffect(() => { void read() }, [read])

  useEffect(() => {
    if (!waiting) return
    const poll = window.setInterval(() => void read().then((s) => { if (s?.connected) setWaiting(false) }), 3000)
    const stop = window.setTimeout(() => setWaiting(false), 600_000)
    return () => { window.clearInterval(poll); window.clearTimeout(stop) }
  }, [waiting, read])

  const run = async (fn: () => Promise<void>) => {
    setBusy(true)
    try { await fn() } catch { toast(t('drive.failed'), 'error') } finally { setBusy(false) }
  }
  const connect = () => run(async () => {
    window.open(await runtimeDriveConnect(), '_blank', 'noopener')
    setWaiting(true)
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
            <Button disabled={busy} onClick={() => void disconnect()}>{t('drive.disconnect')}</Button>
          ) : status?.configured && (
            <Button variant="primary" disabled={busy || waiting} onClick={() => void connect()}>{waiting ? t('drive.waiting') : t('drive.connect')}</Button>
          )}
        </span>
      </div>
      {status && !status.configured && <p className="sn-set-reason">{t('drive.setupHint')}</p>}
      {connected && !status?.picker_configured && <p className="sn-set-reason">{t('drive.pickerHint')}</p>}
    </div>
  )
}
