import { describe, expect, it } from 'vitest'
import { subjectContext } from './askSubject'

const group = (sourceIds: string[]) => ({ count: sourceIds.length, sourceIds, refined: { done: 0, total: 0 } })
const strategy = { id: 'region:策略', name: '策略' }
const lib = {
  tree: { regions: [{ region: strategy, ...group(['memo']) }], unplaced: group(['loose']) },
  sources: [
    { id: 'memo', primary_region: strategy },
    { id: 'bench', primary_region: { id: 'region:gone', name: '舊' } },
    { id: 'loose', primary_region: null },
  ],
}
const concepts = (id: string) => (id === 'c.judgment' ? ['memo'] : undefined)

describe('subjectContext', () => {
  it('a source page sends that source', () => {
    expect(subjectContext({ route: 'src:memo%3A1', label: '策略備忘' }, lib, concepts))
      .toEqual({ type: 'source', id: 'memo:1', label: '策略備忘', metadata: { source_ids: ['memo:1'] } })
  })

  it('a region page sends the sources placed in it; 未歸屬 also takes sources of a region that is gone', () => {
    expect(subjectContext({ route: 'shelf:region%3A%E7%AD%96%E7%95%A5', label: '策略' }, lib, concepts))
      .toEqual({ type: 'region', id: 'region:策略', label: '策略', metadata: { source_ids: ['memo'] } })
    expect(subjectContext({ route: 'shelf:unplaced', label: '未歸屬' }, lib, concepts))
      .toEqual({ type: 'region', id: 'unplaced', label: '未歸屬', metadata: { source_ids: ['bench', 'loose'] } })
  })

  it('a concept page sends the sources behind the concept', () => {
    expect(subjectContext({ route: 'concept:c.judgment', label: '判斷力' }, lib, concepts))
      .toEqual({ type: 'concept', id: 'c.judgment', label: '判斷力', metadata: { source_ids: ['memo'] } })
  })

  it('no subject, an unknown concept or region, or a Library not loaded yet sends nothing', () => {
    expect(subjectContext(null, lib, concepts)).toBeNull()
    expect(subjectContext({ route: 'concept:c.none', label: '?' }, lib, concepts)).toBeNull()
    expect(subjectContext({ route: 'shelf:nowhere', label: '?' }, lib, concepts)).toBeNull()
    expect(subjectContext({ route: 'shelf:unplaced', label: '未歸屬' }, { tree: null, sources: null }, concepts)).toBeNull()
  })
})
