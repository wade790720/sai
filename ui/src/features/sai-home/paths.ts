/** Where the V4 home lives until the Owner accepts it (plan decision D). One place to change at the switch. */
export const HOME_NEXT_PATH = '/next'

/** Deep link that opens one conversation in the V4 home (used by Ctrl+K). */
export const threadHref = (id: string) => `${HOME_NEXT_PATH}?thread=${encodeURIComponent(id)}`

/** Deep link that opens one highlight in the inspector (used by Ctrl+K). */
export const highlightHref = (id: string) => `${HOME_NEXT_PATH}?highlight=${encodeURIComponent(id)}`
