import { useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { runtimeCancelErase, runtimeEraseStatus } from '../../../lib/runtimeApi'
import './sai-setup.css'

/** While a deletion waits for the next start, the app is closed, so no one adds data that is about to go. */
export function EraseGate({ children }: { children: ReactNode }) {
  const { t } = useTranslation('saiSetup')
  const [pending, setPending] = useState(false)
  const [problem, setProblem] = useState('')
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let alive = true
    let retry = 0
    const check = () => {
      clearTimeout(retry)
      runtimeEraseStatus().then((s) => { if (alive) { setPending(s.pending === true); setProblem(s.problem) } })
        .catch(() => { if (alive) retry = window.setTimeout(check, 2000) }) // the page can load before Sai answers
    }
    check()
    window.addEventListener('focus', check) // the request can come from another tab
    return () => { alive = false; clearTimeout(retry); window.removeEventListener('focus', check) }
  }, [])

  if (!pending) return children
  const cancel = () => runtimeCancelErase().then(() => setPending(false)).catch(() => setFailed(true))
  return (
    <main className="sn-erase-gate">
      <h1>{t('erase.pendingTitle')}</h1>
      <p>{t('erase.pendingLead')}</p>
      {problem && <p role="alert">{t('erase.problem', { problem })}</p>}
      <p>{t('erase.kept')}</p>
      <Button variant="primary" onClick={() => void cancel()}>{t('erase.cancel')}</Button>
      {failed && <p role="alert">{t('erase.failed')}</p>}
    </main>
  )
}
