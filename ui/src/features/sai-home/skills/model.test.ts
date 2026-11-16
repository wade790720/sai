import { describe, expect, it } from 'vitest'
import { feedbackOf } from './model'

describe('feedback state', () => {
  it('maps only confirmed ACCEPTED / REJECTED', () => {
    expect(feedbackOf(null)).toBeNull()
    expect(feedbackOf({ outcome_type: 'ACCEPTED', user_confirmed: true })).toBe('useful')
    expect(feedbackOf({ outcome_type: 'REJECTED', user_confirmed: true })).toBe('notUseful')
    expect(feedbackOf({ outcome_type: 'ACCEPTED', user_confirmed: false })).toBeNull()
    expect(feedbackOf({ outcome_type: 'SUCCESS', user_confirmed: true })).toBeNull()
  })
})
