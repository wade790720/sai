import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { Dialog } from '../../../components/Dialog'
import { Input } from '../../../components/Input'
import { Radio } from '../../../components/Radio'
import { Switch } from '../../../components/Switch'
import {
  RuntimeHttpError, runtimeAutoGrowth, runtimeAutoGrowthOn, runtimeLibraryGrantRevoke, type AutoGrowth, type AutoGrowthInclude, type AutoGrowthPreview,
} from '../../../lib/runtimeApi'
import { autoGrowthReason } from '../knowledge/library/autoGrowth'

const positive = (text: string) => Number(text) > 0 && Number.isFinite(Number(text))

/** 新來源自動成長: one standing grant. The dialog shows the runtime's preview and sends exactly that back. */
export function AutoGrowthSwitch() {
  const { t, i18n } = useTranslation('saiShell')
  const [state, setState] = useState<AutoGrowth | null>(null)
  const [unread, setUnread] = useState(false)
  const [asking, setAsking] = useState(false)
  const [choice, setChoice] = useState<AutoGrowthInclude>('new')
  const [limit, setLimit] = useState('')
  const [money, setMoney] = useState('')
  const [price, setPrice] = useState('')
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<'changed' | 'failed' | null>(null)

  const load = useCallback(() => runtimeAutoGrowth().then((s) => { setState(s); setUnread(false) }, () => setUnread(true)), [])
  useEffect(() => { void load() }, [load])

  const n = (value: number) => value.toLocaleString(i18n.language)
  const models = (shown: Pick<AutoGrowthPreview, 'chains'>) => [...new Set([...(shown.chains?.growth ?? []), ...(shown.chains?.refine ?? [])])]
    .map((m) => m || t('autoGrowth.planDefault')).join(t('library.listSep'))
  const ask = () => {
    setChoice('waiting'); setLimit(String(state?.preview.default_tokens ?? '')); setMoney(''); setPrice(''); setNote(null); setAsking(true)
  }
  const turnOn = async () => {
    if (!state) return
    setBusy(true); setNote(null)
    try {
      await runtimeAutoGrowthOn(state.preview, {
        include, max_tokens: Number(limit), ...(money ? { max_cost_usd: Number(money), price_per_mtok_usd: Number(price) } : {}),
      })
      setAsking(false)
    } catch (err) {
      setNote(err instanceof RuntimeHttpError && err.code === 'consent_mismatch' ? 'changed' : 'failed')
    }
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

  const on = state?.on ?? false
  const preview = state?.preview
  // What waits in the queue goes on unless the person leaves it out.
  const include = choice === 'waiting' && !preview?.waiting.sources || choice === 'all' && !preview?.backfill.sources ? 'new' : choice
  const part = include === 'all' ? preview?.backfill : include === 'waiting' ? preview?.waiting : undefined
  const problem = on ? state?.problem ?? null : null
  const noModel = preview !== undefined && !preview.provider
  // Only a new grant ends these; the others end by themselves or in the model settings.
  const renew = problem !== null && ['grant_expired', 'token_budget', 'cost_budget', 'engine_changed', 'window_smaller'].includes(problem.reason)
  const valid = positive(limit) && (!money && !price || positive(money) && positive(price))

  return (
    <>
      <div className="sn-set-row" data-testid="auto-growth" data-state={on ? 'on' : 'off'}>
        <div>
          <b>{t('autoGrowth.title')}</b>
          <span>{t('autoGrowth.lead')}</span>
          {on && state?.grant && <>
            <span data-testid="auto-growth-grant">{t('autoGrowth.on', {
              provider: state.grant.provider, models: models(state.grant), host: state.grant.egress_host,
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
          {problem && <span className="sn-set-reason" role="status" data-testid="auto-growth-problem">{autoGrowthReason(t, i18n.language, problem)}</span>}
          {note && !asking && <span className="sn-set-reason" role="alert">{t(`autoGrowth.${note}`)}</span>}
        </div>
        {renew && <Button data-testid="auto-growth-renew" disabled={busy || noModel} onClick={ask}>{t('autoGrowth.renew')}</Button>}
        <Switch checked={on} label={t('autoGrowth.title')} disabled={!state || busy || (!on && noModel)} onChange={() => { if (on) void turnOff(); else ask() }} />
      </div>
      <Dialog open={asking} onClose={() => setAsking(false)} closeLabel={t('library.cancel')} title={t('autoGrowth.askTitle')}
        footer={<>
          <Button variant="text" onClick={() => setAsking(false)}>{t('library.cancel')}</Button>
          <Button variant="primary" data-testid="auto-growth-send" disabled={busy || noModel || !valid} onClick={() => void turnOn()}>{t('autoGrowth.turnOn')}</Button>
        </>}>
        {preview && <div className="sn-set-ask" data-testid="auto-growth-ask">
          <p data-testid="auto-growth-sent">{t('autoGrowth.sent', { provider: preview.provider, models: models(preview), host: preview.egress_host })}</p>
          <p>{t('autoGrowth.terms', { days: Math.round(preview.max_ttl_hours / 24) })}</p>
          {preview.waiting.sources > 0 && <label><Radio name="auto-growth-scope" data-testid="auto-growth-waiting" checked={include === 'waiting'} onChange={() => setChoice('waiting')} /> {t('autoGrowth.waiting', {
            count: preview.waiting.sources, calls: n(preview.waiting.calls), tokens: n(preview.waiting.tokens),
          })}</label>}
          <label><Radio name="auto-growth-scope" data-testid="auto-growth-new" checked={include === 'new'} onChange={() => setChoice('new')} /> {t('autoGrowth.newOnly')}</label>
          <label><Radio name="auto-growth-scope" data-testid="auto-growth-backfill" checked={include === 'all'} disabled={!preview.backfill.sources} onChange={() => setChoice('all')} /> {t('autoGrowth.backfill', {
            count: preview.backfill.sources, calls: n(preview.backfill.calls), tokens: n(preview.backfill.tokens),
          })}</label>
          <label>{t('autoGrowth.limit')} <Input variant="number" min={1} required data-testid="auto-growth-limit" value={limit} invalid={!positive(limit)} onChange={(e) => setLimit(e.target.value)} /></label>
          {part && Number(limit) < part.tokens && <p className="sn-set-reason" data-testid="auto-growth-short">{t('autoGrowth.short')}</p>}
          <label>{t('autoGrowth.money')} <Input variant="number" min={0} step="any" data-testid="auto-growth-money" value={money} onChange={(e) => setMoney(e.target.value)} /></label>
          <label>{t('autoGrowth.price')} <Input variant="number" min={0} step="any" data-testid="auto-growth-price" value={price} onChange={(e) => setPrice(e.target.value)} /></label>
          {note && <p className="sn-set-reason" role="alert">{t(`autoGrowth.${note}`)}</p>}
        </div>}
      </Dialog>
    </>
  )
}
