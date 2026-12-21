export const HOME_NEXT_PATH = '/'

export const threadHref = (id: string) => `${HOME_NEXT_PATH}?thread=${encodeURIComponent(id)}`
