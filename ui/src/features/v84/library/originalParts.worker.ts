import { partsOf } from './originalParts'

/** Gets the Markdown first, then null for each further part, so a part travels only when the one before it is on the page. */
let parts: ReturnType<typeof partsOf> | null = null
self.onmessage = ({ data }: MessageEvent<string | null>) => {
  if (data !== null) parts = partsOf(data)
  const next = parts?.next()
  if (next?.value) self.postMessage(next.value)
}
