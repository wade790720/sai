export const HOME_NEXT_PATH = '/'

export const threadHref = (id: string) => `${HOME_NEXT_PATH}?thread=${encodeURIComponent(id)}`

export const highlightHref = (id: string) => `${HOME_NEXT_PATH}?highlight=${encodeURIComponent(id)}`
