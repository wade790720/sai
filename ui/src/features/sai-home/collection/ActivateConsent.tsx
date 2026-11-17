import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  ACTIVATE_GROWTH_TOKENS_PER_SOURCE, RuntimeHttpError, runtimeActivateGrowthGrant, runtimeActivateGrowthPreview, type ActivateGrowthPreview,
} from '../../../lib/runtimeApi'
import { Button } from '../../../components/Button'
import { Checkbox } from '../../../components/Checkbox'
import { Input } from '../../../components/Input'

/** What the Owner has ticked on this card (INTAKE-GROWTH-CONSENT-001: parent owns the confirm button). */
export type ActivateConsentChoice = {
  agree: boolean
  offer: ActivateGrowthPreview | null
  maxTokens: number
}

/**
 * LIB-ACTIVATE-GROWTH-GRANT-001: the step before an Activate press.
 *
 * Growing Knowledge from an activated source is a model call, so it needs the Owner's grant:
 * the purpose, the provider and its model chain, and how many sources and calls. Ticked: a grant
 * is made from the preview shown here, then the activation runs with it. Not ticked: the sources
 * are activated and Sai grows nothing from them. A preview that fails is the same as not ticked.
 *
 * The card states the numbers the grant will get: sources, calls, N × about 30k tokens = M (the default cap;
 * the Owner may lower it, never raise it here), money (免費額度 when no price is stated), provider and chain, 24 hours.
 * `growOnly` is the later-consent entry on a source page: the source is already active, so the only
 * action is to grow (no "activate without growth"), and a source whose staging run is gone says so.
 *
 * `actions="none"` (INTAKE-GROWTH-CONSENT-001): same disclosure and checkbox beside 「確認分流」; the parent
 * reads the choice and creates the grant when that button is pressed.
 */
export function ActivateConsent({ runIds, busy, growOnly = false, actions = 'full', onConfirm, onCancel, onChoice }: {
  runIds: string[]
  busy: boolean
  growOnly?: boolean
  actions?: 'full' | 'none'
  /** `grantId` is set only when the Owner agreed and the grant was made. Unused when `actions="none"`. */
  onConfirm?: (grantId?: string) => void
  onCancel?: () => void
  onChoice?: (choice: ActivateConsentChoice) => void
}) {
  const { t, i18n } = useTranslation('saiShell')
  const [preview, setPreview] = useState<ActivateGrowthPreview | 'unavailable' | 'staging_gone' | null>(null)
  const [agree, setAgree] = useState(false)
  const [working, setWorking] = useState(false)
  const [failed, setFailed] = useState(false)
  const [tokenCap, setTokenCap] = useState<number | null>(null)
  const key = runIds.join('|')

  useEffect(() => {
    let live = true
    setPreview(null); setAgree(false); setFailed(false); setTokenCap(null)
    runtimeActivateGrowthPreview(runIds).then((p) => {
      if (!live) return
      setPreview(p)
      setTokenCap(p.max_tokens ?? p.count * ACTIVATE_GROWTH_TOKENS_PER_SOURCE)
    }, (err: unknown) => {
      if (live) setPreview(err instanceof RuntimeHttpError && err.code === 'staging_run_not_found' ? 'staging_gone' : 'unavailable')
    })
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runIds is compared by its content
  }, [key])

  const offer = preview && typeof preview === 'object' && preview.ok && preview.provider && preview.count > 0 ? preview : null
  const defaultCap = offer ? (offer.max_tokens ?? offer.count * ACTIVATE_GROWTH_TOKENS_PER_SOURCE) : 0
  // The Owner can only lower the default: whatever is typed is held to 1..default.
  const effectiveCap = tokenCap === null || !Number.isFinite(tokenCap) ? defaultCap : Math.min(Math.max(Math.floor(tokenCap), 1), defaultCap)

  useEffect(() => {
    onChoice?.({ agree, offer, maxTokens: effectiveCap })
  }, [agree, offer, effectiveCap, onChoice])

  const confirm = async () => {
    if (!onConfirm) return
    if (!agree || !offer) { onConfirm(); return }
    setWorking(true); setFailed(false)
    try {
      onConfirm((await runtimeActivateGrowthGrant(offer, { max_tokens: effectiveCap })).id)
    } catch {
      setFailed(true) // for example the sources changed: show it, and let the Owner activate without growth
    } finally {
      setWorking(false)
    }
  }

  return (
    <section className="sn-growth-consent" data-testid="activate-consent" aria-label={t('growthConsent.title')}>
      <b>{t('growthConsent.title')}</b>
      {preview === null && <p>{t('growthConsent.loading')}</p>}
      {offer && (
        <p data-testid="activate-consent-disclosure" data-provider={offer.provider} data-count={offer.count}>
          {t('growthConsent.disclosure', {
            count: offer.count,
            calls: offer.max_calls,
            tokens: defaultCap.toLocaleString(i18n.language),
            money: !offer.money || offer.money === 'free_quota' ? t('growthConsent.moneyFree') : offer.money,
            provider: t('growthConsent.chain', { provider: offer.provider, chain: offer.chain.join(' → ') }),
          })}
        </p>
      )}
      {offer && (
        <label data-testid="activate-consent-tokens-row">
          {t('growthConsent.tokenCap')}
          <Input variant="number" data-testid="activate-consent-tokens" min={1} max={defaultCap} step={1000}
            value={Number.isFinite(tokenCap) && tokenCap !== null ? tokenCap : ''} disabled={working}
            onChange={(event) => setTokenCap(event.target.value === '' ? NaN : Number(event.target.value))} />
          <small>{t('growthConsent.tokenCapHint', { max: defaultCap.toLocaleString(i18n.language) })}</small>
        </label>
      )}
      {preview === 'staging_gone' && <p data-testid="activate-consent-gone">{t('growthConsent.stagingGone')}</p>}
      {preview !== null && preview !== 'staging_gone' && !offer && <p>{growOnly ? t('growthConsent.unavailableLater') : t('growthConsent.unavailable')}</p>}
      <label>
        <Checkbox data-testid="activate-consent-agree" checked={agree} disabled={!offer || working}
          onChange={(on) => { setAgree(on); setFailed(false) }} />
        {t('growthConsent.agree')}
      </label>
      {failed && <p role="alert">{t('growthConsent.failed')}</p>}
      {actions === 'full' && (
        <span className="sn-growth-consent__actions">
          <Button variant="primary" data-testid="activate-consent-go" disabled={busy || working || preview === null || (growOnly && !(agree && offer))} onClick={() => void confirm()}>
            {growOnly ? t('growthConsent.goGrowOnly') : agree && offer ? t('growthConsent.goGrow') : t('growthConsent.goPlain')}
          </Button>
          <Button variant="text" disabled={working} onClick={onCancel}>{t('growthConsent.cancel')}</Button>
        </span>
      )}
    </section>
  )
}
