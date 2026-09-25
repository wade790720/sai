import { useCallback, useEffect, useState } from 'react'
import {
  runtimeConfirmCandidate,
  runtimeGrowth,
  runtimeRejectCandidate,
  runtimeReviseCandidate,
  runtimeUniverse,
  RuntimeHttpError,
  runtimeWorldGraph,
  type GrowthEvent,
  type KnowledgeCandidate,
  type PersonalUniverseView,
  type PersonalWorldGraph,
} from '../../lib/runtimeApi'

/**
 * The one fetch of the live Personal Universe (LIVING-003-LIVE-002B) plus
 * the Personal World graph (WORLD-001C).
 *
 * Both `PersonalUniversePanel` (2D list) and the 3D canvas's runtime-node
 * merge (`adapter/mergeRuntime.ts`) need the same `/v1/universe` (and now
 * `/v1/world/graph`) read; this is the shared boundary so neither polls
 * either independently — one fetch, one piece of state, two views onto it.
 * `graph` is null (not an error) whenever world.enabled is off — the whole
 * Personal World pipeline including this read is off by default for real
 * user data (WORLD-001A/B/C); the 3D merge treats a null graph exactly like
 * "no Domain Candidates yet."
 */
export interface PersonalUniverseState {
  view: PersonalUniverseView | null
  graph: PersonalWorldGraph | null
  events: GrowthEvent[]
  error: string | null
  busy: boolean
  reload: () => Promise<void>
  confirm: (id: string, expectedRevision?: number) => Promise<KnowledgeCandidate | null>
  /** KNOWLEDGE-GOV-001: throws (e.g. RuntimeHttpError 409) to the editor that asked. */
  revise: (id: string, fields: Record<string, string>, expectedRevision: number) => Promise<KnowledgeCandidate>
  reject: (id: string, reason?: string) => Promise<KnowledgeCandidate | null>
}

export function usePersonalUniverse(): PersonalUniverseState {
  const [view, setView] = useState<PersonalUniverseView | null>(null)
  const [graph, setGraph] = useState<PersonalWorldGraph | null>(null)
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
    // Best-effort, separate from the block above: a Personal World graph
    // failure (e.g. the endpoint 404ing on an older runtime) must not blank
    // out the Personal Universe the person can already see.
    try {
      setGraph(await runtimeWorldGraph())
    } catch {
      setGraph(null)
    }
  }, [])

  useEffect(() => {
    void reload()
  }, [reload])

  const confirm = useCallback(
    async (id: string, expectedRevision?: number) => {
      setBusy(true)
      try {
        const updated = await runtimeConfirmCandidate(id, expectedRevision)
        await reload()
        return updated
      } catch (err) {
        // A newer edit than the one shown: not a failure of the panel — reload
        // and let the person look again before confirming.
        if (err instanceof RuntimeHttpError && err.status === 409) {
          await reload()
          return null
        }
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

  const revise = useCallback(
    async (id: string, fields: Record<string, string>, expectedRevision: number) => {
      setBusy(true)
      try {
        const { candidate } = await runtimeReviseCandidate(id, fields, expectedRevision)
        await reload()
        return candidate
      } finally {
        setBusy(false)
      }
    },
    [reload],
  )

  return { view, graph, events, error, busy, reload, confirm, reject, revise }
}
