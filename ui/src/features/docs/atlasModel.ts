import type { DocsBundle } from './types'
import { isRoadmapV2, type RoadmapNode } from '../dev-docs/roadmapMap'

export type AtlasMode = 'current' | 'ideal' | 'gaps'
export type LocalText = readonly [string, string]
export const localText = (text: LocalText, english: boolean) => text[english ? 1 : 0]
export const roadmapNodes = (bundle: DocsBundle): RoadmapNode[] => isRoadmapV2(bundle.roadmap) ? bundle.roadmap.nodes : []

export interface StateEvidence { key: string; status: string; note?: string; maturity?: string }
/** Resolve canonical paths, including top-level state objects. Never infer acceptance from a test result. */
export function stateEvidence(bundle: DocsBundle, node: RoadmapNode): StateEvidence[] {
  return [node.state_key ?? []].flat().map(key => {
    let value: unknown = bundle.state
    for (const part of key.split('.')) value = value && typeof value === 'object' ? (value as Record<string, unknown>)[part] : undefined
    const record = value && typeof value === 'object' ? value as Record<string, unknown> : {}
    return { key, status: typeof record.status === 'string' ? record.status : 'unrecorded', note: typeof record.note === 'string' ? record.note : undefined, maturity: typeof record.maturity === 'string' ? record.maturity : undefined }
  })
}
export function isLegacyCapability(bundle: DocsBundle, node: RoadmapNode) {
  const states = stateEvidence(bundle, node)
  return states.length > 0 && states.every(s => /legacy|retired/i.test(s.status))
}
export function visibleCapability(bundle: DocsBundle, node: RoadmapNode, mode: AtlasMode) {
  if (mode === 'ideal') return true
  if (isLegacyCapability(bundle, node)) return false
  if (mode === 'current') return node.status === 'shipped' || node.status === 'in_progress'
  // Shipped still has a gap when acceptance is pending, or its canonical implementation is incomplete.
  return node.status !== 'shipped' || node.acceptance === 'owner_pending' || node.acceptance === 'live_pending' || stateEvidence(bundle, node).some(s => /partial|prototype|unverified|planned|not[-_ ]implemented|broken/i.test(s.status))
}
export function acceptanceText(node: RoadmapNode): LocalText {
  if (node.acceptance === 'owner_pending' || node.acceptance === 'live_pending') return ['Owner 產品驗收：待驗收', 'Owner product acceptance: pending']
  if (node.acceptance === 'fable_verified') return ['獨立代驗：已記錄；不推定 Owner 親驗', 'Independent review recorded; Owner hands-on acceptance is not inferred']
  return ['Owner 產品驗收：未另列', 'Owner product acceptance: not separately recorded']
}
/** A V3 narrative lens, never an aggregate completion or acceptance status.
 * Foundations require a canonical current mapping; unfinished design/future lenses
 * follow canonical implementation progress, independently of pending Owner acceptance.
 */
export function processLens(bundle: DocsBundle, ids: string[], intent: 'foundation'|'design'|'future'): 'current'|'design'|'future'|'unrecorded' {
  const related=roadmapNodes(bundle).filter(n=>ids.includes(n.id)&&!isLegacyCapability(bundle,n))
  if(!related.length)return 'unrecorded'
  const current=related.some(n=>visibleCapability(bundle,n,'current'))
  const incomplete=related.some(n=>n.status!=='shipped'||stateEvidence(bundle,n).some(s=>/partial|prototype|unverified|planned|not[-_ ]implemented|broken/i.test(s.status)))
  if(current&&(intent==='foundation'||!incomplete))return 'current'
  return intent==='future'?'future':'design'
}
export const roadmapCapabilityHref = (id: string) => `/docs/roadmap#capability-${encodeURIComponent(id)}`
export const atlasCapabilityHref = (id: string) => `/docs/handbook/architecture-atlas#capability-${encodeURIComponent(id)}`
