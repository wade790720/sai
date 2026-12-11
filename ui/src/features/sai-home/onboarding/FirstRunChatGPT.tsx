import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeProviderLogin, type ControlCenter, type ProviderCard } from '../../../lib/runtimeApi'
import { useLoginPoll } from '../../settings/useLoginPoll'
import { Button } from '../../../components/Button'
import { Link } from '../../../components/Link'

const INSTALL_URL = 'https://github.com/openai/codex'

/** The ChatGPT choice of the model step: the same Codex sign-in Settings starts. Sai only starts the CLI and never sees the account. */
export function FirstRunChatGPT({ card, onSignedIn, onSkip }: { card: ProviderCard; onSignedIn: () => void; onSkip: () => void }) {
  const { t } = useTranslation('saiSetup')
  const [login, setLogin] = useState(card.login)
  const [failed, setFailed] = useState(false)
  const [busy, setBusy] = useState(false)
  const follow = useCallback((view: ControlCenter) => setLogin(view.providers.find((p) => p.id === card.id)?.login ?? null), [card.id])
  const waiting = !!login?.in_progress
  useLoginPoll(waiting, follow)
  const signedIn = login?.state === 'SIGNED_IN'
  useEffect(() => { if (signedIn) onSignedIn() }, [signedIn, onSignedIn])

  const start = async () => {
    setBusy(true)
    setFailed(false)
    try {
      follow(await runtimeProviderLogin(card.id))
    } catch {
      setFailed(true)
    } finally {
      setBusy(false)
    }
  }

  const state = login?.state ?? 'CHECK_FAILED'
  return (
    <>
      {state === 'NOT_FOUND' ? (
        <p>{t('first.chatgpt.notFound')} <Link href={INSTALL_URL} target="_blank" rel="noreferrer">{t('first.chatgpt.install')}</Link></p>
      ) : waiting ? (
        <p role="status">{t('first.chatgpt.waiting')}</p>
      ) : state === 'NOT_CHATGPT' ? (
        <p role="alert">{t('first.chatgpt.notChatgpt')}</p>
      ) : (
        <p>{t('first.chatgpt.lead')}</p>
      )}
      {failed && <p role="alert">{t('first.chatgpt.failed')}</p>}
      <p className="sn-set-first__note">{t('first.chatgpt.note')}</p>
      <div className="sn-set-actions">
        <Button onClick={onSkip}>{t('first.skip')}</Button>
        {state !== 'NOT_FOUND' && (
          <Button variant="primary" disabled={busy || waiting || signedIn} onClick={() => void start()}>
            {waiting ? t('first.chatgpt.signingIn') : t('first.chatgpt.signIn')}
          </Button>
        )}
      </div>
    </>
  )
}
