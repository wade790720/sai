import { createContext, useContext, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import i18n from '../../i18n'

/** The v8.4 screens show real data. A dashed box marks a part that is not finished, and its demo exists for developers, behind this one switch. */
const MOCK_KEY = 'sai.v84.showmock'

/** A production build never shows the switch and never shows demo content. */
export const MOCK_AVAILABLE = import.meta.env.DEV

export function readShowMock(): boolean {
  if (!MOCK_AVAILABLE) return false
  try { return localStorage.getItem(MOCK_KEY) === 'on' } catch { return false }
}

export function saveShowMock(on: boolean) {
  try { localStorage.setItem(MOCK_KEY, on ? 'on' : 'off') } catch { /* per-viewer convenience only */ }
}

export const ShowMockContext = createContext(false)

/**
 * A block whose backend does not exist yet. With the switch off it is one line; with the switch on, its demo content
 * returns inside a dashed MOCK frame (the engine draws the same frame from `data-mock`).
 */
export function MockBlock({ label, as = 'div', className, testId, children }: {
  label: string
  as?: 'div' | 'p'
  className?: string
  testId?: string
  children: ReactNode
}) {
  const show = useContext(ShowMockContext)
  const { t } = useTranslation('saiWorkspace')
  if (!show) return <p className="v84r-todo" data-mock={label} title={i18n.language === 'zh-TW' ? label : undefined}>{t('todo')}</p>
  const Tag = as
  return <Tag className={className} data-mock={label} data-testid={testId}>{children}</Tag>
}
