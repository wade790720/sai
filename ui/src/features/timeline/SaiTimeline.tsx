import type { SaiEvent, WorldState } from '../../types/sai'

export interface TimelinePoint {
  id: string
  time: string
  label: string
  world?: WorldState
}

interface SaiTimelineProps {
  points: TimelinePoint[]
  activeId: string | null
  onSelect: (id: string) => void
}

export function SaiTimeline({ points, activeId, onSelect }: SaiTimelineProps) {
  return (
    <aside className="sai-timeline" aria-label="Recent mind state">
      <div className="sai-timeline__rail" />
      {points.map((p) => (
        <button
          key={p.id}
          type="button"
          className={`sai-timeline__point ${activeId === p.id ? 'is-active' : ''}`}
          onClick={() => onSelect(p.id)}
          title={`${p.time} ${p.label}`}
        >
          <span className="sai-timeline__dot" />
          <span className="sai-timeline__time">{p.time}</span>
          <span className="sai-timeline__label">{p.label}</span>
        </button>
      ))}
    </aside>
  )
}

export function eventsToTimeline(events: SaiEvent[], world: WorldState): TimelinePoint[] {
  return events.slice(0, 8).map((e) => ({
    id: e.id,
    time: e.timestamp,
    label: shorten(e.label),
    world,
  }))
}

function shorten(label: string): string {
  if (label.toLowerCase().includes('universe')) return 'Universe'
  if (label.toLowerCase().includes('world')) return 'WorldState'
  if (label.toLowerCase().includes('decision') || label.toLowerCase().includes('command'))
    return 'Decision'
  if (label.toLowerCase().includes('perception') || label.toLowerCase().includes('app'))
    return 'Perception'
  if (label.toLowerCase().includes('memory')) return 'Memory'
  return label.split(' ')[0] ?? label
}
