import type { KnowledgeExportPayload } from './types'

/**
 * KNOWLEDGE-SEED-001 / ADR-058: the shipped Knowledge view carries no curated
 * prototype content. Real Knowledge arrives from the runtime (mergeRuntime);
 * the K-002 prototype bundle (knowledge.bundle.json) is a test fixture only.
 * The universe camera keeps the curated framing so first growth lands in view.
 */
export const EMPTY_KNOWLEDGE_PAYLOAD: KnowledgeExportPayload = {
  placement_method: 'RUNTIME_PROJECTION',
  bundle: { id: 'bundle.empty', concepts: [], claims: [], evidence: [], sources: [], relations: [], hypotheses: [], principles: [] },
  layout: {
    id: 'layout.empty',
    bundle_ref: 'bundle.empty',
    placement_method: 'RUNTIME_PROJECTION',
    domains: [],
    concepts: [],
    visible_relations: [],
    cameras: { universe: { position: [0, 12, 22], target: [0, 0, 2] } },
  },
  synthetic_domains: [],
}
