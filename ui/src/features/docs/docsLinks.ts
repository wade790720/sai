import { createContext, useContext, type ReactNode } from 'react'
import type { SourceRef } from './types'

/**
 * Where a docs link goes. The old /docs shell keeps the path as written; the
 * V4 dev portal (DEV-DOCS-PORTAL-001) maps it to /next?view=docs&doc=….
 */
export const DocsHrefContext = createContext<(to: string) => string>((to) => to)

export const useDocsHref = () => useContext(DocsHrefContext)

/**
 * The "open in editor" and "copy path" buttons for a file and line. Only the
 * dev portal provides them; elsewhere this is null and the views show nothing,
 * so no editor link reaches a production build.
 */
export const DocsSourceActionsContext = createContext<((source: SourceRef) => ReactNode) | null>(null)

export const useDocsSourceActions = () => useContext(DocsSourceActionsContext)
