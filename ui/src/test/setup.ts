import { afterAll, afterEach } from 'vitest'
import { DEFAULT_LOCALE } from '../i18n/locales'

/**
 * Node 21+ derives navigator.languages from the OS locale, so every test file
 * starts in the product's default UI language instead. A test that needs
 * English changes the language itself.
 */
if (typeof navigator !== 'undefined') {
  Object.defineProperty(navigator, 'languages', { value: [DEFAULT_LOCALE], configurable: true })
  Object.defineProperty(navigator, 'language', { value: DEFAULT_LOCALE, configurable: true })
}

/**
 * A test that forgets a mock must not reach the Owner's runtime on 8787, or
 * any other port. vi.unstubAllGlobals() restores these guards, not the real
 * network, because they are in place before any test stubs fetch.
 */
export const unmocked: string[] = []

function refuse(kind: string, url: unknown): Error {
  const message = `unmocked network request in a test: ${kind} ${String(url)}`
  unmocked.push(message)
  return new Error(message)
}

function reportUnmocked() {
  if (!unmocked.length) return
  const found = unmocked.splice(0)
  throw new Error(`${found.join('\n')}\nMock it with vi.stubGlobal or vi.spyOn on the runtimeApi call.`)
}

globalThis.fetch = (input: RequestInfo | URL) =>
  Promise.reject(refuse('fetch', typeof input === 'object' && 'url' in input ? input.url : input))

if (typeof XMLHttpRequest !== 'undefined') {
  XMLHttpRequest.prototype.open = function (_method: string, url: string | URL) { throw refuse('XMLHttpRequest', url) }
}
if (typeof EventSource !== 'undefined') {
  globalThis.EventSource = class { constructor(url: string | URL) { throw refuse('EventSource', url) } } as unknown as typeof EventSource
}
if (typeof WebSocket !== 'undefined') {
  globalThis.WebSocket = class { constructor(url: string | URL) { throw refuse('WebSocket', url) } } as unknown as typeof WebSocket
}

afterEach(reportUnmocked)
afterAll(reportUnmocked)
