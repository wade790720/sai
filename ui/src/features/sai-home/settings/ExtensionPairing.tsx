import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { Link } from '../../../components/Link'
import { runtimeCapturePair, runtimeCaptureStatus, runtimeCaptureUnpair, type CaptureStatus } from '../../../lib/runtimeApi'
import { useToast } from '../../../components/Toast'
import { fmtTime } from '../video/model'

/** SPEC capture_surface.pairing: a one-time code is valid 5 minutes. */
const CODE_TTL_S = 300

/**
 * "Browser extension" in Settings (M5, ADR-067): the pairing status, a one-time
 * 6-digit code to connect, and Disconnect (revokes the capture token).
 */
export function ExtensionPairing() {
  const { t } = useTranslation('saiSetup')
  const toast = useToast()
  const [status, setStatus] = useState<CaptureStatus | null>(null)
  const [unread, setUnread] = useState(false)
  const [code, setCode] = useState<{ code: string; until: number } | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const [busy, setBusy] = useState(false)

  const read = useCallback(() => runtimeCaptureStatus().then(
    (s) => { setStatus(s); setUnread(false); return s },
    () => { setUnread(true); return null },
  ), [])
  useEffect(() => { void read() }, [read])

  // While a code is shown: count down each second, and check every 3 s whether the extension used it.
  useEffect(() => {
    if (!code) return
    const tick = window.setInterval(() => setNow(Date.now()), 1000)
    const poll = window.setInterval(() => void read().then((s) => { if (s?.paired) setCode(null) }), 3000)
    return () => { window.clearInterval(tick); window.clearInterval(poll) }
  }, [code, read])

  const run = async (fn: () => Promise<void>) => {
    setBusy(true)
    try { await fn() } catch { toast(t('extension.failed'), 'error') } finally { setBusy(false) }
  }
  const connect = () => run(async () => {
    const r = await runtimeCapturePair()
    const at = r.expires_at ? Date.parse(r.expires_at) : NaN
    setNow(Date.now())
    setCode({ code: r.code, until: Number.isFinite(at) ? at : Date.now() + (r.expires_in ?? CODE_TTL_S) * 1000 })
  })
  const disconnect = () => run(async () => {
    await runtimeCaptureUnpair()
    await read()
    toast(t('extension.disconnected'))
  })

  const left = code ? Math.max(0, Math.round((code.until - now) / 1000)) : 0
  const paired = status?.paired ?? false

  return (
    <div className="sn-set-ext">
      <div className="sn-set-key">
        <span className={`sn-set-key__state${paired ? ' is-on' : ''}`}>
          <i aria-hidden />
          {unread ? t('extension.unknown') : paired ? (status?.workspace_label ? t('extension.connectedTo', { label: status.workspace_label }) : t('extension.connected')) : t('extension.notConnected')}
        </span>
        <span className="sn-set-key__form">
          {paired
            ? <Button disabled={busy} onClick={() => void disconnect()}>{t('extension.disconnect')}</Button>
            : !code && <Button variant="primary" disabled={busy || unread} onClick={() => void connect()}>{t('extension.connect')}</Button>}
        </span>
      </div>
      {code && !paired && (
        <div className="sn-set-pair" role="status">
          <span className="sn-set-pair__label">{t('extension.codeLabel')}</span>
          {left > 0 ? (
            <>
              <b className="sn-set-pair__code" aria-label={code.code.split('').join(' ')}>{code.code}</b>
              <span className="sn-set-pair__left">{t('extension.expiresIn', { time: fmtTime(left) })}</span>
              <ol>
                <li>{t('extension.steps1')}</li>
                <li>{t('extension.steps2')}</li>
                <li>{t('extension.steps3')}</li>
              </ol>
              <Link variant="quiet" className="sn-set-link" onClick={() => setCode(null)}>{t('extension.cancel')}</Link>
            </>
          ) : (
            <p className="sn-set-reason">
              {t('extension.expired')} <Link variant="quiet" className="sn-set-link" disabled={busy} onClick={() => void connect()}>{t('extension.newCode')}</Link>
            </p>
          )}
        </div>
      )}
    </div>
  )
}
