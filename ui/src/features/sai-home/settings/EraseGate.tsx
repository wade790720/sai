import { useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { devServerRefusedBy, runtimeCancelErase, runtimeEraseStatus } from '../../../lib/runtimeApi'
import './sai-setup.css'

export function EraseGate({ children }: { children: ReactNode }) {
  const { t } = useTranslation('saiSetup')
  const [pending, setPending] = useState(false)
  const [problem, setProblem] = useState('')
  const [refusedBy, setRefusedBy] = useState<number | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let alive = true
    let retry = 0
    const check = () => {
      clearTimeout(retry)
      runtimeEraseStatus().then((s) => { if (alive) { setPending(s.pending === true); setProblem(s.problem); setRefusedBy(null) } })
        .catch(async () => {
          const port = await devServerRefusedBy()
          if (alive) { setRefusedBy(port); clearTimeout(retry); retry = window.setTimeout(check, 2000) }
        })
    }
    check()
    window.addEventListener('focus', check)
    return () => { alive = false; clearTimeout(retry); window.removeEventListener('focus', check) }
  }, [])

  if (refusedBy !== null) {
    return (
      <main className="sn-erase-gate">
        <h1>{t(refusedBy ? 'refused.title' : 'refused.titleUnknown')}</h1>
        <p role="alert">{refusedBy ? t('refused.lead', { port: refusedBy }) : t('refused.leadUnknown')}</p>
        <p>{t('refused.noWindow')}</p>
        <p>{t('refused.stillHere')}</p>
      </main>
    )
  }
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
