import type { SourceRef } from '../docs/types'

/** The checkout root, defined by vite.config.ts in dev only (a build never carries the machine path). */
declare const __SAI_REPO_ROOT__: string | undefined

const KEY = 'sai.dev.editorScheme'
export const DEFAULT_SCHEME = 'cursor://file/'
export const EDITOR_SCHEMES = ['cursor://file/', 'vscode://file/', 'vscode-insiders://file/'] as const

/** Only an editor's `<name>://file/` form: a stored value never becomes a web or script link. */
export const isEditorScheme = (value: string) => /^[a-z][a-z0-9+.-]*:\/\/file\/$/i.test(value) && !/^(?:https?|javascript|data|file):/i.test(value)

export function editorScheme(): string {
  try {
    const value = localStorage.getItem(KEY)
    return value && isEditorScheme(value) ? value : DEFAULT_SCHEME
  } catch {
    return DEFAULT_SCHEME
  }
}

export function setEditorScheme(value: string) {
  if (!isEditorScheme(value)) return
  try { localStorage.setItem(KEY, value) } catch { /* a per-viewer convenience; the default still works */ }
}

export const repoRoot = () => (typeof __SAI_REPO_ROOT__ === 'string' ? __SAI_REPO_ROOT__ : '')

export const absPath = (rel: string, root = repoRoot()) => `${root.replace(/\/+$/, '')}/${rel}`

/** `cursor://file/C:/…/docs/handbook/x.md:12` */
export const editorHref = (source: SourceRef, scheme = editorScheme(), root = repoRoot()) =>
  `${scheme}${encodeURI(absPath(source.source_path, root))}:${source.line}`
