import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import type { StreamMessage } from '../../home/types'
import { UsedLine } from './UsedLine'

vi.mock('react-i18next', () => ({ initReactI18next: { type: '3rdParty', init: () => {} }, useTranslation: () => ({ t: (k: string) => k }) }))

const html = (metadata: Record<string, unknown>) => renderToStaticMarkup(
  <MemoryRouter>
    <UsedLine message={{ id: 'm', role: 'ASSISTANT', content: '', run_id: 'run_1', metadata } as unknown as StreamMessage} />
  </MemoryRouter>,
)

it('SAI-581: a turn no model answered asks for no feedback; an answer does', () => {
  expect(html({ status: 'error', error_code: 'QUOTA_EXHAUSTED' })).not.toContain('feedback.label')
  expect(html({ status: 'ok' })).toContain('feedback.label')
})
