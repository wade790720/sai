import { useEffect, useRef, useState } from 'react'
import type { ElementContent } from 'hast'
import type { Part, Plain } from './originalParts'

/** How long the worker may take for one answer. A parser that needs longer is stopped, and the text shows as it is. */
const PATIENCE = 10_000

/** `places`: the parts of each place, see `Part`. */
interface Drawing { places: ElementContent[][][]; done: boolean; deep: boolean; plain: Plain | '' }
const NOTHING: Drawing = { places: [], done: false, deep: false, plain: '' }

/** `content` read by a worker, the elements to draw a part at a time: the next part is asked for in the frame that shows the one before it, which library.css needs. */
export function useDrawing(content: string): Drawing {
  const [drawing, setDrawing] = useState(NOTHING)
  const next = useRef<() => void>(undefined)
  useEffect(() => {
    let worker: Worker
    try { worker = new Worker(new URL('./originalParts.worker.ts', import.meta.url), { type: 'module' }) } catch {
      const failed = window.setTimeout(() => setDrawing({ ...NOTHING, done: true, plain: 'failed' }))
      return () => window.clearTimeout(failed)
    }
    let timer: number | undefined
    const stop = () => { window.clearTimeout(timer); worker.terminate() }
    const giveUp = (plain: Plain) => { stop(); setDrawing({ ...NOTHING, done: true, plain }) }
    const ask = (message: string | null) => {
      timer = window.setTimeout(() => giveUp('failed'), PATIENCE)
      worker.postMessage(message)
    }
    worker.onmessage = ({ data }: MessageEvent<Part>) => {
      window.clearTimeout(timer)
      if ('plain' in data) { giveUp(data.plain); return }
      if (data.last) stop()
      setDrawing((d) => {
        const places = [...d.places]
        places[data.place] = [...(places[data.place] ?? []), data.nodes]
        return { places, done: data.last, deep: data.deep, plain: '' }
      })
    }
    worker.onerror = (e) => { e.preventDefault(); giveUp('failed') }
    next.current = () => ask(null)
    ask(content)
    return () => { stop(); setDrawing(NOTHING) }
  }, [content])
  useEffect(() => {
    if (!drawing.places.length || drawing.done) return
    const frame = requestAnimationFrame(() => next.current?.())
    return () => cancelAnimationFrame(frame)
  }, [drawing])
  return drawing
}
