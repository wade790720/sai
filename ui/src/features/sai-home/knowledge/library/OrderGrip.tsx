import { useRef } from 'react'
import { orderKeyDown } from './shelfGesture'

/** The grip on a shelf row. Arrow keys reorder. A click picks the row up. A drag reports where it was let go. */
export function OrderGrip({
  index, count, label, pressed, testId, sourceId, onMove, onPick, onDrag,
}: {
  index: number
  count: number
  label: string
  pressed?: boolean
  testId?: string
  sourceId?: string
  onMove: (from: number, to: number) => void
  onPick?: () => void
  onDrag: (from: number, x: number, y: number) => void
}) {
  const session = useRef({ drag: false, live: false, x: 0, y: 0 })
  return (
    <button
      type="button"
      className={`sai-grip${pressed ? ' is-on' : ''}`}
      data-testid={testId}
      data-source-id={sourceId}
      aria-label={label}
      title={label}
      aria-pressed={pressed || undefined}
      onKeyDown={(event) => orderKeyDown(event, index, count, (to) => onMove(index, to))}
      onPointerDown={(event) => {
        if (event.button !== 0) return
        session.current = { drag: false, live: true, x: event.clientX, y: event.clientY }
        event.currentTarget.setPointerCapture(event.pointerId)
      }}
      onPointerMove={(event) => {
        const now = session.current
        if (!now.live) return
        if (Math.hypot(event.clientX - now.x, event.clientY - now.y) > 4) now.drag = true
      }}
      onPointerUp={(event) => {
        const now = session.current
        if (!now.live) return
        now.live = false
        if (now.drag) onDrag(index, event.clientX, event.clientY)
      }}
      onClick={(event) => {
        if (session.current.drag) {
          event.preventDefault()
          event.stopPropagation()
          session.current.drag = false
          return
        }
        onPick?.()
      }}
    >⋮⋮</button>
  )
}
