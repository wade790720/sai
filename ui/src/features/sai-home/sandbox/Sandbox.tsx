import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { RuntimeHttpError } from '../../../lib/runtimeApi'
import { enterSandbox, exitSandbox, inSandbox } from './mode'
import './sandbox.css'

/** One launcher action with a calm progress line and an honest failure line. */
function useSandboxAction() {
  const [state, setState] = useState<'idle' | 'busy' | 'failed' | 'mismatch' | 'outdated'>('idle')
  const run = (act: () => Promise<void>) => {
    setState('busy')
    act().catch((e: unknown) => setState(
      e instanceof Error && e.message === 'sandbox_identity_mismatch' ? 'mismatch'
        // A runtime started before the sandbox existed has no /v1/sandbox routes.
        : e instanceof RuntimeHttpError && e.status === 404 ? 'outdated'
          : 'failed'))
  }
  return { state, run }
}

/** "Try the sandbox": first run (link), Settings and Profile (button). Hidden while already in the sandbox. */
export function SandboxStart({ variant = 'button' }: { variant?: 'button' | 'link' }) {
  const { t } = useTranslation('saiSandbox')
  const { state, run } = useSandboxAction()
  if (inSandbox()) return null
  return (
    <span className={`sn-sb-start is-${variant}`}>
      <button type="button" className={variant === 'link' ? 'sn-set-link' : undefined} disabled={state === 'busy'} onClick={() => run(() => enterSandbox('start'))}>
        {variant === 'link' ? t('start.firstRun') : t('start.button')}
      </button>
      {state !== 'idle' && <span role="status" className={state === 'busy' ? undefined : 'is-failed'}>{t(state === 'busy' ? 'start.starting' : state === 'mismatch' ? 'identityFailed' : state === 'outdated' ? 'start.outdated' : 'start.failed')}</span>}
    </span>
  )
}

/** Reset (confirmed first) and Exit, shared by the banner and Settings. */
function ResetExit() {
  const { t } = useTranslation('saiSandbox')
  const { state, run } = useSandboxAction()
  const [confirming, setConfirming] = useState(false)
  if (state === 'busy') return <span role="status">{t('banner.working')}</span>
  return (
    <>
      {confirming ? (
        <span className="sn-sb-confirm" role="group" aria-label={t('banner.resetConfirm')}>
          <span>{t('banner.resetConfirm')}</span>
          <button type="button" onClick={() => { setConfirming(false); run(() => enterSandbox('reset')) }}>{t('banner.resetYes')}</button>
          <button type="button" onClick={() => setConfirming(false)}>{t('banner.cancel')}</button>
        </span>
      ) : (
        <button type="button" onClick={() => setConfirming(true)}>{t('banner.reset')}</button>
      )}
      <button type="button" onClick={() => run(exitSandbox)}>{t('banner.exit')}</button>
      {(state === 'failed' || state === 'mismatch') && <span role="status" className="is-failed">{t(state === 'mismatch' ? 'identityFailed' : 'banner.failed')}</span>}
    </>
  )
}

/** Shown on every screen while in sandbox mode (ADR-069). High contrast, not amber: amber means a highlight here. */
export function SandboxBanner({ onRestartTour }: { onRestartTour: () => void }) {
  const { t } = useTranslation('saiSandbox')
  return (
    <div className="sn-sb-banner" role="region" aria-label={t('banner.label')}>
      <b>{t('banner.label')}</b>
      <span className="sn-sb-acts">
        <button type="button" onClick={onRestartTour}>{t('banner.restartTour')}</button>
        <ResetExit />
      </span>
    </div>
  )
}

/** The Settings section: what the sandbox is, then Start, or Reset and Exit while in it. */
export function SandboxSettings() {
  const { t } = useTranslation('saiSandbox')
  const active = inSandbox()
  return (
    <section aria-labelledby="sn-sb-settings">
      <h2 id="sn-sb-settings">{t('settings.title')}</h2>
      <p>{t(active ? 'settings.active' : 'settings.lead')}</p>
      <div className="sn-sb-row">{active ? <ResetExit /> : <SandboxStart />}</div>
    </section>
  )
}

/** "Demo reply" under each answer while in sandbox mode. */
export function DemoReplyLabel() {
  const { t } = useTranslation('saiSandbox')
  return inSandbox() ? <p className="sn-sb-demo">{t('demoReply')}</p> : null
}

/** The startup failure screen's way out when the sandbox itself is down. */
export function StartupExitSandbox() {
  const { t } = useTranslation('saiSandbox')
  return inSandbox() ? <button type="button" onClick={() => void exitSandbox()}>{t('startupExit')}</button> : null
}
