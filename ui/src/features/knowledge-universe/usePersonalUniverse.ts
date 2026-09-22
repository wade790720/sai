import { useCallback, useEffect, useState } from 'react'
import {
  runtimeConfirmCandidate,
  runtimeGrowth,
  runtimeRejectCandidate,
  runtimeUniverse,
  type GrowthEvent,
  type KnowledgeCandidate,
  type PersonalUniverseView,
} from '../../lib/runtimeApi'

/**
 * The one fetch of the live Personal Universe (LIVING-003-LIVE-002B).
 *
 * Both `PersonalUniversePanel` (2D list) and the 3D canvas's runtime-node
 * merge (`adapter/mergeRuntime.ts`) need the same `/v1/universe` read; this
 * is the shared boundary so neither polls it independently — one fetch, one
 * piece of state, two views onto it.
 */
export interface PersonalUniverseState {
  view: PersonalUniverseView | null
  events: GrowthEvent[]
  error: string | null
  busy: boolean
  reload: () => Promise<void>
  confirm: (id: string) => Promise<KnowledgeCandidate | null>
  reject: (id: string, reason?: string) => Promise<KnowledgeCandidate | null>
}

export function usePersonalUniverse(): PersonalUniverseState {
  const [view, setView] = useState<PersonalUniverseView | null>(null)
  const [events, setEvents] = useState<GrowthEvent[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const reload = useCallback(async () => {
    setError(null)
    try {
      const [universe, growth] = await Promise.all([runtimeUniverse(), runtimeGrowth(12)])
      setView(universe)
      setEvents(growth.events)
    } catch (err) {
      setError(
        err instanceof Error ? err.message : '無法連線 runtime — 啟動後才看得到即時成長',
      )
    }
  }, [])

  useEffect(() => {
    void reload()
  }, [reload])

  const confirm = useCallback(
    async (id: string) => {
      setBusy(true)
      try {
        const updated = await runtimeConfirmCandidate(id)
        await reload()
        return updated
      } catch (err) {
        setError(err instanceof Error ? err.message : '操作失敗')
        return null
      } finally {
        setBusy(false)
      }
    },
    [reload],
  )

  const reject = useCallback(
    async (id: string, reason = '') => {
      setBusy(true)
      try {
        const updated = await runtimeRejectCandidate(id, reason)
        await reload()
        return updated
      } catch (err) {
        setError(err instanceof Error ? err.message : '操作失敗')
        return null
      } finally {
        setBusy(false)
      }
    },
    [reload],
  )

  return { view, events, error, busy, reload, confirm, reject }
}
