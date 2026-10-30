import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { checkReport, clockHm, routeSentence, type SentenceRoute } from './statusLanguage'

function Line({ route }: { route: SentenceRoute }) {
  return <p>{routeSentence(route)}</p>
}

const checked = '2026-10-31T06:02:00+00:00'
const until = '2026-10-31T07:00:00+00:00'

const route = (extra: Partial<SentenceRoute>): SentenceRoute => ({
  health: 'AVAILABLE',
  last_checked_at: checked,
  cooldown_until: null,
  last_error_code: null,
  ...extra,
})

describe('route status sentence', () => {
  it('renders an available check', () => {
    const html = renderToStaticMarkup(<Line route={route({})} />)
    expect(html).toContain(`上次 ${clockHm(checked)} 檢查：可用`)
  })

  it('renders a degraded rate limit with a retry time', () => {
    const html = renderToStaticMarkup(
      <Line route={route({ health: 'DEGRADED', last_error_code: 'RATE_LIMITED', cooldown_until: until })} />,
    )
    expect(html).toContain(`上次 ${clockHm(checked)} 檢查：限速，${clockHm(until)} 後再試`)
    expect(html).not.toContain('RATE_LIMITED')
  })

  it('renders a blocked auth failure', () => {
    const html = renderToStaticMarkup(
      <Line route={route({ health: 'BLOCKED', last_error_code: 'AUTH_FAILED', cooldown_until: until })} />,
    )
    expect(html).toContain(`上次 ${clockHm(checked)} 檢查：金鑰無效，${clockHm(until)} 後再試`)
    expect(html).not.toContain('AUTH_FAILED')
  })

  it('renders the recheck report with reason, expiry, and reported tokens', () => {
    const failed = renderToStaticMarkup(
      <p>{checkReport({ ok: false, reason: 'quota', cooldown_until: until, error_code: 'QUOTA_EXHAUSTED' })}</p>,
    )
    expect(failed).toContain(`額度用完，${clockHm(until)} 後再試`)
    expect(failed).not.toContain('QUOTA_EXHAUSTED')
    const passed = renderToStaticMarkup(
      <p>{checkReport({ ok: true, model: 'qwen-plus', latency_ms: 12.4, usage: { total_tokens: 13 } })}</p>,
    )
    expect(passed).toContain('測試通過 · qwen-plus · 12 ms · 這次檢查用了 13 個 token')
  })

  it('renders the English sentence', () => {
    const en = (text: string) =>
      ({
        上次: 'Last check',
        後再試: 'try again after',
        限速: 'rate limit',
        可用: 'Available',
      })[text] ?? text
    const html = renderToStaticMarkup(
      <p>
        {routeSentence(
          route({ health: 'DEGRADED', last_error_code: 'RATE_LIMITED', cooldown_until: until }),
          en,
        )}
      </p>,
    )
    expect(html).toContain(`Last check ${clockHm(checked)}: rate limit, try again after ${clockHm(until)}`)
  })
})
