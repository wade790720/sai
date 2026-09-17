import { useCallback, useEffect, useState } from 'react'

/**
 * Start the Sai runtime from Settings.
 *
 * The button cannot go through the runtime's own API — when it is down there
 * is nothing there to ask. It calls the dev server instead, which is the
 * process that already spawns Sai's python children, so this works in exactly
 * the situation it exists for.
 *
 * `npm run dev` now starts the runtime too, so most of the time this should
 * already say connected. It is here for the case it stops mid-session.
 */

type Health = 'checking' | 'up' | 'down' | 'unavailable'

const POLL_MS = 4000

export function RuntimeControl({ onUp }: { onUp?: () => void }) {
  const [health, setHealth] = useState<Health>('checking')
  const [starting, setStarting] = useState(false)
  const [detail, setDetail] = useState<string | null>(null)

  const check = useCallback(async () => {
    try {
      const res = await fetch('/__sai/status', { cache: 'no-store' })
      if (!res.ok) throw new Error('no dev server')
      const data = (await res.json()) as { runtimeUp?: boolean }
      setHealth(data.runtimeUp ? 'up' : 'down')
    } catch {
      // A production build has no dev-server endpoint, so the control cannot
      // act. Say so rather than showing a button that does nothing.
      setHealth('unavailable')
    }
  }, [])

  useEffect(() => {
    void check()
    const id = setInterval(() => void check(), POLL_MS)
    return () => clearInterval(id)
  }, [check])

  const start = useCallback(async () => {
    setStarting(true)
    setDetail(null)
    try {
      const res = await fetch('/__sai/ensure', { cache: 'no-store' })
      const data = (await res.json()) as {
        ok?: boolean
        runtime?: { detail?: string }
      }
      setHealth(data.ok ? 'up' : 'down')
      if (data.ok) {
        onUp?.()
      } else {
        // Only worth showing when it did not work — on success the dot says it.
        setDetail(data.runtime?.detail ?? '啟動失敗，請看 dev server 的輸出')
        await check()
      }
    } catch {
      setHealth('unavailable')
      setDetail('開發伺服器沒有回應')
    } finally {
      setStarting(false)
    }
  }, [check, onUp])

  const label: Record<Health, string> = {
    checking: '檢查中…',
    up: '執行中',
    down: '未執行',
    unavailable: '無法從這裡控制',
  }

  return (
    <section className="sai-settings__section sai-settings__standalone">
      <h2>Sai 執行狀態</h2>
      <p className="sai-settings__hint">
        對話與知識都需要本機 runtime。<code>npm run dev</code> 會一併啟動它；
        這裡是它中途停掉時用的。
      </p>

      <div className="sai-runtime">
        <span className={`sai-runtime__dot is-${health}`} aria-hidden />
        <span className="sai-runtime__state">{label[health]}</span>
        <span className="sai-runtime__port">127.0.0.1:8787</span>

        {health !== 'unavailable' && (
          <button
            type="button"
            className="sai-runtime__action"
            onClick={() => void start()}
            disabled={starting || health === 'up'}
          >
            {starting ? '啟動中…' : health === 'up' ? '已連線' : '啟動 Sai'}
          </button>
        )}
      </div>

      {detail && <p className="sai-settings__hint">{detail}</p>}
      {health === 'unavailable' && (
        <p className="sai-settings__hint">
          這個按鈕由開發伺服器提供。手動啟動：
          <code>python -m sai.runtime.server --port 8787</code>
        </p>
      )}
    </section>
  )
}
