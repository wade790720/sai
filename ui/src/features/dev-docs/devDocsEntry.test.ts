import { describe, expect, it } from 'vitest'
import { isReadOnlyDocsEntry } from './devDocsEntry'

describe('read-only V4 Docs entry', () => {
  it('allows the explicit development Docs entry without a runtime', () => {
    expect(isReadOnlyDocsEntry(true,false,'docs',false)).toBe(true)
  })
  it('never bypasses startup for the working application modes', () => {
    for(const mode of [null,'home','chat','knowledge','settings','profile']) expect(isReadOnlyDocsEntry(true,false,mode,false)).toBe(false)
  })
  it('keeps Docs unavailable in production and sandbox', () => {
    expect(isReadOnlyDocsEntry(false,false,'docs',false)).toBe(false)
    expect(isReadOnlyDocsEntry(true,true,'docs',false)).toBe(false)
  })
  it('preserves the existing valid-video priority', () => {
    expect(isReadOnlyDocsEntry(true,false,'docs',true)).toBe(false)
  })
  it('retains an already-mounted runtime frame when entering Docs from working Sai', () => {
    expect(isReadOnlyDocsEntry(true,false,'docs',false,true)).toBe(false)
  })
})
