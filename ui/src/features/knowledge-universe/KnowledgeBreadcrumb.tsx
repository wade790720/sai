import { Link } from 'react-router-dom'
import { breadcrumb } from './adapter/buildScene'
import type { KnowledgeNavState } from './adapter/types'

export function KnowledgeBreadcrumb({
  nav,
  onJump,
}: {
  nav: KnowledgeNavState
  onJump: (level: KnowledgeNavState['level'] | 'root', id?: string) => void
}) {
  const items = breadcrumb(nav)
  return (
    <nav className="ku-breadcrumb" aria-label="Knowledge path">
      <Link to="/" className="ku-back-map">
        ← Map
      </Link>
      {items.map((item, i) => (
        <span key={item.id} className="ku-breadcrumb__item">
          {i > 0 && <span className="ku-breadcrumb__sep">/</span>}
          <button
            type="button"
            onClick={() => {
              if (item.level === 'root') onJump('root')
              else if (item.level === 'universe') onJump('universe')
              else if (item.level === 'galaxy') onJump('galaxy', item.id)
              else onJump('concept', item.id)
            }}
          >
            {item.label}
          </button>
        </span>
      ))}
    </nav>
  )
}
