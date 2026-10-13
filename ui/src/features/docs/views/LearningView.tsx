import { useTranslation } from 'react-i18next'
import { useMemo, useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import type { DocsBundle } from '../types'

export function LearningView() {
  const { t } = useTranslation('docs')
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
      <h1 tabIndex={-1} data-reading-heading>{t('reading.views.learning')}</h1>
      {bundle.lessons.length === 0 ? (
        <p className="docs-empty">{t('reading.views.noHistory')}</p>
      ) : (
        <div className="docs-grid-2">
          <div>
            <h3>{t('reading.views.byArea')}</h3>
            <ul className="docs-kv">
              {groups.map(([area, n]) => (
                <li key={area}>
                  <span>{area}</span>
                  <em>{n}</em>
                </li>
              ))}
            </ul>
            <h3 className="docs-mt">{t('reading.views.lessons')}</h3>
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
                <h3>{t('reading.views.lesson')}</h3>
                <p>{lesson.text}</p>
                <p className="docs-muted">
                  {t('reading.views.source')}: {lesson.task_id} · {lesson.result} · {lesson.timestamp?.slice(0, 10)}
                </p>
                {lesson.area && <p className="docs-muted">{t('reading.views.area')}: {lesson.area}</p>}
              </>
            )}
          </aside>
        </div>
      )}
    </div>
  )
}
