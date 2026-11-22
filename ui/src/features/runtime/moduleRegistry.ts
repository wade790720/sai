/**
 * WORLD-UI-003: one registry feeds both the /map board and the Home runtime
 * circuit, so both say the same word for the same part. `runtime: null` marks
 * a module no turn can be traced by; the circuit must never light it.
 * Plain data, no React or three.js, so node checks can import it.
 */

export type ModuleGroup =
  | 'io'
  | 'core'
  | 'context'
  | 'knowledge'
  | 'routing'
  | 'models'
  | 'world'
  | 'store'
  | 'process'

export type RuntimeLane = 'answer' | 'context' | 'background'

export interface SaiModuleDefinition {
  id: string
  group: ModuleGroup
  /** i18n key in the `board` namespace. */
  labelKey: string
  /**
   * The /map board chip that draws this module. `provider:*` means every
   * engine chip; null means it is drawn inside `parent`'s chip.
   */
  chip: string | null
  parent?: string
  runtime: RuntimeLane | null
  /** Left-to-right order within a lane. */
  order: number
  lifecycle: 'available' | 'future'
}

export const MODULES: readonly SaiModuleDefinition[] = [
  { id: 'request', group: 'core', labelKey: 'chip.request', chip: 'request', runtime: 'answer', order: 1, lifecycle: 'available' },
  { id: 'capability', group: 'routing', labelKey: 'chip.capability', chip: 'capability', runtime: 'answer', order: 2, lifecycle: 'available' },
  // LIVING-004D: research sub-stages (plan, search, acquire, evidence,
  // synthesis) are states of this one step, not modules.
  { id: 'research', group: 'knowledge', labelKey: 'chip.research', chip: 'research', runtime: 'answer', order: 2.5, lifecycle: 'available' },
  { id: 'context', group: 'context', labelKey: 'chip.context', chip: 'context', runtime: 'answer', order: 3, lifecycle: 'available' },
  { id: 'router', group: 'routing', labelKey: 'chip.router', chip: 'router', runtime: 'answer', order: 4, lifecycle: 'available' },
  { id: 'model', group: 'models', labelKey: 'module.model', chip: 'provider:*', runtime: 'answer', order: 5, lifecycle: 'available' },
  { id: 'response', group: 'core', labelKey: 'chip.response', chip: 'response', runtime: 'answer', order: 6, lifecycle: 'available' },

  // RUNTIME-CHAT-002: Read-Now is a real part with a /map chip; the circuit
  // shows it only when source.read.* events exist.
  { id: 'read', group: 'knowledge', labelKey: 'chip.read', chip: 'read', runtime: 'context', order: 0, lifecycle: 'available' },
  // LIVING-004C/D: lit only when a web search request was actually sent.
  { id: 'search', group: 'knowledge', labelKey: 'chip.search', chip: 'search', runtime: 'context', order: -1, lifecycle: 'available' },
  { id: 'personal', group: 'context', labelKey: 'chip.store_personal', chip: 'store:personal', runtime: 'context', order: 1, lifecycle: 'available' },
  { id: 'knowledge', group: 'knowledge', labelKey: 'chip.store_knowledge', chip: 'store:knowledge', runtime: 'context', order: 2, lifecycle: 'available' },
  { id: 'sources', group: 'knowledge', labelKey: 'module.sources', chip: null, parent: 'knowledge', runtime: 'context', order: 3, lifecycle: 'available' },
  { id: 'memory', group: 'context', labelKey: 'chip.store_memory', chip: 'store:memory', runtime: 'context', order: 4, lifecycle: 'available' },
  { id: 'conversation', group: 'context', labelKey: 'chip.store_conversations', chip: 'store:conversations', runtime: 'context', order: 5, lifecycle: 'available' },

  { id: 'growth', group: 'knowledge', labelKey: 'chip.growth', chip: 'growth', runtime: 'background', order: 1, lifecycle: 'available' },
  { id: 'world', group: 'world', labelKey: 'chip.world', chip: 'world', runtime: 'background', order: 2, lifecycle: 'available' },
  { id: 'domain', group: 'world', labelKey: 'chip.domain', chip: 'domain', runtime: 'background', order: 3, lifecycle: 'available' },

  { id: 'input', group: 'io', labelKey: 'chip.in', chip: 'in', runtime: null, order: 0, lifecycle: 'available' },
  { id: 'output', group: 'io', labelKey: 'chip.out', chip: 'out', runtime: null, order: 0, lifecycle: 'available' },
  { id: 'events', group: 'store', labelKey: 'chip.events', chip: 'events', runtime: null, order: 0, lifecycle: 'available' },
  { id: 'candidates', group: 'store', labelKey: 'chip.store_candidates', chip: 'store:candidates', runtime: null, order: 0, lifecycle: 'available' },
  { id: 'runtime', group: 'process', labelKey: 'chip.runtime', chip: 'runtime', runtime: null, order: 0, lifecycle: 'available' },
  { id: 'loop', group: 'process', labelKey: 'chip.loop', chip: 'loop', runtime: null, order: 0, lifecycle: 'available' },
]

export const moduleById = new Map(MODULES.map((m) => [m.id, m]))

/**
 * WORLD-UI-003-VERIFY-001: the /map heading counts, derived here so they never
 * go stale. `standalone` counts chips (the engine chips are one module,
 * `model`); `nested` lists modules drawn inside their parent's chip.
 */
export function moduleCounts(chipIds: readonly string[]) {
  const available = MODULES.filter((m) => m.lifecycle === 'available')
  const standalone = new Set(chipIds.map((id) => moduleForChip(id)?.id).filter(Boolean))
  const nested = available.filter((m) => m.chip === null && m.parent)
  return { total: available.length, standalone: standalone.size, nested }
}

export function moduleForChip(chipId: string): SaiModuleDefinition | undefined {
  if (chipId.startsWith('provider:')) return moduleById.get('model')
  return MODULES.find((m) => m.chip === chipId)
}
