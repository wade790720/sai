import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { breadcrumb } from './adapter/buildScene'
import type { KnowledgeNavState } from './adapter/types'
import { displayKnowledgeName } from '../../i18n/knowledgeDisplay'

export function KnowledgeBreadcrumb({
  nav,
  onJump,
}: {
  nav: KnowledgeNavState
  onJump: (level: KnowledgeNavState['level'] | 'root', id?: string) => void
}) {
  const { t } = useTranslation(['knowledge', 'common'])
  const items = breadcrumb(nav)

  function labelFor(item: (typeof items)[number]): string {
    if (item.id === 'sai') return t('crumb.sai')
    if (item.id === 'knowledge') return t('crumb.knowledge')
    return displayKnowledgeName(item.id, item.label, t)
  }

  return (
    <nav className="ku-breadcrumb" aria-label={t('breadcrumbAria')}>
      <Link to="/" className="ku-back-map">
        {t('common:nav.backToMap')}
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
            {labelFor(item)}
          </button>
        </span>
      ))}
    </nav>
  )
}
