import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeProviderLogin, runtimeProviderSettings, runtimeProviders, type ControlCenter, type ProviderCard } from '../../../lib/runtimeApi'
import { useLoginPoll } from '../../settings/useLoginPoll'
import { Button } from '../../../components/Button'
import { Link } from '../../../components/Link'

const INSTALL_URL = 'https://github.com/openai/codex'

/**
 * The ChatGPT choice of the model step: the same Codex sign-in Settings starts. Sai only starts the CLI and never sees the account.
 * Using the subscription switches it on with the Settings call, since a fresh install ships it off.
 */
export function FirstRunChatGPT({ card, onSignedIn, onSkip }: { card: ProviderCard; onSignedIn: () => void; onSkip: () => void }) {
  const { t } = useTranslation('saiSetup')
  const [login, setLogin] = useState(card.login)
  const [failed, setFailed] = useState<'login' | 'enable' | null>(null)
  const [busy, setBusy] = useState(false)
  const [signedInAtStart] = useState(card.login?.state === 'SIGNED_IN')
  const [stillMissing, setStillMissing] = useState(false)
  const loginIn = useCallback((view: ControlCenter) => view.providers.find((p) => p.id === card.id)?.login ?? null, [card.id])
  const follow = useCallback((view: ControlCenter) => setLogin(loginIn(view)), [loginIn])
  const { waiting, restart } = useLoginPoll(!!login?.in_progress, follow)
  const signedIn = login?.state === 'SIGNED_IN'
  // A parent redraw makes a new onSignedIn and re-runs the effect below while the switch is still on its way.
  const enabling = useRef(false)
  const enable = useCallback(async () => {
    if (enabling.current) return
    enabling.current = true
    try {
      if (!card.enabled) await runtimeProviderSettings(card.id, { enabled: true })
    } catch (e) {
      enabling.current = false
      throw e
    }
    onSignedIn()
  }, [card.enabled, card.id, onSignedIn])
  // A sign-in finished here moves on by itself; one already there waits for the person to pick it.
  useEffect(() => {
    if (signedIn && !signedInAtStart) enable().catch(() => setFailed('enable'))
  }, [signedIn, signedInAtStart, enable])

  const use = async () => {
    setBusy(true)
    setFailed(null)
    try {
      await enable()
    } catch {
      setFailed('enable')
    } finally {
      setBusy(false)
    }
  }

  const start = async () => {
    restart()
    setBusy(true)
    setFailed(null)
    try {
      follow(await runtimeProviderLogin(card.id))
    } catch {
      setFailed('login')
    } finally {
      setBusy(false)
    }
  }

  const recheck = async () => {
    setBusy(true)
    try {
      const view = await runtimeProviders()
      follow(view)
      setStillMissing(loginIn(view)?.state === 'NOT_FOUND')
    } catch {
      // Unreachable runtime: the state stays as it was and the button can be pressed again.
    } finally {
      setBusy(false)
    }
  }

  const state = login?.state ?? 'CHECK_FAILED'
  return (
    <>
      {state === 'NOT_FOUND' ? (
        <>
          <p>{t('first.chatgpt.notFound')} <Link href={INSTALL_URL} target="_blank" rel="noreferrer">{t('first.chatgpt.install')}</Link></p>
          {stillMissing && <p role="status">{t('first.chatgpt.stillNotFound')}</p>}
        </>
      ) : waiting ? (
        <p role="status">{t('first.chatgpt.waiting')}</p>
      ) : signedIn ? (
        <p>{t('first.chatgpt.signedIn')}</p>
      ) : state === 'NOT_CHATGPT' ? (
        <p role="alert">{t('first.chatgpt.notChatgpt')}</p>
      ) : (
        <p>{t('first.chatgpt.lead')}</p>
      )}
      {failed && <p role="alert">{t(failed === 'login' ? 'first.chatgpt.failed' : 'first.chatgpt.enableFailed')}</p>}
      <p className="sn-set-first__note">{t('first.chatgpt.note')}</p>
      <div className="sn-set-actions">
        <Button onClick={onSkip}>{t('first.skip')}</Button>
        {state === 'NOT_FOUND' ? (
          <Button variant="primary" disabled={busy} onClick={() => void recheck()}>{t('first.chatgpt.recheck')}</Button>
        ) : signedIn ? (
          <Button variant="primary" disabled={busy} onClick={() => void use()}>{t('first.chatgpt.use')}</Button>
        ) : (
          <Button variant="primary" disabled={busy || waiting} onClick={() => void start()}>
            {waiting ? t('first.chatgpt.signingIn') : t('first.chatgpt.signIn')}
          </Button>
        )}
      </div>
    </>
  )
}
