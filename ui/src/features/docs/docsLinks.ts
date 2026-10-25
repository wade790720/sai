import { createContext, useContext } from 'react'

/**
 * Where a docs link goes. The old /docs shell keeps the path as written; the
 * V4 dev portal (DEV-DOCS-PORTAL-001) maps it to /next?view=docs&doc=….
 */
export const DocsHrefContext = createContext<(to: string) => string>((to) => to)

export const useDocsHref = () => useContext(DocsHrefContext)
