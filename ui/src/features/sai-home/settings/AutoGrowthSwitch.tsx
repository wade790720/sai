import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { Dialog } from '../../../components/Dialog'
import { Input } from '../../../components/Input'
import { Link } from '../../../components/Link'
import { Radio } from '../../../components/Radio'
import { Switch } from '../../../components/Switch'
import {
  runtimeAutoGrowth, runtimeAutoGrowthOn, runtimeAutoGrowthRetry, runtimeLibraryGrantRevoke,
  type AutoGrowth, type AutoGrowthInclude,
} from '../../../lib/runtimeApi'
import { routeKey } from '../../v84/library/model'
import { autoGrowthReason } from '../knowledge/library/autoGrowth'
import { grantEngine, whereTo } from '../../../lib/engineName'

const positive = (text: string) => Number(text) > 0 && Number.isFinite(Number(text))

export function AutoGrowthSwitch() {
  const { t, i18n } = useTranslation('saiShell')
  const [state, setState] = useState<AutoGrowth | null>(null)
  const [unread, setUnread] = useState(false)
  const [asking, setAsking] = useState(false)
  const [choice, setChoice] = useState<AutoGrowthInclude>('waiting')
  const [limit, setLimit] = useState('')
  const [money, setMoney] = useState('')
  const [price, setPrice] = useState('')
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<'failed' | null>(null)

  const load = useCallback(() => runtimeAutoGrowth().then((s) => { setState(s); setUnread(false) }, () => setUnread(true)), [])
  useEffect(() => { void load() }, [load])

  const n = (value: number) => value.toLocaleString(i18n.language)
  const preview = state?.preview
  const paid = !!preview?.pay_per_use
  const waiting = (preview?.waiting.sources ?? 0) > 0 || (preview?.backfill.sources ?? 0) > 0
  const include: AutoGrowthInclude = choice === 'all' && preview?.backfill.sources ? 'all'
    : choice === 'waiting' && preview?.waiting.sources ? 'waiting'
    : choice === 'new' ? 'new'
    : (preview?.waiting.sources ? 'waiting' : 'new')
  const valid = positive(limit) && (!price || positive(price)) && (!money || (positive(money) && positive(price)))
  const noModel = preview !== undefined && !preview.provider
  const on = state?.on ?? false
  const paused = !!state?.paused
  const problem = on ? state?.problem ?? null : null

  const ask = () => {
    setChoice(preview?.waiting.sources ? 'waiting' : 'new')
    setLimit(String(state?.preview.default_tokens ?? ''))
    setMoney(''); setPrice(''); setNote(null)
    if (waiting || paid) setAsking(true)
    else void turnOn('new')
  }
  const turnOn = async (next: AutoGrowthInclude = include) => {
    if (!state) return
    setBusy(true); setNote(null)
    try {
      await runtimeAutoGrowthOn(state.preview, {
        include: next, max_tokens: Number(limit || state.preview.default_tokens),
        ...(positive(price) ? { price_per_mtok_usd: Number(price) } : {}),
        ...(positive(money) && positive(price) ? { max_cost_usd: Number(money) } : {}),
      })
      setAsking(false)
    } catch { setNote('failed') }
    await load()
    setBusy(false)
  }
  const turnOff = async () => {
    if (!state?.grant) return
    setBusy(true); setNote(null)
    try { await runtimeLibraryGrantRevoke(state.grant.id) } catch { setNote('failed') }
    await load()
    setBusy(false)
  }
  const retry = async (sourceId: string) => {
    setBusy(true); setNote(null)
    try { await runtimeAutoGrowthRetry(sourceId) } catch { setNote('failed') }
    await load()
    setBusy(false)
  }

  return (
    <>
      <div className="sn-set-row" data-testid="auto-growth" data-state={on ? 'on' : 'off'}>
        <div>
          <b>{t('autoGrowth.title')}</b>
          <span>{t('autoGrowth.lead')}</span>
          {preview?.provider && <span data-testid="auto-growth-row-where">{whereTo(preview.local)}</span>}
          {preview?.provider && <span data-testid="auto-growth-route">{t('autoGrowth.route', {
            provider: grantEngine(preview), host: preview.egress_host, cap: n(preview.default_tokens),
          })}</span>}
          {on && state?.grant && <>
            <span data-testid="auto-growth-grant">{t('autoGrowth.on', {
              provider: grantEngine(state.grant), host: state.grant.egress_host,
              used: n(state.grant.used_tokens), max: n(state.grant.max_tokens),
              date: new Date(state.grant.expires_at).toLocaleDateString(i18n.language),
            })}{state.grant.max_cost_usd != null && t('autoGrowth.onMoney', { money: state.grant.max_cost_usd })}</span>
            <span data-testid="auto-growth-counts">{t('autoGrowth.counts', {
              pending: n(state.counts.pending), done: n(state.counts.done), skipped: n(state.counts.skipped),
              stuck: n(state.counts.uncertain + state.counts.failed),
            })}</span>
          </>}
          {unread && <span className="sn-set-reason">{t('autoGrowth.unread')}</span>}
          {!on && noModel && <span className="sn-set-reason">{t('autoGrowth.reason.no_model')}</span>}
          {paused && <span className="sn-set-reason" role="status" data-testid="auto-growth-paused">{t('autoGrowth.paused')}</span>}
          {problem && <span className="sn-set-reason" role="status" data-testid="auto-growth-problem">{autoGrowthReason(t, i18n.language, problem)}</span>}
          {note && !asking && <span className="sn-set-reason" role="alert">{t(`autoGrowth.${note}`)}</span>}
          {(state?.uncertain ?? []).map((item) => (
            <span key={`${item.step}:${item.region_id || item.source_id}`} data-testid="auto-growth-uncertain">
              {item.region_id ? <>
                {t('autoGrowth.uncertainRegion', { name: item.region_name || item.region_id })}{' '}
                <Link data-go={`shelf:${routeKey(item.region_id)}`}>{t('autoGrowth.toRegion')}</Link>
              </> : <>
                {t('autoGrowth.uncertain', { id: item.source_id })}
                <Button data-testid="auto-growth-retry" disabled={busy} onClick={() => void retry(item.source_id)}>{t('autoGrowth.retry')}</Button>
              </>}
            </span>
          ))}
        </div>
        {paused && <Button data-testid="auto-growth-resume" disabled={busy || noModel} onClick={ask}>{t('autoGrowth.resume')}</Button>}
        <Switch checked={on} label={t('autoGrowth.title')} disabled={!state || busy || (!on && noModel)}
          onChange={() => { if (on) void turnOff(); else ask() }} />
      </div>
      <Dialog open={asking} onClose={() => setAsking(false)} closeLabel={t('library.cancel')} title={t('autoGrowth.askTitle')}
        footer={<>
          <Button variant="text" onClick={() => setAsking(false)}>{t('library.cancel')}</Button>
          <Button variant="primary" data-testid="auto-growth-send" disabled={busy || noModel || !valid} onClick={() => void turnOn()}>{paused ? t('autoGrowth.resume') : t('autoGrowth.turnOn')}</Button>
        </>}>
        {preview && <div className="sn-set-ask" data-testid="auto-growth-ask">
          <p data-testid="auto-growth-where">{whereTo(preview.local)}</p>
          <p data-testid="auto-growth-sent">{t('autoGrowth.sent', { provider: grantEngine(preview), host: preview.egress_host })}</p>
          {preview.waiting.sources > 0 && <label><Radio name="auto-growth-scope" data-testid="auto-growth-waiting" checked={include === 'waiting'} onChange={() => setChoice('waiting')} /> {t('autoGrowth.waiting', {
            count: preview.waiting.sources, calls: n(preview.waiting.calls), tokens: n(preview.waiting.tokens),
          })}</label>}
          <label><Radio name="auto-growth-scope" data-testid="auto-growth-new" checked={include === 'new'} onChange={() => setChoice('new')} /> {t('autoGrowth.newOnly')}</label>
          <label><Radio name="auto-growth-scope" data-testid="auto-growth-backfill" checked={include === 'all'} disabled={!preview.backfill.sources} onChange={() => setChoice('all')} /> {t('autoGrowth.backfill', {
            count: preview.backfill.sources, calls: n(preview.backfill.calls), tokens: n(preview.backfill.tokens),
          })}</label>
          <label>{t('autoGrowth.limit')} <Input variant="number" min={1} required data-testid="auto-growth-limit" value={limit} invalid={!positive(limit)} onChange={(e) => setLimit(e.target.value)} /></label>
          {paid && <>
            <label>{t('autoGrowth.money')} <Input variant="number" min={0} step="any" data-testid="auto-growth-money" value={money} onChange={(e) => setMoney(e.target.value)} /></label>
            <label>{t('autoGrowth.price')} <Input variant="number" min={0} step="any" data-testid="auto-growth-price" value={price} onChange={(e) => setPrice(e.target.value)} /></label>
          </>}
          {note && <p className="sn-set-reason" role="alert">{t(`autoGrowth.${note}`)}</p>}
        </div>}
      </Dialog>
    </>
  )
}
