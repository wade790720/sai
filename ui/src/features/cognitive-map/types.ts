export type GraphNodeKind = 'core' | 'system' | 'universe' | 'data'
export type GraphEdgeState = 'inactive' | 'related' | 'active' | 'critical'

export type GraphNodeId =
  | 'sai-core'
  | 'perception'
  | 'memory'
  | 'models'
  | 'universes'
  | 'tools'
  | 'agents'
  | 'guardian'
  | 'perception-screen'
  | 'perception-window'
  | 'perception-system'
  | 'memory-working'
  | 'memory-episodic'
  | 'memory-semantic'
  | 'memory-procedural'
  | 'memory-personal'
  | 'models-local'
  | 'models-vision'
  | 'models-reasoning'
  | 'universe-general'
  | 'universe-coding'
  | 'universe-lol'
  | 'universe-marketing'
  | 'coding-architect'
  | 'coding-debugger'
  | 'coding-reviewer'
  | 'tools-files'
  | 'tools-terminal'
  | 'tools-browser'

export interface CognitiveNodeData extends Record<string, unknown> {
  kind: GraphNodeKind
  label: string
  subtitle?: string
  accent?: 'system' | 'universe' | 'alert' | 'memory' | 'neutral'
  activity?: 'idle' | 'active' | 'alert' | 'thinking'
  parentId?: GraphNodeId
  level: 0 | 1 | 2
  meta?: Record<string, string | number>
}

export interface CognitiveEdgeData extends Record<string, unknown> {
  state: GraphEdgeState
  flow?: boolean
  tier?: 1 | 2
}

export interface InspectorModel {
  title: string
  subtitle?: string
  rows: { label: string; value: string }[]
  sections?: { title: string; items: string[] }[]
}
