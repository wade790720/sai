import { createContext, use, type ReactNode } from 'react'
import type { SourceRef } from './types'

/**
 * Where a docs link goes. The old /docs shell keeps the path as written; the
 * V4 dev portal (DEV-DOCS-PORTAL-001) maps it to /?view=docs&doc=….
 */
export const DocsHrefContext = createContext<(to: string) => string>((to) => to)

export const useDocsHref = () => use(DocsHrefContext)

export const DocsSourceActionsContext = createContext<((source: SourceRef) => ReactNode) | null>(null)

export const useDocsSourceActions = () => use(DocsSourceActionsContext)
