import type { Edge, Node } from '@xyflow/react'
import type { CognitiveEdgeData, CognitiveNodeData, GraphNodeId, InspectorModel } from './types'

export type SaiNode = Node<CognitiveNodeData, 'core' | 'system' | 'universe' | 'data'>
export type SaiEdge = Edge<CognitiveEdgeData>

const n = (
  id: GraphNodeId,
  kind: CognitiveNodeData['kind'],
  label: string,
  extra: Partial<CognitiveNodeData> = {},
): SaiNode => ({
  id,
  type: kind,
  position: { x: 0, y: 0 },
  data: {
    kind,
    label,
    level: extra.level ?? 0,
    accent: extra.accent ?? (kind === 'universe' ? 'universe' : kind === 'core' ? 'neutral' : 'system'),
    activity: extra.activity ?? 'idle',
    ...extra,
  },
  draggable: false,
})

export const GRAPH_NODES: SaiNode[] = [
  n('sai-core', 'core', 'SAI CORE', { level: 0, activity: 'active', subtitle: 'Cognitive OS' }),

  n('perception', 'system', 'Perception', { level: 0, accent: 'system', activity: 'active' }),
  n('memory', 'system', 'Memory', { level: 0, accent: 'memory' }),
  n('models', 'system', 'Models', { level: 0, accent: 'system' }),
  n('universes', 'system', 'Universes', { level: 0, accent: 'universe', activity: 'active' }),
  n('tools', 'system', 'Tools', { level: 0, accent: 'system' }),
  n('agents', 'system', 'Agents', { level: 0, accent: 'system' }),
  n('guardian', 'system', 'Guardian', { level: 0, accent: 'alert', activity: 'active', subtitle: 'Restricted' }),

  n('perception-screen', 'data', 'Screen', { level: 1, parentId: 'perception', accent: 'system' }),
  n('perception-window', 'data', 'Active Window', { level: 1, parentId: 'perception', accent: 'system', activity: 'active' }),
  n('perception-system', 'data', 'System', { level: 1, parentId: 'perception', accent: 'system' }),

  n('memory-working', 'data', 'Working', { level: 1, parentId: 'memory', accent: 'memory', meta: { count: 18 } }),
  n('memory-episodic', 'data', 'Episodic', { level: 1, parentId: 'memory', accent: 'memory', meta: { count: 241 } }),
  n('memory-semantic', 'data', 'Semantic', { level: 1, parentId: 'memory', accent: 'memory', meta: { count: 94 } }),
  n('memory-procedural', 'data', 'Procedural', { level: 1, parentId: 'memory', accent: 'memory', meta: { count: 32 } }),
  n('memory-personal', 'data', 'Personal', { level: 1, parentId: 'memory', accent: 'memory' }),

  n('models-local', 'data', 'Local Fast', { level: 1, parentId: 'models', accent: 'system', activity: 'active' }),
  n('models-vision', 'data', 'Vision', { level: 1, parentId: 'models', accent: 'system' }),
  n('models-reasoning', 'data', 'Reasoning', { level: 1, parentId: 'models', accent: 'system' }),

  n('universe-general', 'universe', 'General', { level: 0, parentId: 'universes', accent: 'universe' }),
  n('universe-coding', 'universe', 'Coding', {
    level: 0,
    parentId: 'universes',
    accent: 'universe',
    activity: 'active',
    subtitle: 'ACTIVE',
  }),
  n('universe-lol', 'universe', 'LOL', { level: 0, parentId: 'universes', accent: 'universe' }),
  n('universe-marketing', 'universe', 'Marketing', { level: 0, parentId: 'universes', accent: 'universe' }),

  n('coding-architect', 'data', 'Architect', { level: 2, parentId: 'universe-coding', accent: 'universe' }),
  n('coding-debugger', 'data', 'Debugger', { level: 2, parentId: 'universe-coding', accent: 'universe' }),
  n('coding-reviewer', 'data', 'Reviewer', { level: 2, parentId: 'universe-coding', accent: 'universe' }),

  n('tools-files', 'data', 'Files', { level: 1, parentId: 'tools', accent: 'system' }),
  n('tools-terminal', 'data', 'Terminal', { level: 1, parentId: 'tools', accent: 'system' }),
  n('tools-browser', 'data', 'Browser', { level: 1, parentId: 'tools', accent: 'system' }),
]

const levelById = new Map(GRAPH_NODES.map((node) => [node.id, node.data.level]))

/** Core/system/universe hub-to-hub edges read as the spine (tier 1); everything reaching a leaf is a thin capillary (tier 2). */
const e = (id: string, source: GraphNodeId, target: GraphNodeId, flow = false): SaiEdge => ({
  id,
  source,
  target,
  type: 'cognitive',
  data: {
    state: 'inactive',
    flow,
    tier: (levelById.get(source) ?? 0) === 0 && (levelById.get(target) ?? 0) === 0 ? 1 : 2,
  },
})

