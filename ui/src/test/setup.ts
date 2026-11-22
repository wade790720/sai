/**
 * Node 21+ derives navigator.languages from the OS locale, so every test file
 * starts in the product's default UI language instead. A test that needs
 * English changes the language itself.
 */
import { DEFAULT_LOCALE } from '../i18n/locales'

if (typeof navigator !== 'undefined') {
  Object.defineProperty(navigator, 'languages', { value: [DEFAULT_LOCALE], configurable: true })
  Object.defineProperty(navigator, 'language', { value: DEFAULT_LOCALE, configurable: true })
}
