/** The V4 home. /next redirects here and keeps the query and hash. */
export const HOME_NEXT_PATH = '/'

/** Deep link that opens one conversation in the V4 home (used by Ctrl+K). */
export const threadHref = (id: string) => `${HOME_NEXT_PATH}?thread=${encodeURIComponent(id)}`

/** Deep link that opens one highlight in the inspector (used by Ctrl+K). */
export const highlightHref = (id: string) => `${HOME_NEXT_PATH}?highlight=${encodeURIComponent(id)}`
