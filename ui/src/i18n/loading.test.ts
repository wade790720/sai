/**
 * @vitest-environment happy-dom
 */
import { expect, it } from 'vitest'
import { LOCALE_STORAGE_KEY } from './locales'

it('a zh-TW start loads no English, and a switch to English still loads it before the change', async () => {
  localStorage.setItem(LOCALE_STORAGE_KEY, 'zh-TW')
  const { i18n, i18nReady, setAppLocale } = await import('./index')
  await i18nReady
  await new Promise((r) => setTimeout(r, 0))
  expect(i18n.language).toBe('zh-TW')
  expect(i18n.hasResourceBundle('en', 'common')).toBe(false)

  await setAppLocale('en')
  expect(i18n.hasResourceBundle('en', 'common')).toBe(true)
  expect(i18n.t('nav.know')).toBe('KNOW')
  await setAppLocale('zh-TW')
})
