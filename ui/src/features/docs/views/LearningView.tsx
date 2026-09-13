import { useMemo, useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import type { DocsBundle } from '../types'

export function LearningView() {
  const bundle = useOutletContext<DocsBundle>()
  const [selected, setSelected] = useState(0)

  const groups = useMemo(() => {
    const map = new Map<string, number>()
    for (const lesson of bundle.lessons) {
      const area = lesson.area || 'General'
      map.set(area, (map.get(area) || 0) + 1)
    }
    return [...map.entries()].sort((a, b) => b[1] - a[1])
  }, [bundle.lessons])

  const lesson = bundle.lessons[selected]

  return (
    <div className="docs-view">
      <h2>Learning</h2>
      {bundle.lessons.length === 0 ? (
        <p className="docs-empty">Not enough history yet.</p>
      ) : (
        <div className="docs-grid-2">
          <div>
            <h3>By area</h3>
            <ul className="docs-kv">
              {groups.map(([area, n]) => (
                <li key={area}>
                  <span>{area}</span>
                  <em>{n}</em>
                </li>
              ))}
            </ul>
            <h3 className="docs-mt">Lessons</h3>
            <ul className="docs-list">
              {bundle.lessons.map((l, i) => (
                <li key={`${l.task_id}-${i}`}>
                  <button type="button" className={selected === i ? 'is-active' : ''} onClick={() => setSelected(i)}>
                    {l.text.slice(0, 80)}
                    {l.text.length > 80 ? '…' : ''}
                  </button>
                </li>
              ))}
            </ul>
          </div>
          <aside className="docs-panel">
            {lesson && (
              <>
                <h3>Lesson</h3>
                <p>{lesson.text}</p>
                <p className="docs-muted">
                  Source: {lesson.task_id} · {lesson.result} · {lesson.timestamp?.slice(0, 10)}
                </p>
                {lesson.area && <p className="docs-muted">Area: {lesson.area}</p>}
              </>
            )}
          </aside>
        </div>
      )}
    </div>
  )
}
