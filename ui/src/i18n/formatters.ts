import type { TFunction } from 'i18next'
import i18n from './index'

export function formatStatus(status: string, t: TFunction = i18n.t.bind(i18n)): string {
  const key = `status.${status}`
  const translated = t(key, { ns: 'common', defaultValue: '' })
  return translated || status
}

