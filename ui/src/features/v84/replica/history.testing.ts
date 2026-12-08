import { vi } from 'vitest'

/** happy-dom's replaceState drops the forward entries, which no browser does. A replace that keeps the URL keeps them here. */
export function keepForwardEntries() {
  const replace = history.replaceState.bind(history)
  return vi.spyOn(history, 'replaceState').mockImplementation((state, title, url) => {
    if (history.state && url === location.hash) Object.assign(history.state, state)
    else replace(state, title, url)
  })
}
