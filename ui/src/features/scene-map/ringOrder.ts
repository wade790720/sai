import type { SceneNodeModel, SceneRelationModel } from '../../lib/sai-docs/types'

/**
 * Order the ring so related children become neighbours.
 *
 * Greedy walk: start at the least-connected node that has any relation at all
 * (a chain endpoint rather than its middle), then step to the least-connected
 * unplaced neighbour. When the walk dead-ends, a node that hangs off the
 * chain as a branch is spliced in beside its anchor rather than appended —
 * otherwise Guardian lands opposite Universes and their edge, plus its label,
 * is dragged straight across the core. Unrelated children fall out at the end.
 *
 * A ring gives each node two neighbours, so a node with three or more
 * relations always leaves one long edge. That one is routed, not prevented.
 */
export function ringOrder(nodes: SceneNodeModel[], relations: SceneRelationModel[]): SceneNodeModel[] {
  const ids = new Set(nodes.map((n) => n.id))
  const adjacent = new Map<string, Set<string>>(nodes.map((n) => [n.id, new Set<string>()]))
  for (const r of relations) {
    if (!ids.has(r.source) || !ids.has(r.target)) continue
    adjacent.get(r.source)!.add(r.target)
    adjacent.get(r.target)!.add(r.source)
  }
  const degree = (id: string) => adjacent.get(id)?.size ?? 0

  const remaining = new Map(nodes.map((n) => [n.id, n]))
  const out: SceneNodeModel[] = []
  const place = (node: SceneNodeModel, at = out.length) => {
    out.splice(at, 0, node)
    remaining.delete(node.id)
  }

  const connected = nodes.filter((n) => degree(n.id) > 0)
  let current = connected.length
    ? connected.reduce((a, b) => (degree(b.id) < degree(a.id) ? b : a))
    : nodes[0]
  if (!current) return nodes
  place(current)

  while (remaining.size) {
    // Least-connected neighbour first: walk the chain's thin branches out
    // while a hub still has ring slots left for the rest of its relations.
    // Taking the hub first is what put Learning three slots from Memory.
    const onward = [...(adjacent.get(current.id) ?? [])]
      .filter((id) => remaining.has(id))
      .sort((a, b) => degree(a) - degree(b))
    if (onward.length) {
      current = remaining.get(onward[0])!
      place(current)
      continue
    }

    // Dead end: splice the unplaced node with the most placed neighbours in
    // beside the latest of them, instead of appending it to the far side.
    const placedIndex = new Map(out.map((n, i) => [n.id, i]))
    let best: { node: SceneNodeModel; anchors: number[] } | null = null
    for (const node of remaining.values()) {
      const anchors = [...(adjacent.get(node.id) ?? [])]
        .map((id) => placedIndex.get(id))
        .filter((i): i is number => i !== undefined)
      if (anchors.length && (!best || anchors.length > best.anchors.length)) {
        best = { node, anchors }
      }
    }

    current = best ? best.node : [...remaining.values()][0]
    place(current, best ? Math.max(...best.anchors) + 1 : out.length)
  }
  return out
}
