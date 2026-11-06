import { useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeProviderCheckAll, runtimeStatus } from '../../../lib/runtimeApi'
import { SaiCore } from '../../home/SaiCore'
import { HOME_NEXT_PATH } from '../paths'
import { StartupExitSandbox } from '../sandbox/Sandbox'
import { confirmSandboxOnStart, inSandbox } from '../sandbox/mode'
import { ensureRuntime, ensureThenStatus } from './startup'
import '../settings/sai-setup.css'

type GateState = 'checking' | 'starting' | 'failed' | 'ready' | 'sandboxDropped'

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
    // Sandbox mode: first confirm the port is still our sandbox, so no call goes to another program.
    confirmSandboxOnStart()
      .then((ok) => {
        if (!ok) throw new Error('sandbox_dropped')
        // First attempt only: a dev server may start the runtime before we show "can't start".
        return runtimeStatus().catch(async (e: unknown) => {
          const up = attempt === 0 && await ensureThenStatus({
            dev: import.meta.env.DEV, sandbox: inSandbox(), status: runtimeStatus, ensure: ensureRuntime,
            wait: (ms) => new Promise((r) => window.setTimeout(r, ms)),
          })
          if (!up) throw e
        })
      })
      .then(() => {
        if (!alive) return
        // Each time Sai opens: the runtime checks every model in the background, so no picker says 尚未檢查.
        void runtimeProviderCheckAll().catch(() => undefined)
        setState('ready')
      })
      .catch((e: unknown) => { if (alive) setState(e instanceof Error && e.message === 'sandbox_dropped' ? 'sandboxDropped' : 'failed') })
      .finally(() => window.clearTimeout(slow))
    return () => { alive = false; window.clearTimeout(slow) }
  }, [attempt])

  if (state === 'ready') return <>{children}</>
  if (state === 'checking') return null
  if (state === 'sandboxDropped') return <SandboxDropped />
  return (
    <div className="sn-set-startup" role={state === 'failed' ? 'alert' : 'status'}>
      <SaiCore state={state === 'starting' ? 'reasoning' : 'idle'} className={`sn-set-core is-${state}`} />
      {state === 'starting' ? <p>{t('startup.starting')}</p> : (
        <>
          <h1>{t('startup.cantStart')}</h1>
          <p>{t('startup.cantStartBody')}</p>
          <button type="button" onClick={() => { setState('starting'); setAttempt((n) => n + 1) }}>{t('startup.retry')}</button>
          <StartupExitSandbox />
        </>
      )}
    </div>
  )
}

/** Sandbox mode was dropped because the sandbox could not be confirmed. Continue reloads on the person's own Sai. */
function SandboxDropped() {
  const { t } = useTranslation('saiSandbox')
  return (
    <div className="sn-set-startup" role="alert">
      <SaiCore state="idle" className="sn-set-core is-failed" />
      <h1>{t('dropped.title')}</h1>
      <p>{t('dropped.body')}</p>
      <button type="button" onClick={() => window.location.assign(HOME_NEXT_PATH)}>{t('dropped.continue')}</button>
    </div>
  )
}
