/**
 * Every test file runs in the product's default UI language, whatever the
 * machine's locale. Node 21+ derives navigator.languages from the OS locale,
 * so without this the suite passed on a zh-TW computer and failed on an
 * en-US one (CI). A test that needs English changes the language itself.
 */
import { DEFAULT_LOCALE } from '../i18n/locales'

if (typeof navigator !== 'undefined') {
  Object.defineProperty(navigator, 'languages', { value: [DEFAULT_LOCALE], configurable: true })
  Object.defineProperty(navigator, 'language', { value: DEFAULT_LOCALE, configurable: true })
}
