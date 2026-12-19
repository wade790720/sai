import { describe, expect, it } from 'vitest'
import { appearanceCiteNumbers } from './citationText'

describe('appearance citation numbers', () => {
  it('numbers catalog marks from 1 in first-seen order', () => {
    expect(appearanceCiteNumbers('先看 [S4]，再看 [S5]，又看 [S4]。')).toBe('先看 [1]，再看 [2]，又看 [1]。')
  })

  it('leaves stored display marks and code alone', () => {
    expect(appearanceCiteNumbers('舊回答 [4] 與 [7]。')).toBe('舊回答 [4] 與 [7]。')
    expect(appearanceCiteNumbers('用 `[S4]` 取值，並引用 [S4]。')).toBe('用 `[S4]` 取值，並引用 [1]。')
  })

  it('an unknown streamed id does not take a number the finished answer will drop', () => {
    const catalog = ['S1', 'S2', 'S3']
    expect(appearanceCiteNumbers('甲 [S9]。乙 [S2]。', { catalogIds: catalog, draft: true })).toBe('甲 。乙 [1]。')
  })

  it('a streamed bare number is hidden so it cannot collide with appearance numbers', () => {
    expect(appearanceCiteNumbers('見 [2]，再看 [S2]。', { catalogIds: ['S1', 'S2'], draft: true })).toBe('見，再看 [1]。')
  })
})
