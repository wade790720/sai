import { useMemo, useState } from 'react'
import { StatusBadge } from '../docs/components/StatusBadge'
import { historyFor } from '../../lib/sai-docs/scene-registry'
import type { LogEntry } from '../docs/types'
import type { SaiScene } from '../../lib/sai-docs/types'

export function SceneHistoryLens({ scene }: { scene: SaiScene }) {
  const entries = useMemo(() => historyFor(scene), [scene])
  const [selected, setSelected] = useState<LogEntry | null>(null)

  if (entries.length === 0) {
    return <p className="docs-empty">No development history recorded for this scene yet.</p>
  }

  return (
    <div className="docs-dev-split">
      <ul className="docs-timeline">
        {entries.map((e) => (
          <li key={`${e.timestamp}-${e.task_id}`}>
            <button
              type="button"
              onClick={() => setSelected(e)}
              className={selected?.timestamp === e.timestamp ? 'is-active' : ''}
            >
              <time>{e.timestamp?.slice(0, 16)}</time>
              <strong>{e.task_id}</strong>
              <StatusBadge status={e.result} />
              <span>{e.objective}</span>
            </button>
          </li>
        ))}
      </ul>
      <aside className="docs-panel">
        {selected ? (
          <>
            <h3>{selected.task_id}</h3>
            <StatusBadge status={selected.result} />
            <p>{selected.objective}</p>
            {selected.changes?.length ? (
              <>
                <h4>Changes</h4>
                <ul>
                  {selected.changes.map((c, i) => (
                    <li key={i}>{typeof c === 'string' ? c : JSON.stringify(c)}</li>
                  ))}
                </ul>
              </>
            ) : null}
            {selected.lessons?.length ? (
              <>
                <h4>Lessons</h4>
                <ul>
                  {selected.lessons.map((l, i) => (
                    <li key={i}>{typeof l === 'string' ? l : JSON.stringify(l)}</li>
                  ))}
                </ul>
              </>
            ) : null}
            {selected.next_action && (
              <>
                <h4>Next</h4>
                <p>{selected.next_action}</p>
              </>
            )}
          </>
        ) : (
          <p className="docs-muted">Select a log entry.</p>
        )}
      </aside>
    </div>
  )
}
