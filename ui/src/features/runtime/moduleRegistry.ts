/**
 * Sai's module vocabulary — one registry, two projections (WORLD-UI-003).
 *
 *   STRUCTURE (/map board): every `available` module, where it sits (`chip`),
 *     how it is wired. "Sai 是由什麼組成的？"
 *   RUNTIME (Home circuit): only the modules a real turn actually touched,
 *     in the order it touched them (see runtimeTrace.ts). "Sai 現在正在做什麼？"
 *
 * Labels live in the `board` i18n namespace so both surfaces say the same
 * word for the same part. `runtime: null` marks a module that is part of the
 * architecture but emits nothing a turn can be traced by — the runtime
 * projection must never light it (checked in check-runtime-trace.mjs).
 *
 * Plain data, no React / three.js, so node checks can import it.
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

/** Which lane of the Home circuit a module appears in, if any. */
export type RuntimeLane = 'answer' | 'context' | 'background'

export interface SaiModuleDefinition {
  id: string
  group: ModuleGroup
  /** i18n key in the `board` namespace. */
  labelKey: string
  /**
   * The /map board chip that draws this module. `provider:*` means "every
   * engine chip" (one module, one chip per configured engine). null: drawn
   * inside `parent`'s chip — it is a real function, not a separate part.
   */
  chip: string | null
  parent?: string
  runtime: RuntimeLane | null
  /** Left-to-right order within a lane. */
  order: number
  lifecycle: 'available' | 'future'
}

export const MODULES: readonly SaiModuleDefinition[] = [
  // --- the answer path, in the order a turn walks it ---------------------
  { id: 'request', group: 'core', labelKey: 'chip.request', chip: 'request', runtime: 'answer', order: 1, lifecycle: 'available' },
  { id: 'capability', group: 'routing', labelKey: 'chip.capability', chip: 'capability', runtime: 'answer', order: 2, lifecycle: 'available' },
  // LIVING-004D: a research turn's coordinator (plan -> search -> acquire ->
  // evidence -> synthesis). Lit only by real research.* events; its sub-stage
  // is a state of this step, not a separate module.
  { id: 'research', group: 'knowledge', labelKey: 'chip.research', chip: 'research', runtime: 'answer', order: 2.5, lifecycle: 'available' },
  { id: 'context', group: 'context', labelKey: 'chip.context', chip: 'context', runtime: 'answer', order: 3, lifecycle: 'available' },
  { id: 'router', group: 'routing', labelKey: 'chip.router', chip: 'router', runtime: 'answer', order: 4, lifecycle: 'available' },
  { id: 'model', group: 'models', labelKey: 'module.model', chip: 'provider:*', runtime: 'answer', order: 5, lifecycle: 'available' },
  { id: 'response', group: 'core', labelKey: 'chip.response', chip: 'response', runtime: 'answer', order: 6, lifecycle: 'available' },

  // --- what context assembly actually drew on (branches off `context`) ---
  // RUNTIME-CHAT-002: Read-Now — a link the user asked Sai to read. A real
  // architectural part (public-only fetcher + extraction), so it has a /map
  // chip; the runtime circuit shows it only when source.read.* events exist.
  { id: 'read', group: 'knowledge', labelKey: 'chip.read', chip: 'read', runtime: 'context', order: 0, lifecycle: 'available' },
  // LIVING-004C/D: external web search (Tavily / Brave). Lit ONLY when a request
  // was actually sent — never when search was off, declined, unneeded or blocked.
  { id: 'search', group: 'knowledge', labelKey: 'chip.search', chip: 'search', runtime: 'context', order: -1, lifecycle: 'available' },
  { id: 'personal', group: 'context', labelKey: 'chip.store_personal', chip: 'store:personal', runtime: 'context', order: 1, lifecycle: 'available' },
  { id: 'knowledge', group: 'knowledge', labelKey: 'chip.store_knowledge', chip: 'store:knowledge', runtime: 'context', order: 2, lifecycle: 'available' },
  { id: 'sources', group: 'knowledge', labelKey: 'module.sources', chip: null, parent: 'knowledge', runtime: 'context', order: 3, lifecycle: 'available' },
  { id: 'memory', group: 'context', labelKey: 'chip.store_memory', chip: 'store:memory', runtime: 'context', order: 4, lifecycle: 'available' },
  { id: 'conversation', group: 'context', labelKey: 'chip.store_conversations', chip: 'store:conversations', runtime: 'context', order: 5, lifecycle: 'available' },

  // --- after the answer: the durable cognition job (WORLD-001E.2) --------
  { id: 'growth', group: 'knowledge', labelKey: 'chip.growth', chip: 'growth', runtime: 'background', order: 1, lifecycle: 'available' },
  { id: 'world', group: 'world', labelKey: 'chip.world', chip: 'world', runtime: 'background', order: 2, lifecycle: 'available' },
  // Placement runs inside this phase; there is no separate placement phase.
  { id: 'domain', group: 'world', labelKey: 'chip.domain', chip: 'domain', runtime: 'background', order: 3, lifecycle: 'available' },

  // --- architecture only: real parts no turn is traced through -----------
  { id: 'input', group: 'io', labelKey: 'chip.in', chip: 'in', runtime: null, order: 0, lifecycle: 'available' },
  { id: 'output', group: 'io', labelKey: 'chip.out', chip: 'out', runtime: null, order: 0, lifecycle: 'available' },
  { id: 'events', group: 'store', labelKey: 'chip.events', chip: 'events', runtime: null, order: 0, lifecycle: 'available' },
  { id: 'candidates', group: 'store', labelKey: 'chip.store_candidates', chip: 'store:candidates', runtime: null, order: 0, lifecycle: 'available' },
  { id: 'runtime', group: 'process', labelKey: 'chip.runtime', chip: 'runtime', runtime: null, order: 0, lifecycle: 'available' },
  { id: 'loop', group: 'process', labelKey: 'chip.loop', chip: 'loop', runtime: null, order: 0, lifecycle: 'available' },
]

export const moduleById = new Map(MODULES.map((m) => [m.id, m]))

/**
 * WORLD-UI-003-VERIFY-001: what the /map heading counts, derived here so it
 * never goes stale. `total` = every available module; `standalone` = modules
 * drawn as their own chip (the engine chips are one module, `model`);
 * `nested` = real modules drawn inside their parent's chip.
 */
export function moduleCounts(chipIds: readonly string[]) {
  const available = MODULES.filter((m) => m.lifecycle === 'available')
  const standalone = new Set(chipIds.map((id) => moduleForChip(id)?.id).filter(Boolean))
  const nested = available.filter((m) => m.chip === null && m.parent)
  return { total: available.length, standalone: standalone.size, nested }
}

/** The registry module a /map board chip draws (every chip has exactly one). */
export function moduleForChip(chipId: string): SaiModuleDefinition | undefined {
  if (chipId.startsWith('provider:')) return moduleById.get('model')
  return MODULES.find((m) => m.chip === chipId)
}
