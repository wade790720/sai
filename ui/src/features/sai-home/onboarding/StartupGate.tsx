import { useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeStatus } from '../../../lib/runtimeApi'
import { SaiCore } from '../../home/SaiCore'
import '../settings/sai-setup.css'

type GateState = 'checking' | 'starting' | 'failed' | 'ready'

/**
 * Full-page state while Sai is not answering (plan decision F). One check per
 * attempt; after the first success, in-page errors belong to the chat.
 */
export function StartupGate({ children }: { children: ReactNode }) {
  const { t } = useTranslation('saiSetup')
  const [state, setState] = useState<GateState>('checking')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let alive = true
    // A fast start shows nothing; only a slow one gets the calm "starting" page.
    const slow = window.setTimeout(() => setState((s) => (s === 'checking' ? 'starting' : s)), 600)
    runtimeStatus()
      .then(() => { if (alive) setState('ready') })
      .catch(() => { if (alive) setState('failed') })
      .finally(() => window.clearTimeout(slow))
    return () => { alive = false; window.clearTimeout(slow) }
  }, [attempt])

  if (state === 'ready') return <>{children}</>
  if (state === 'checking') return null
  return (
    <div className="sn-set-startup" role={state === 'failed' ? 'alert' : 'status'}>
      <SaiCore state={state === 'starting' ? 'reasoning' : 'idle'} className={`sn-set-core is-${state}`} />
      {state === 'starting' ? <p>{t('startup.starting')}</p> : (
        <>
          <h1>{t('startup.cantStart')}</h1>
          <p>{t('startup.cantStartBody')}</p>
          <button type="button" onClick={() => { setState('starting'); setAttempt((n) => n + 1) }}>{t('startup.retry')}</button>
        </>
      )}
    </div>
  )
}
