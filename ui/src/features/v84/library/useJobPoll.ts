import { useEffect, useEffectEvent } from 'react'
import { RuntimeHttpError } from '../../../lib/runtimeApi'

interface JobPoll<J> {
  every: number
  running: (job: J) => boolean
  setJob: (job: J | null) => void
  onDone: (job: J) => void
  /** The runtime answered with an error, so the job is dropped. `gone`: the runtime does not know it (404). */
  onStop: (gone: boolean) => void
}

/** Reads a running job until it ends. A read that gets no answer is tried again; any error answer stops. */
export function useJobPoll<J extends { id: string }>(job: J | null, read: (id: string) => Promise<J>, { every, running, setJob, onDone, onStop }: JobPoll<J>): void {
  const id = job && running(job) ? job.id : null
  const readJob = useEffectEvent(read)
  const answered = useEffectEvent((next: J): boolean => {
    setJob(next)
    const again = running(next)
    if (!again) onDone(next)
    return again
  })
  const refused = useEffectEvent((err: RuntimeHttpError) => {
    setJob(null)
    onStop(err.status === 404)
  })
  useEffect(() => {
    if (!id) return
    let live = true
    let timer = 0
    const poll = () => {
      timer = window.setTimeout(() => {
        void readJob(id).then((next) => { if (live && answered(next)) poll() }, (err: unknown) => {
          if (!live) return
          if (err instanceof RuntimeHttpError) refused(err)
          else poll()
        })
      }, every)
    }
    poll()
    return () => { live = false; window.clearTimeout(timer) }
  }, [id, every])
}
