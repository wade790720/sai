import type { RuntimeSelectedContext } from '../../lib/runtimeApi'
import type { LibraryTree, SourcePlace } from '../sai-home/knowledge/library/model'
import { findPlace, inPlace, routeId } from './library/model'
import type { AskSubject } from './replica/engine'

type Lib = { tree: LibraryTree | null; sources: readonly ({ id: string } & Pick<SourcePlace, 'primary_region'>)[] | null }

/** The selected context of a question typed on a page. The runtime leads with the relevant passages of its `source_ids`. */
export function subjectContext(subject: AskSubject | null | undefined, lib: Lib, conceptSources: (id: string) => string[] | undefined): RuntimeSelectedContext | null {
  if (!subject) return null
  const cut = subject.route.indexOf(':')
  const kind = subject.route.slice(0, cut)
  const key = subject.route.slice(cut + 1)
  const { label } = subject
  if (kind === 'src') {
    const id = routeId(key)
    return { type: 'source', id, label, metadata: { source_ids: [id] } }
  }
  if (kind === 'concept') {
    const ids = conceptSources(key)
    return ids ? { type: 'concept', id: key, label, metadata: { source_ids: ids } } : null
  }
  const place = kind === 'shelf' ? findPlace(lib.tree, key) : null
  if (!place || !lib.tree || !lib.sources) return null
  const ids = inPlace(lib.sources, place.region, new Set(lib.tree.regions.map((g) => g.region.id))).map((s) => s.id)
  return { type: 'region', id: place.region?.id ?? key, label, metadata: { source_ids: ids } }
}
