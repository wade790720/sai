import docsBundle from '../../generated/docs.bundle.json'
import type { LogEntry } from '../../features/docs/types'
import type { RawSceneDef, SaiScene, SceneRelationModel } from './types'

const DEFAULT_LENSES = { map: true, flow: false, status: true, history: true }

function parseScene(raw: RawSceneDef, allPaths: Set<string>): SaiScene {
  const nodeIds = new Set((raw.children ?? []).map((c) => c.id))
  const relations: SceneRelationModel[] = (raw.relations ?? []).map((r) => ({
    ...r,
    internal: nodeIds.has(r.source) && nodeIds.has(r.target),
  }))

  return {
    id: raw.id,
    name: raw.name,
    type: raw.type,
    path: raw.scene.path,
    description: (raw.description ?? '').trim(),
    status: raw.status,
    nodes: (raw.children ?? []).map((c) => ({
      id: c.id,
      name: c.name,
      type: c.type,
      status: c.status,
      enterPath: c.scene && allPaths.has(c.scene) ? c.scene : null,
    })),
    relations,
    flow: raw.flow ?? [],
    lenses: { ...DEFAULT_LENSES, ...raw.views },
    raw: raw.raw ?? '',
  }
}

const rawScenes = (docsBundle as { scenes?: Record<string, RawSceneDef> }).scenes ?? {}
const knownPaths = new Set(Object.keys(rawScenes))
const registry = new Map<string, SaiScene>(
  Object.entries(rawScenes).map(([path, raw]) => [path, parseScene(raw, knownPaths)]),
)

export const ROOT_SCENE_PATH = 'sai'

export function getScene(path: string): SaiScene | undefined {
  return registry.get(path)
}

/** Breadcrumb trail from root to `path`. Segments with no registered scene fall back to a raw label. */
export function breadcrumbFor(path: string): { path: string; name: string }[] {
  const segments = path.split('/')
  const trail: { path: string; name: string }[] = []
  for (let i = 0; i < segments.length; i++) {
    const sub = segments.slice(0, i + 1).join('/')
    const scene = registry.get(sub)
    trail.push({ path: sub, name: scene?.name ?? segments[i].toUpperCase() })
  }
  return trail
}

/** Relations that reference an id outside this scene's own node set (cross-system links). */
export function externalRelations(scene: SaiScene): SceneRelationModel[] {
  return scene.relations.filter((r) => !r.internal)
}

const log = (docsBundle as { log?: LogEntry[] }).log ?? []

/** Development log entries that mention this scene or one of its children — best-effort tagging. */
export function historyFor(scene: SaiScene): LogEntry[] {
  const keywords = [scene.id, scene.name, ...scene.nodes.map((n) => n.id)].map((k) =>
    k.toLowerCase(),
  )
  return log.filter((entry) => {
    const haystack = [
      entry.task_id,
      entry.objective,
      ...(entry.changes ?? []).map(String),
      ...(entry.lessons ?? []).map(String),
    ]
      .join(' ')
      .toLowerCase()
    return keywords.some((k) => k.length > 2 && haystack.includes(k))
  })
}