export const GRAPH_EDGES: SaiEdge[] = [
  e('e-core-perception', 'sai-core', 'perception', true),
  e('e-core-memory', 'sai-core', 'memory'),
  e('e-core-models', 'sai-core', 'models'),
  e('e-core-universes', 'sai-core', 'universes', true),
  e('e-core-tools', 'sai-core', 'tools'),
  e('e-core-agents', 'sai-core', 'agents'),
  e('e-core-guardian', 'sai-core', 'guardian'),

  e('e-u-hub-general', 'universes', 'universe-general'),
  e('e-u-hub-coding', 'universes', 'universe-coding', true),
  e('e-u-hub-lol', 'universes', 'universe-lol'),
  e('e-u-hub-marketing', 'universes', 'universe-marketing'),

  e('e-p-screen', 'perception', 'perception-screen'),
  e('e-p-window', 'perception', 'perception-window', true),
  e('e-p-system', 'perception', 'perception-system'),

  e('e-m-working', 'memory', 'memory-working'),
  e('e-m-episodic', 'memory', 'memory-episodic'),
  e('e-m-semantic', 'memory', 'memory-semantic'),
  e('e-m-procedural', 'memory', 'memory-procedural'),
  e('e-m-personal', 'memory', 'memory-personal'),

  e('e-mo-local', 'models', 'models-local', true),
  e('e-mo-vision', 'models', 'models-vision'),
  e('e-mo-reason', 'models', 'models-reasoning'),

  e('e-c-arch', 'universe-coding', 'coding-architect'),
  e('e-c-debug', 'universe-coding', 'coding-debugger'),
  e('e-c-review', 'universe-coding', 'coding-reviewer'),

  e('e-t-files', 'tools', 'tools-files'),
  e('e-t-term', 'tools', 'tools-terminal'),
  e('e-t-browser', 'tools', 'tools-browser'),
]

export const INSPECTOR_BY_ID: Record<string, InspectorModel> = {
  'sai-core': {
    title: 'SAI CORE',
    subtitle: 'Personal Cognitive OS',
    rows: [
      { label: 'Mode', value: 'Guardian · Restricted' },
      { label: 'Loop', value: 'Sense → Route → Decide' },
      { label: 'Interrupt', value: 'Gated' },
    ],
    sections: [{ title: 'Principles', items: ['Observe first', 'Route to Universes', 'Never interrupt blindly'] }],
  },
  perception: {
    title: 'PERCEPTION',
    rows: [
      { label: 'Active Window', value: 'Tracked' },
      { label: 'Process', value: 'Tracked' },
      { label: 'Screen', value: 'Interface ready' },
    ],
  },
  memory: {
    title: 'MEMORY',
    rows: [
      { label: 'Working', value: '18' },
      { label: 'Episodic', value: '241' },
      { label: 'Semantic', value: '94' },
      { label: 'Procedural', value: '32' },
      { label: 'Last write', value: '12 sec ago' },
    ],
  },
  models: {
    title: 'MODELS',
    rows: [
      { label: 'Active', value: 'Mock Provider' },
      { label: 'Local Fast', value: 'Ready' },
      { label: 'Vision', value: 'Standby' },
      { label: 'Reasoning', value: 'Standby' },
    ],
  },
  universes: {
    title: 'UNIVERSES',
    rows: [
      { label: 'Active', value: 'Coding' },
      { label: 'Available', value: '4' },
      { label: 'Router', value: 'Deterministic' },
    ],
  },
  'universe-coding': {
    title: 'CODING UNIVERSE',
    subtitle: 'ACTIVE',
    rows: [
      { label: 'State', value: 'ACTIVE' },
      { label: 'Agents', value: '3' },
      { label: 'Current project', value: 'Sai' },
      { label: 'Confidence', value: '92%' },
    ],
    sections: [{ title: 'Specialists', items: ['Architect', 'Debugger', 'Reviewer'] }],
  },
  'universe-lol': {
    title: 'LOL UNIVERSE',
    rows: [
      { label: 'State', value: 'Standby' },
      { label: 'Live Client', value: 'Fallback ready' },
      { label: 'Mode', value: 'Read-only coaching' },
    ],
  },
  'universe-marketing': {
    title: 'MARKETING UNIVERSE',
    rows: [
      { label: 'State', value: 'Idle' },
      { label: 'Surfaces', value: 'Ads / Analytics' },
    ],
  },
  'universe-general': {
    title: 'GENERAL UNIVERSE',
    rows: [
      { label: 'State', value: 'Fallback' },
      { label: 'Role', value: 'Default observation' },
    ],
  },
  tools: {
    title: 'TOOLS',
    rows: [
      { label: 'Files', value: 'Available' },
      { label: 'Terminal', value: 'Available' },
      { label: 'Browser', value: 'Available' },
    ],
  },
  agents: {
    title: 'AGENTS',
    rows: [
      { label: 'Pool', value: 'Universe-bound' },
      { label: 'Active', value: 'Coding specialists' },
    ],
  },
  guardian: {
    title: 'GUARDIAN',
    rows: [
      { label: 'Mode', value: 'Enabled · Restricted' },
      { label: 'Write', value: 'Ask' },
      { label: 'Execute', value: 'Ask' },
      { label: 'External', value: 'Blocked' },
    ],
  },
}

export function getInspector(id: string): InspectorModel {
  return (
    INSPECTOR_BY_ID[id] ?? {
      title: id.toUpperCase(),
      rows: [{ label: 'Status', value: 'Observed' }],
    }
  )
}
