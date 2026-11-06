import { useEffect, useState } from 'react'
import {
  runtimeProviderLogin,
  runtimeProviderLogout,
  runtimeProviders,
  type ControlCenter,
  type ProviderCard,
} from '../../lib/runtimeApi'
import { useSettingsCopy } from './settingsCopy'

type LoginState = NonNullable<ProviderCard['login']>['state']

export const LOGIN_TEXT: Record<LoginState, string> = {
  SIGNED_IN: '已用 ChatGPT 登入',
  SIGNED_OUT: '尚未登入',
  NOT_CHATGPT: 'Codex 用 API 金鑰登入，Sai 不會使用。請改用 ChatGPT 登入。',
  NOT_FOUND: '找不到 Codex。請先安裝 Codex 桌面版或 CLI。',
  CHECK_FAILED: '無法確認登入狀態',
}

const POLL_MS = 2000
const POLL_LIMIT_MS = 5 * 60 * 1000

/** Sign-in controls for a subscription card. The CLI opens the browser and keeps the token. */
export function SubscriptionLogin({
  card,
  onView,
}: {
  card: ProviderCard
  onView: (view: ControlCenter) => void
}) {
  const copy = useSettingsCopy()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const login = card.login
  const waiting = !!login?.in_progress

  useEffect(() => {
    if (!waiting) return
    const stopAt = Date.now() + POLL_LIMIT_MS
    const timer = window.setInterval(async () => {
      if (Date.now() > stopAt) {
        window.clearInterval(timer)
        return
      }
      try {
        onView(await runtimeProviders())
      } catch {
        // The next tick tries again; the 5 minute limit ends the loop.
      }
    }, POLL_MS)
    return () => window.clearInterval(timer)
  }, [waiting, onView])

  if (!login) return null

  async function run(action: (id: string) => Promise<ControlCenter>) {
    setBusy(true)
    setError(null)
    try {
      onView(await action(card.id))
    } catch {
      setError('操作失敗')
    } finally {
      setBusy(false)
    }
  }

  const signedIn = login.state === 'SIGNED_IN'
  return (
    <div className="sai-engine-login">
      <p className="sai-engine-login__state">{copy(LOGIN_TEXT[login.state])}</p>
      {waiting && <p role="status">{copy('請在瀏覽器完成 ChatGPT 登入…')}</p>}
      {signedIn ? (
        <button type="button" disabled={busy} onClick={() => void run(runtimeProviderLogout)}>
          {copy('登出')}
        </button>
      ) : (
        login.state !== 'NOT_FOUND' && (
          <button type="button" disabled={busy || waiting} onClick={() => void run(runtimeProviderLogin)}>
            {copy('登入')}
          </button>
        )
      )}
      {error && <p role="alert" className="sai-engine-card__err">{copy(error)}</p>}
      <p className="sai-engine-login__note">{copy('用你的 ChatGPT 方案額度，不按量計費。只限本機個人使用。')}</p>
    </div>
  )
}
