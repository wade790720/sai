import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import knowledgePayload from '../../generated/knowledge.bundle.json'
import {
  buildScene,
  enterSelection,
  findNode,
  goBack,
  initialNav,
  validateLayoutAgainstBundle,
} from './adapter/buildScene'
import type { KnowledgeExportPayload, KnowledgeNavState } from './adapter/types'
import { KnowledgeBreadcrumb } from './KnowledgeBreadcrumb'
import { KnowledgeInspector } from './KnowledgeInspector'
import { KnowledgeCanvas } from './scene/KnowledgeCanvas'
import './knowledge-universe.css'

const payload = knowledgePayload as KnowledgeExportPayload

export function KnowledgeUniverseApp() {
  const [nav, setNav] = useState<KnowledgeNavState>(initialNav)
  const layoutErrors = useMemo(() => validateLayoutAgainstBundle(payload), [])
  const scene = useMemo(() => buildScene(payload, nav), [nav])
  const selected = findNode(scene, nav.selectedId)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA') return
      if (e.key === 'Escape' || e.key === 'Backspace') {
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
        // infer cluster from layout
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
      setNav({ level: 'galaxy', domainId: id, conceptId: null, selectedId: id })
      return
    }
    if (level === 'concept' && id && nav.domainId) {
      setNav({ level: 'concept', domainId: nav.domainId, conceptId: id, selectedId: id })
    }
  }

  const canEnter =
    Boolean(selected) &&
    ((selected?.kind === 'domain' && nav.level === 'universe') ||
      (selected?.kind === 'concept' && nav.level === 'galaxy'))

  return (
    <div className="ku-shell">
      <header className="ku-header">
        <div>
          <KnowledgeBreadcrumb nav={nav} onJump={onJump} />
          <h1>{scene.title}</h1>
          <p className="ku-muted">
            Knowledge Lens · curated semantic placement · not embeddings ·{' '}
            <Link to="/map">Architecture Zoom</Link>
          </p>
        </div>
        <div className="ku-header__meta">
          <span className="ku-chip">K-002 PROTOTYPE</span>
          <span className="ku-chip">{scene.placementMethod}</span>
        </div>
      </header>

      {layoutErrors.length > 0 && (
        <div className="ku-error">
          Layout validation failed: {layoutErrors.join('; ')}
        </div>
      )}

      <div className="ku-body">
        <div className="ku-stage">
          <KnowledgeCanvas
            scene={scene}
            selectedId={nav.selectedId}
            onSelect={onSelect}
            onEnter={(id) => onEnter(id)}
            onClear={() => setNav((n) => ({ ...n, selectedId: null }))}
          />
        </div>
        <KnowledgeInspector
          node={selected || null}
          placementMethod={scene.placementMethod}
          canEnter={canEnter}
          onEnter={() => onEnter()}
        />
      </div>
    </div>
  )
}
