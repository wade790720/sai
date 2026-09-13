import { AnimatePresence, motion } from 'motion/react'
import { useTranslation } from 'react-i18next'
import { fadeSlide } from '../../design/motion'
import { StatusBadge } from '../docs/components/StatusBadge'
import type { SaiScene } from '../../lib/sai-docs/types'

interface SceneInspectorProps {
  scene: SaiScene
  selectedId: string | null
  onEnter: (path: string) => void
  onClose: () => void
}

export function SceneInspector({ scene, selectedId, onEnter, onClose }: SceneInspectorProps) {
  const { t } = useTranslation(['architecture', 'common'])
  const node = selectedId ? scene.nodes.find((n) => n.id === selectedId) : null
  const relations = node
    ? scene.relations.filter((r) => r.source === node.id || r.target === node.id)
    : []

  return (
    <AnimatePresence>
      {node && (
        <motion.aside className="scene-inspector" {...fadeSlide} aria-label={t('inspectorAria')}>
          <div className="scene-inspector__head">
            <h2>{node.name.toUpperCase()}</h2>
            <button
              type="button"
              className="scene-inspector__close"
              onClick={onClose}
              aria-label={t('common:actions.close')}
            >
              ×
            </button>
          </div>

          <h3>{t('purpose')}</h3>
          <p className="scene-inspector__type">{node.type}</p>

          <h3>{t('status')}</h3>
          <StatusBadge status={node.status} />

          {relations.length > 0 && (
            <>
              <h3>{t('relations')}</h3>
              <ul className="scene-inspector__relations">
                {relations.map((r) => (
                  <li key={`${r.source}-${r.target}-${r.type}`}>
                    {r.source} → {r.target} <em>{r.type}</em>
                  </li>
                ))}
              </ul>
            </>
          )}

          {node.enterPath ? (
            <button type="button" className="scene-inspector__enter" onClick={() => onEnter(node.enterPath!)}>
              {t('enter')}
            </button>
          ) : (
            <p className="scene-inspector__leaf">{t('noDeeper')}</p>
          )}
        </motion.aside>
      )}
    </AnimatePresence>
  )
}
