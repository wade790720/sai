import { useCallback, useEffect, useState, useSyncExternalStore } from 'react'
import { runtimeStatus } from '../../lib/runtimeApi'
import {
  beginReconnect,
  connectionLabel,
  getRuntimeReachability,
  noteProcessFromDevStatus,
  processLabel,
  subscribeRuntimeReachability,
  type ConnectionState,
  type ProcessState,
} from '../../lib/runtimeConnection'

/**
 * Sai Runtime process vs browser connection (RUNTIME-SETTINGS-002.3).
 * Process comes from the dev-server port check; connection from real /v1 calls.
 */

const POLL_MS = 4000

function useReachability() {
  return useSyncExternalStore(subscribeRuntimeReachability, getRuntimeReachability, getRuntimeReachability)
}

function connectionTone(connection: ConnectionState): 'ok' | 'warn' | 'bad' | 'muted' {
  if (connection === 'CONNECTED') return 'ok'
  if (connection === 'DEGRADED' || connection === 'RECONNECTING') return 'warn'
  if (connection === 'DISCONNECTED') return 'bad'
  return 'muted'
}

function processTone(process: ProcessState): 'ok' | 'warn' | 'bad' | 'muted' {
  if (process === 'RUNNING') return 'ok'
  if (process === 'STOPPED') return 'bad'
  return 'muted'
}

export function RuntimeControl({ onUp }: { onUp?: () => void }) {
  const reach = useReachability()
  const [starting, setStarting] = useState(false)
  const [detail, setDetail] = useState<string | null>(null)
  const [devUnavailable, setDevUnavailable] = useState(false)

  const checkProcess = useCallback(async () => {
    try {
      const res = await fetch('/__sai/status', { cache: 'no-store' })
      if (!res.ok) throw new Error('no dev server')
      const data = (await res.json()) as { runtimeUp?: boolean }
      setDevUnavailable(false)
      noteProcessFromDevStatus(Boolean(data.runtimeUp))
    } catch {
      setDevUnavailable(true)
      noteProcessFromDevStatus(null)
    }
  }, [])

  const checkConnection = useCallback(async () => {
    try {
      await runtimeStatus()
    } catch {
      // noteRuntimeUnreachable already recorded inside fetchJson
    }
  }, [])

  useEffect(() => {
    void checkProcess()
    void checkConnection()
    const id = setInterval(() => {
      void checkProcess()
      void checkConnection()
    }, POLL_MS)
    return () => clearInterval(id)
  }, [checkProcess, checkConnection])

  const start = useCallback(
    async (endpoint = '/__sai/ensure') => {
      setStarting(true)
      setDetail(null)
      beginReconnect()
      try {
        const res = await fetch(endpoint, { cache: 'no-store' })
        const data = (await res.json()) as {
          ok?: boolean
          runtime?: { detail?: string }
        }
        if (data.ok) {
          noteProcessFromDevStatus(true)
          onUp?.()
          // Probe real browser→runtime reachability; do not fake 已連線.
          await checkConnection()
        } else {
          noteProcessFromDevStatus(false)
          setDetail(data.runtime?.detail ?? '啟動失敗')
          await checkProcess()
        }
      } catch {
        setDevUnavailable(true)
        noteProcessFromDevStatus(null)
        setDetail('開發伺服器沒有回應')
      } finally {
        setStarting(false)
      }
    },
    [checkConnection, checkProcess, onUp],
  )

  const processRunning = reach.process === 'RUNNING'
  const connTone = connectionTone(reach.connection)
  const procTone = processTone(reach.process)

  return (
    <section className="sai-settings__standalone sai-runtime-wrap">
      <div className="sai-runtime sai-runtime--split">
        <div className="sai-runtime__copy">
          <p className="sai-runtime__title">Sai Runtime</p>
          <ul className="sai-runtime__lines">
            <li className={`is-${procTone}`}>
              <span className={`sai-runtime__mark is-${procTone}`} aria-hidden />
              {processLabel(reach.process)}
            </li>
            <li className={`is-${connTone}`}>
              <span className={`sai-runtime__mark is-${connTone}`} aria-hidden />
              {connectionLabel(reach.connection)}
            </li>
          </ul>
        </div>

        {!devUnavailable && (
          <button
            type="button"
            className="sai-runtime__action"
            onClick={() => void start(processRunning ? '/__sai/restart' : '/__sai/ensure')}
            disabled={starting}
            title={processRunning ? '重新讀取金鑰與設定' : undefined}
          >
            {starting
              ? processRunning
                ? '重啟中…'
                : '啟動中…'
              : processRunning
                ? '重新啟動'
                : '啟動'}
          </button>
        )}
      </div>
      {detail && <p className="sai-settings__hint">{detail}</p>}
      <details className="sai-runtime__adv">
        <summary>進階 · Runtime 診斷</summary>
        <dl>
          <dt>程序</dt>
          <dd>{reach.process}</dd>
          <dt>連線</dt>
          <dd>{reach.connection}</dd>
          <dt>上次成功連線</dt>
          <dd>{reach.lastSuccessAt ? new Date(reach.lastSuccessAt).toLocaleString() : '—'}</dd>
          <dt>上次連線失敗</dt>
          <dd>{reach.lastFailureAt ? new Date(reach.lastFailureAt).toLocaleString() : '—'}</dd>
        </dl>
      </details>
    </section>
  )
}
