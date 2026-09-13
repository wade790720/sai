import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import knowledgePayload from '../../generated/knowledge.bundle.json'
import {
  buildScene,
  enterGalaxy,
  enterSelection,
  findNode,
  goBack,
  initialNav,
  validateLayoutAgainstBundle,
} from './adapter/buildScene'
import type { KnowledgeExportPayload, KnowledgeNavState } from './adapter/types'
import { ConceptDetailPanel } from './ConceptDetailPanel'
import { KnowledgeBreadcrumb } from './KnowledgeBreadcrumb'
import { KnowledgeInspector } from './KnowledgeInspector'
import { KnowledgeLegend } from './KnowledgeLegend'
import { SceneObjectNav } from './SceneObjectNav'
import { KnowledgeCanvas } from './scene/KnowledgeCanvas'
import { useViewportMode } from './useViewportMode'
import { LanguageSwitcher } from '../../i18n/LanguageSwitcher'
import { displayKnowledgeName } from '../../i18n/knowledgeDisplay'
import './knowledge-universe.css'

const payload = knowledgePayload as KnowledgeExportPayload

function isTextEditingTarget(el: EventTarget | null): boolean {
  if (!(el instanceof HTMLElement)) return false
  const tag = el.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true
  if (el.isContentEditable) return true
  return Boolean(el.closest('[contenteditable="true"]'))
}

export function KnowledgeUniverseApp() {
  const { t } = useTranslation(['knowledge', 'common'])
  const [nav, setNav] = useState<KnowledgeNavState>(initialNav)
  const viewport = useViewportMode()
  const layoutErrors = useMemo(() => validateLayoutAgainstBundle(payload), [])
  const scene = useMemo(() => buildScene(payload, nav), [nav])
  const selected = findNode(scene, nav.selectedId)
  const atConcept = nav.level === 'concept' && Boolean(nav.conceptId)
  const mobile = viewport === 'mobile'
  const canGoBack = nav.level !== 'universe'

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isTextEditingTarget(e.target)) return
      if (e.key === 'Escape') {
        e.preventDefault()
        setNav((n) => goBack(n))
        return
      }
      if (e.key === 'Backspace') {
        e.preventDefault()
        setNav((n) => goBack(n))
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  function onSelect(id: string) {
    setNav((n) => ({ ...n, selectedId: id }))
  }

  function onEnter(id?: string) {
    setNav((n) => {
      const withSel = id ? { ...n, selectedId: id } : n
      if (withSel.selectedId?.startsWith('concept.') && !withSel.domainId) {
        const lc = payload.layout.concepts.find((c) => c.knowledge_ref === withSel.selectedId)
        if (lc) {
          return {
            level: 'concept',
            domainId: lc.cluster,
            conceptId: withSel.selectedId,
            selectedId: withSel.selectedId,
          }
        }
      }
      return enterSelection(withSel)
    })
  }

  function onJump(level: KnowledgeNavState['level'] | 'root', id?: string) {
    if (level === 'root' || level === 'universe') {
      setNav(initialNav())
      return
    }
    if (level === 'galaxy' && id) {
      setNav(enterGalaxy(id))
      return
    }
    if (level === 'concept' && id) {
      const domainId =
        nav.domainId ||
        payload.layout.concepts.find((c) => c.knowledge_ref === id)?.cluster ||
        null
      if (domainId) {
        setNav({ level: 'concept', domainId, conceptId: id, selectedId: id })
      }
    }
  }

  function onBack() {
    setNav((n) => goBack(n))
  }

  const canEnter =
    Boolean(selected) &&
    ((selected?.kind === 'domain' && nav.level === 'universe') ||
      (selected?.kind === 'concept' && nav.level === 'galaxy'))

  const sceneNav = (
    <SceneObjectNav
      scene={scene}
      selectedId={nav.selectedId}
      canEnterSelected={canEnter}
      onSelect={onSelect}
      onEnter={onEnter}
      onBack={onBack}
      canGoBack={canGoBack}
    />
  )

  const detail = atConcept && nav.conceptId ? (
    <div className="ku-side">
      <KnowledgeInspector
        node={selected || null}
        placementMethod={scene.placementMethod}
        canEnter={false}
        onEnter={() => undefined}
        compact
      />
      <ConceptDetailPanel payload={payload} conceptId={nav.conceptId} />
    </div>
  ) : (
    <KnowledgeInspector
      node={selected || null}
      placementMethod={scene.placementMethod}
      canEnter={canEnter}
      onEnter={() => onEnter()}
    />
  )

  const sceneTitle =
    nav.level === 'universe'
      ? t('title')
      : displayKnowledgeName(
          (nav.level === 'galaxy' ? nav.domainId : nav.conceptId) || '',
          scene.title,
          t,
        )

  return (
    <div
      className={`ku-shell ${atConcept ? 'ku-shell--concept' : ''} ku-shell--${viewport}`}
    >
      <header className="ku-header">
        <div className="ku-header__main">
          <KnowledgeBreadcrumb nav={nav} onJump={onJump} />
          <h1>{sceneTitle}</h1>
          <p className="ku-muted">
            {t('subtitle')} · <Link to="/map">{t('common:nav.architectureZoom')}</Link>
          </p>
        </div>
        <div className="ku-header__meta">
          <LanguageSwitcher />
          <span className="ku-chip">K-002.1B</span>
          <span className="ku-chip">{scene.placementMethod}</span>
          {!mobile && <KnowledgeLegend />}
        </div>
      </header>

      {layoutErrors.length > 0 && (
        <div className="ku-error" role="alert">
          {t('layoutFailed', { errors: layoutErrors.join('; ') })}
        </div>
      )}

      {mobile ? (
        <div className="ku-body ku-body--mobile">
          <div className="ku-mobile-primary">
            {sceneNav}
            <details className="ku-mobile-preview">
              <summary>{t('spatialPreview')}</summary>
              <div className="ku-stage ku-stage--compact">
                <KnowledgeCanvas
                  scene={scene}
                  selectedId={nav.selectedId}
                  onSelect={onSelect}
                  onEnter={(id) => onEnter(id)}
                  onClear={() => setNav((n) => ({ ...n, selectedId: null }))}
                  compact
                />
              </div>
            </details>
          </div>
          {detail}
          <KnowledgeLegend />
        </div>
      ) : (
        <div className={`ku-body ${atConcept ? 'ku-body--concept' : ''}`}>
          <div className="ku-stage">
            <KnowledgeCanvas
              scene={scene}
              selectedId={nav.selectedId}
              onSelect={onSelect}
              onEnter={(id) => onEnter(id)}
              onClear={() => setNav((n) => ({ ...n, selectedId: null }))}
            />
          </div>
          <div className="ku-rail">
            {sceneNav}
            {detail}
          </div>
        </div>
      )}
    </div>
  )
}
