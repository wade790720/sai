import { useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { runtimeCancelErase, runtimeErasePending } from '../../../lib/runtimeApi'
import './sai-setup.css'

/** While a deletion waits for the next start, the app is closed, so no one adds data that is about to go. */
export function EraseGate({ children }: { children: ReactNode }) {
  const { t } = useTranslation('saiSetup')
  const [pending, setPending] = useState(false)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let alive = true
    runtimeErasePending().then((p) => { if (alive) setPending(p) }).catch(() => undefined)
    return () => { alive = false }
  }, [])

  if (!pending) return children
  const cancel = () => runtimeCancelErase().then(() => setPending(false)).catch(() => setFailed(true))
  return (
    <main className="sn-erase-gate">
      <h1>{t('erase.pendingTitle')}</h1>
      <p>{t('erase.pendingLead')}</p>
      <p>{t('erase.kept')}</p>
      <Button variant="primary" onClick={() => void cancel()}>{t('erase.cancel')}</Button>
      {failed && <p role="alert">{t('erase.failed')}</p>}
    </main>
  )
}
