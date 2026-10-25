import { afterEach, describe, expect, it, vi } from 'vitest'
import { DEFAULT_SCHEME, editorHref, editorScheme, isEditorScheme, setEditorScheme } from './editor'

const ROOT = 'C:/Users/me/Sai'

describe('editor links', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('opens Cursor at the file and line by default', () => {
    expect(DEFAULT_SCHEME).toBe('cursor://file/')
    expect(editorHref({ source_path: 'docs/handbook/00-start-here/what-is-sai.md', line: 12 }, DEFAULT_SCHEME, ROOT))
      .toBe('cursor://file/C:/Users/me/Sai/docs/handbook/00-start-here/what-is-sai.md:12')
    expect(editorHref({ source_path: 'docs/source/ROADMAP.yaml', line: 3 }, 'vscode://file/', `${ROOT}/`))
      .toBe('vscode://file/C:/Users/me/Sai/docs/source/ROADMAP.yaml:3')
  })

  it('accepts only an editor file scheme as the setting', () => {
    expect(isEditorScheme('vscode://file/')).toBe(true)
    for (const bad of ['javascript://file/', 'https://file/', 'file://file/', 'cursor://', 'cursor://file/x', '']) expect(isEditorScheme(bad)).toBe(false)
  })

  it('stores the choice and falls back to Cursor when storage holds something else or fails', () => {
    const store = new Map<string, string>()
    vi.stubGlobal('localStorage', { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) })
    expect(editorScheme()).toBe(DEFAULT_SCHEME)
    setEditorScheme('vscode://file/')
    expect(editorScheme()).toBe('vscode://file/')
    setEditorScheme('javascript:alert(1)//file/')
    expect(editorScheme()).toBe('vscode://file/')
    store.set('sai.dev.editorScheme', 'https://evil.example/')
    expect(editorScheme()).toBe(DEFAULT_SCHEME)
    vi.stubGlobal('localStorage', { getItem: () => { throw new Error('blocked') } })
    expect(editorScheme()).toBe(DEFAULT_SCHEME)
  })
})
