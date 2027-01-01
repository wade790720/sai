import { partsOf } from '../features/v84/library/originalParts'
import type { Part } from '../features/v84/library/originalParts'

/** The worker of `useDrawing` in the test's own thread, because happy-dom has none. For vi.stubGlobal('Worker', PartsWorker). */
export class PartsWorker {
  onmessage: ((e: { data: Part }) => void) | null = null
  limit?: number
  private parts: ReturnType<typeof partsOf> | null = null
  private live = true
  postMessage(message: string | null) {
    if (message !== null) this.parts = partsOf(message, this.limit)
    const next = this.parts?.next().value
    if (next) queueMicrotask(() => { if (this.live) this.onmessage?.({ data: structuredClone(next) }) })
  }
  terminate() { this.live = false }
}
