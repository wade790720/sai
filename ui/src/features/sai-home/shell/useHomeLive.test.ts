import { expect, it } from 'vitest'
import type { SelfItemView } from '../../../lib/runtimeApi'
import { splitSelf } from './useHomeLive'

const item = (id: string, origin: string, lifecycle: string, needs_reconfirmation = false): SelfItemView =>
  ({ id, category: 'PROJECT', title: id, content: '', origin, lifecycle, needs_reconfirmation })

it('shows declared and confirmed Self items; candidates and stale confirmations stay guesses', () => {
  const { settled, guesses } = splitSelf([
    item('declared', 'DECLARED', 'CONFIRMED'),
    item('confirmed', 'INFERRED', 'CONFIRMED'),
    item('stale', 'INFERRED', 'CONFIRMED', true),
    item('inferred', 'INFERRED', 'CANDIDATE'),
    item('extracted', 'DECLARED', 'CANDIDATE'),
    item('observed', 'INFERRED', 'OBSERVED'),
  ])
  expect(settled.map((s) => s.id)).toEqual(['declared', 'confirmed'])
  expect(guesses.map((s) => s.id)).toEqual(['stale', 'inferred', 'extracted', 'observed'])
})
