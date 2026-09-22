import { useEffect, useRef, useState } from 'react'
import { runtimeCognitionJob, type CognitionJobStatus } from '../../lib/runtimeApi'

const POLL_INTERVAL_MS = 2500

/**
 * WORLD-001E.2 — quiet polling for one turn's background cognition job.
 * No websocket: /v1/chat already tells the UI the job_id and its initial
 * status (PENDING); this just re-fetches GET /v1/cognition/jobs/{id} every
 * few seconds until it reaches a terminal state, then stops. Never blocks
 * input, never shows a percentage — the caller decides what (if anything)
 * to render for PENDING/RUNNING/SUCCEEDED/FAILED.
 */
export function useCognitionJobStatus(
  jobId: string | undefined,
  initialStatus: CognitionJobStatus | undefined,
): CognitionJobStatus | undefined {
  const [status, setStatus] = useState<CognitionJobStatus | undefined>(initialStatus)
  const cancelled = useRef(false)

  useEffect(() => {
    cancelled.current = false
    if (!jobId) return undefined
    setStatus(initialStatus)
    if (initialStatus === 'SUCCEEDED' || initialStatus === 'FAILED') return undefined

    let timer: ReturnType<typeof setTimeout> | undefined
    const poll = async () => {
      try {
        const job = await runtimeCognitionJob(jobId)
        if (cancelled.current) return
        setStatus(job.status)
        if (job.status === 'PENDING' || job.status === 'RUNNING') {
          timer = setTimeout(poll, POLL_INTERVAL_MS)
        }
      } catch {
        // A transient fetch failure (e.g. the runtime restarted mid-poll)
        // is not itself a job failure — just try again next tick rather
        // than showing the turn's own answer as broken.
        if (!cancelled.current) timer = setTimeout(poll, POLL_INTERVAL_MS)
      }
    }
    timer = setTimeout(poll, POLL_INTERVAL_MS)

    return () => {
      cancelled.current = true
      if (timer) clearTimeout(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- initialStatus intentionally only seeds the first render
  }, [jobId])

  return status
}
