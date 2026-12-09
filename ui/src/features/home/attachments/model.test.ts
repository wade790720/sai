import { describe, expect, it } from 'vitest'
import { displayName } from './model'

describe('displayName', () => {
  it('drops C0 controls and DEL, and keeps every other character', () => {
    for (let code = 0; code <= 0xff; code += 1) {
      const c = String.fromCharCode(code)
      const control = code <= 0x1f || code === 0x7f
      const separator = c === '/' || c === '\\'
      expect(displayName(`a${c}b`), `U+${code.toString(16)}`).toBe(control ? 'ab' : separator ? 'b' : `a${c}b`)
    }
    expect(displayName('照片\u0000😀.png')).toBe('照片😀.png')
  })

  it('keeps the last path part only', () => {
    expect(displayName('C:\\Users\\me\\notes.txt')).toBe('notes.txt')
  })
})
