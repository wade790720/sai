// Machine (YAML) -> parser -> human view model (SaiScene) -> React.
// React components must never parse raw scene YAML/JSON themselves.

export type ImplementationStatus =
  | 'verified'
  | 'exists-unverified'
  | 'partial'
  | 'mock'
  | 'broken'
  | 'planned'
  | 'not-implemented'
  | string

export type RelationType =
  | 'contains'
  | 'reads'
  | 'writes'
  | 'routes-to'
  | 'invokes'
  | 'feeds'
  | 'evaluates'

/** Raw shape of one docs/source/scenes/*.yaml file, as bundled into docs.bundle.json. */
export interface RawSceneDef {
  id: string
  name: string
  type: string
  description?: string
  scene: { path: string }
  status: ImplementationStatus
  children?: RawSceneChild[]
  relations?: RawRelation[]
  flow?: RawFlowStage[]
  views?: Partial<SceneLenses>
  raw?: string
  file?: string
}

export interface RawSceneChild {
  id: string
  name: string
  type: string
  status: ImplementationStatus
  scene?: string | null
}

export interface RawRelation {
  source: string
  target: string
  type: RelationType
}

export interface RawFlowStage {
  id: string
  label: string
  status?: ImplementationStatus
}

export interface SceneLenses {
  map: boolean
  flow: boolean
  status: boolean
  history: boolean
}

/** A node rendered in the MAP lens — one of this scene's children. */
export interface SceneNodeModel {
  id: string
  name: string
  type: string
  status: ImplementationStatus
  /** Full scene path to enter, or null if this child is a leaf (inspector only). */
  enterPath: string | null
}

export interface SceneRelationModel {
  source: string
  target: string
  type: RelationType
  /** True when both endpoints are nodes rendered in this scene's MAP lens. */
  internal: boolean
}

/** UI-neutral view model for one scene. This is what React consumes. */
export interface SaiScene {
  id: string
  name: string
  type: string
  path: string
  description: string
  status: ImplementationStatus
  nodes: SceneNodeModel[]
  relations: SceneRelationModel[]
  flow: RawFlowStage[]
  lenses: SceneLenses
  raw: string
}
