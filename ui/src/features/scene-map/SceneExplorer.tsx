import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { AnimatePresence, motion } from 'motion/react'
import { useTranslation } from 'react-i18next'
import { motionSlow } from '../../design/motion'
import { breadcrumbFor, getScene, ROOT_SCENE_PATH } from '../../lib/sai-docs/scene-registry'
import type { SceneLenses } from '../../lib/sai-docs/types'
import { SceneMapLens } from './SceneMapLens'
import { SceneBoardLens } from '../board3d/SceneBoardLens'
import { SceneFlowLens } from './SceneFlowLens'
import { SceneStatusLens } from './SceneStatusLens'
import { SceneHistoryLens } from './SceneHistoryLens'
import { SceneInspector } from './SceneInspector'
import { SourceViewer } from './SourceViewer'
import { StatusBadge } from '../docs/components/StatusBadge'

// `board` is the 3D circuit board. It shows the live runtime, so it exists only
// at the root scene - there is no runtime behind a child scene's docs.
type LensId = keyof SceneLenses | 'board'
const LENS_ORDER: LensId[] = ['board', 'map', 'flow', 'status', 'history']

function hasLens(scene: { path: string; lenses: SceneLenses }, lens: LensId): boolean {
  return lens === 'board' ? scene.path === ROOT_SCENE_PATH : Boolean(scene.lenses[lens])
}

function toUrl(path: string): string {
  return path === ROOT_SCENE_PATH ? '/map' : `/map/${path.slice(ROOT_SCENE_PATH.length + 1)}`
}

function parentOf(path: string): string | null {
  const idx = path.lastIndexOf('/')
  return idx === -1 ? null : path.slice(0, idx)
}

export function SceneExplorer() {
  const { t } = useTranslation(['architecture', 'common'])
  const params = useParams()
  const navigate = useNavigate()
  const splat = params['*'] ?? ''
  const currentPath = splat ? `${ROOT_SCENE_PATH}/${splat}` : ROOT_SCENE_PATH

  const scene = getScene(currentPath)
  const breadcrumb = useMemo(() => breadcrumbFor(currentPath), [currentPath])

  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [lens, setLens] = useState<LensId>(currentPath === ROOT_SCENE_PATH ? 'board' : 'map')
  const [sourceOpen, setSourceOpen] = useState(false)

  useEffect(() => {
    setSelectedId(null)
    setSourceOpen(false)
    if (scene && !hasLens(scene, lens)) setLens('map')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentPath])

  function goTo(path: string) {
    navigate(toUrl(path))
  }

  function goUp() {
    const parent = parentOf(currentPath)
    if (parent) goTo(parent)
  }

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const target = e.target as HTMLElement | null
      const typing = target && ['INPUT', 'TEXTAREA'].includes(target.tagName)
      if (e.key === 'Escape') {
        if (sourceOpen) setSourceOpen(false)
        else if (selectedId) setSelectedId(null)
        else goUp()
      } else if (e.key === 'Backspace' && !typing) {
        goUp()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentPath, selectedId, sourceOpen])

  const lensLabels: Record<LensId, string> = {
    board: t('lens.board'),
    map: t('lens.map'),
    flow: t('lens.flow'),
    status: t('lens.status'),
    history: t('lens.history'),
  }

  return (
    <div className="scene-explorer">
      <header className="scene-explorer__header">
        <div className="scene-explorer__brand">
          <Link to="/" className="scene-explorer__back" title={t('common:nav.liveShell')}>
            {t('common:nav.backToSai')}
          </Link>
          {/* The /docs portal exists in a dev build only (DEV-DOCS-PORTAL-001). */}
          {import.meta.env.DEV && (
            <Link to="/docs" className="scene-explorer__back" title={t('common:nav.docsTitle')}>
              {t('common:nav.docs')}
            </Link>
          )}
        </div>

        <nav className="scene-breadcrumb" aria-label={t('breadcrumbAria')}>
          {breadcrumb.map((crumb, i) => (
            <span key={crumb.path} className="scene-breadcrumb__segment">
              {i > 0 && <span className="scene-breadcrumb__sep">/</span>}
              {i === breadcrumb.length - 1 ? (
                <span className="is-current">{crumb.name.toUpperCase()}</span>
              ) : (
                <button type="button" onClick={() => goTo(crumb.path)}>
                  {crumb.name.toUpperCase()}
                </button>
              )}
            </span>
          ))}
        </nav>

        {scene && (
          <div className="scene-explorer__lenses" role="tablist" aria-label={t('lensAria')}>
            {LENS_ORDER.filter((l) => hasLens(scene, l)).map((l) => (
              <button
                key={l}
                type="button"
                role="tab"
                aria-selected={lens === l}
                className={lens === l ? 'is-active' : ''}
                onClick={() => setLens(l)}
              >
                {lensLabels[l]}
              </button>
            ))}
            <button type="button" className="scene-explorer__source-btn" onClick={() => setSourceOpen(true)}>
              {t('viewSource')}
            </button>
          </div>
        )}
      </header>

      <AnimatePresence mode="wait">
        {scene ? (
          <motion.main
            key={currentPath}
            className="scene-explorer__stage"
            initial={{ opacity: 0, scale: 0.965 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0, scale: 1.03 }}
            transition={motionSlow}
          >
            <div className="scene-explorer__intro">
              <p>{scene.description}</p>
              <StatusBadge status={scene.status} />
            </div>

            {lens === 'board' && (
              <SceneBoardLens scene={scene} selectedId={selectedId} onSelect={setSelectedId} onEnter={goTo} />
            )}
            {lens === 'map' && (
              <SceneMapLens scene={scene} selectedId={selectedId} onSelect={setSelectedId} onEnter={goTo} />
            )}
            {lens === 'flow' && <SceneFlowLens scene={scene} />}
            {lens === 'status' && <SceneStatusLens scene={scene} />}
            {lens === 'history' && <SceneHistoryLens scene={scene} />}
          </motion.main>
        ) : (
          <motion.main
            key={currentPath}
            className="scene-explorer__stage scene-explorer__stage--empty"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={motionSlow}
          >
            <p>{t('emptyScene')}</p>
            <StatusBadge status="planned" />
            <button type="button" onClick={goUp}>
              ← {t('common:actions.back')}
            </button>
          </motion.main>
        )}
      </AnimatePresence>

      {scene && (
        <>
          <SceneInspector scene={scene} selectedId={selectedId} onEnter={goTo} onClose={() => setSelectedId(null)} />
          <SourceViewer open={sourceOpen} path={scene.path} raw={scene.raw} onClose={() => setSourceOpen(false)} />
        </>
      )}
    </div>
  )
}
