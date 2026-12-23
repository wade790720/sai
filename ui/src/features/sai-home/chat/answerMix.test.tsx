import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import type { StreamMessage } from '../../home/types'
import { FollowUps, SourceMix, StoppedMark } from './AnswerShape'
import { canAskFollowUp, followUpsOf, mixOf } from './answerMix'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k: string, o?: { count?: number }) => (o?.count === undefined ? k : `${k}:${o.count}`) }) }))

const msg = (metadata: Record<string, unknown>) => ({ id: 'm', role: 'ASSISTANT', content: 'x', metadata }) as unknown as StreamMessage
const html = (metadata: Record<string, unknown>, onAsk?: (q: string) => void) =>
  renderToStaticMarkup(<><StoppedMark message={msg(metadata)} /><SourceMix message={msg(metadata)} /><FollowUps message={msg(metadata)} onAsk={onAsk} /></>)

describe('answer shape', () => {
  it('reads nothing from a message saved before the fields existed', () => {
    expect(mixOf(undefined)).toBeNull()
    expect(followUpsOf(undefined)).toEqual([])
    expect(html({}, () => undefined)).toBe('')
  })

  it('draws the runtime mix and the follow-ups', () => {
    // share and percent: messages saved earlier still carry them.
    const mix = { total: 3, parts: [{ kind: 'library', count: 2, share: 0.667, percent: 67 }, { kind: 'web', count: 1 }] }
    const out = html({ source_mix: mix, follow_ups: ['下一步呢？'] }, () => undefined)
    expect(out).toContain('mix.library 2')
    expect(out).toContain('mix.web 1')
    expect(out).toContain('mix.cited:3')
    expect(out).not.toContain('%')
    expect(out).toContain('下一步呢？')
  })

  it('shows no follow-up on a message that cannot be asked from (not the newest)', () => {
    expect(html({ follow_ups: ['下一步呢？'] })).toBe('')
  })

  it('labels the bar with what the answer rests on when nothing was cited', () => {
    const out = html({ source_mix: { total: 1, parts: [{ kind: 'model', count: 1 }] } })
    expect(out).toMatch(/<span>mix\.model<\/span><div class="sn-chat-mix-bar"/)
    expect(out).not.toContain('mix.cited')
  })

  it('marks a stopped answer as stopped and never says the model answered alone', () => {
    // A stopped turn is saved with no citations, so the runtime's mix reads as model-only.
    const out = html({ stopped: true, source_mix: { total: 1, parts: [{ kind: 'model', count: 1 }] } })
    expect(out).toContain('mix.stopped')
    expect(out).not.toContain('mix.model')
    expect(out).not.toContain('sn-chat-mix-bar')
  })
})

describe('follow-up click', () => {
  const idle = { input: '', reasoning: false, contextStaged: false, research: { armed: false }, attachments: { chips: [], delivery: null } }

  it('is offered when the composer holds nothing a send would carry', () => {
    expect(canAskFollowUp(idle)).toBe(true)
  })

  it.each([
    ['a draft', { input: '還沒寫完' }],
    ['a reply pending', { reasoning: true }],
    ['a selected context', { contextStaged: true }],
    ['research armed', { research: { armed: true } }],
    ['a staged attachment', { attachments: { chips: [{}], delivery: null } }],
    ['an unsent message', { attachments: { chips: [], delivery: { kind: 'failed' } } }],
  ])('is not offered with %s', (_name, patch) => {
    expect(canAskFollowUp({ ...idle, ...patch })).toBe(false)
  })
})
