import { expect, it } from 'vitest'
import type { LibrarySource } from '../sai-home/knowledge/library/model'
import { apartByDetail } from './sameTitle'

const source = (id: string, over: Partial<LibrarySource> = {}): LibrarySource => ({
  id, title: '定價筆記', source_kind: 'FILE', imported_at: '2027-01-01T10:00:00+08:00', active: true, citation_count: 0,
  primary_region: null, also_in: [], source_folder: '', ...over,
})
const tell = (...sources: LibrarySource[]) => [...apartByDetail(sources, '未歸屬', 'zh-TW')]

it('says only what differs between the sources of one title', () => {
  expect(tell(source('a', { source_folder: '一月' }), source('b', { source_folder: '二月' }), source('c', { title: '別的' }))).toEqual([['a', '一月'], ['b', '二月']])
  expect(tell(source('a', { primary_region: { id: 'r', name: '定價' } }), source('b'))).toEqual([['a', '定價'], ['b', '未歸屬']])
  const [[, first], [, second]] = tell(source('a'), source('b', { imported_at: '2027-01-01T10:05:00+08:00' }))
  expect(first).not.toBe(second)
  expect(first).toContain('2027')
})

it('reads a title with another case or spaces around it as the same one', () => {
  expect(tell(source('a', { title: 'Plan', source_folder: 'x' }), source('b', { title: ' plan', source_folder: 'y' }))).toHaveLength(2)
})

it('numbers the sources that differ in nothing', () => {
  expect(tell(source('a'), source('b'))).toEqual([['a', '#1'], ['b', '#2']])
  expect(tell(source('a', { source_folder: 'x' }), source('b', { source_folder: 'x' }), source('c'))).toEqual([['a', 'x · #1'], ['b', 'x · #2'], ['c', '#1']])
})
