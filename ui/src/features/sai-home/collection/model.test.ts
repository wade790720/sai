import { describe, expect, it } from 'vitest'
import { busyPhase, pickedPath } from './model'

describe('collection model', () => {
  it('keeps the path inside the drop', () => {
    const f = new File(['x'], 'a.html')
    expect(pickedPath(f)).toBe('a.html')
    expect(pickedPath(f, '/drop/Books/a.html')).toBe('drop/Books/a.html')
    Object.defineProperty(f, 'webkitRelativePath', { value: 'drop\\Books\\a.html' })
    expect(pickedPath(f)).toBe('drop/Books/a.html')
  })

  it('shows work on the orb only while busy', () => {
    expect(['uploading', 'inventory', 'confirming', 'activating'].every((p) => busyPhase(p as never))).toBe(true)
    expect(busyPhase('ready') || busyPhase('idle') || busyPhase('failed')).toBe(false)
  })
})
