import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import type { StreamMessage } from '../../home/types'
import { HighlightProvider } from '../highlight/HighlightStore'
import { UsedLine } from './UsedLine'

vi.mock('react-i18next', () => ({ initReactI18next: { type: '3rdParty', init: () => {} }, useTranslation: () => ({ t: (k: string, o?: { headings?: string }) => (o?.headings ? `${k}:${o.headings}` : k) }) }))

const msg = (metadata: Record<string, unknown>) => ({ id: 'm', role: 'ASSISTANT', content: 'x', metadata }) as unknown as StreamMessage
const html = (metadata: Record<string, unknown>) =>
  renderToStaticMarkup(<MemoryRouter><HighlightProvider openThread={async () => true}><UsedLine message={msg(metadata)} /></HighlightProvider></MemoryRouter>)

describe('what one reply used: the person\'s own note', () => {
  it('says the reply read 你認識的你 and which sections', () => {
    expect(html({ about_you_used: { version_id: 'v1', headings: ['最喜歡的電影', '目標'] } })).toContain('used.aboutYouHeadings:最喜歡的電影、目標')
  })

  it('says it read the page when the section had no heading', () => {
    expect(html({ about_you_used: { version_id: 'v1', headings: [] } })).toContain('used.aboutYou')
  })

  it('shows nothing about the note when the turn did not read it', () => {
    expect(html({})).not.toContain('aboutYou')
  })
})
