import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  ACTIVATE_GROWTH_TOKENS_PER_SOURCE, RuntimeHttpError, runtimeActivateGrowthGrant, runtimeActivateGrowthPreview, type ActivateGrowthPreview,
} from '../../../lib/runtimeApi'
import { Button } from '../../../components/Button'
import { Checkbox } from '../../../components/Checkbox'
import { Input } from '../../../components/Input'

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
 */
export function ActivateConsent(props: ConsentProps) {
  const { t } = useTranslation('saiShell')
  return <Consent {...props} needsGrant={false} unavailable={t('growthConsent.unavailable')}
    goLabel={(granting) => granting ? t('growthConsent.goGrow') : t('growthConsent.goPlain')} />
}

/**
 * The later-consent entry on a source page: the source is already active, so the only action is to grow
 * (no "activate without growth"), and a source whose staging run is gone says so.
 */
export function GrowConsent(props: ConsentProps) {
  const { t } = useTranslation('saiShell')
  return <Consent {...props} needsGrant unavailable={t('growthConsent.unavailableLater')} goLabel={() => t('growthConsent.goGrowOnly')} />
}

type ConsentProps = {
  runIds: string[]
  busy: boolean
  /** `grantId` is set only when the Owner agreed and the grant was made. */
  onConfirm: (grantId?: string) => void
  onCancel: () => void
}

function Consent({ runIds, busy, needsGrant, unavailable, goLabel, onConfirm, onCancel }: ConsentProps & {
  /** The go button stays off until a grant can be made. */
  needsGrant: boolean
  unavailable: string
  goLabel: (granting: boolean) => string
}) {
  const { t, i18n } = useTranslation('saiShell')
  const [preview, setPreview] = useState<ActivateGrowthPreview | 'unavailable' | 'staging_gone' | null>(null)
  const [agree, setAgree] = useState(false)
  const [working, setWorking] = useState(false)
  const [failed, setFailed] = useState(false)
  const [tokenCap, setTokenCap] = useState<number | null>(null)
  const key = runIds.join('|')
  const [shownKey, setShownKey] = useState(key)
  if (shownKey !== key) {
    setShownKey(key)
    setPreview(null); setAgree(false); setFailed(false); setTokenCap(null)
  }

  useEffect(() => {
    let live = true
    runtimeActivateGrowthPreview(runIds).then((p) => {
      if (!live) return
      setPreview(p)
      setTokenCap(p.max_tokens ?? p.count * ACTIVATE_GROWTH_TOKENS_PER_SOURCE)
    }, (err: unknown) => {
      if (live) setPreview(err instanceof RuntimeHttpError && err.code === 'staging_run_not_found' ? 'staging_gone' : 'unavailable')
    })
    return () => { live = false }
  }, [key])

  const offer = preview && typeof preview === 'object' && preview.ok && preview.provider && preview.count > 0 ? preview : null
  const defaultCap = offer ? (offer.max_tokens ?? offer.count * ACTIVATE_GROWTH_TOKENS_PER_SOURCE) : 0
  const effectiveCap = tokenCap === null || !Number.isFinite(tokenCap) ? defaultCap : Math.min(Math.max(Math.floor(tokenCap), 1), defaultCap)

  const confirm = async () => {
    if (!agree || !offer) { onConfirm(); return }
    setWorking(true); setFailed(false)
    try {
      onConfirm((await runtimeActivateGrowthGrant(offer, { max_tokens: effectiveCap })).id)
    } catch {
      setFailed(true)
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
            provider: t('growthConsent.chain', { provider: offer.provider, chain: offer.chain.map((m) => m || t('growthConsent.planDefault')).join(' → ') }),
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
      {preview !== null && preview !== 'staging_gone' && !offer && <p>{unavailable}</p>}
      <label>
        <Checkbox data-testid="activate-consent-agree" checked={agree} disabled={!offer || working}
          onChange={(on) => { setAgree(on); setFailed(false) }} />
        {t('growthConsent.agree')}
      </label>
      {failed && <p role="alert">{t('growthConsent.failed')}</p>}
      <span className="sn-growth-consent__actions">
        <Button variant="primary" data-testid="activate-consent-go" disabled={busy || working || preview === null || (needsGrant && !(agree && offer))} onClick={() => void confirm()}>
          {goLabel(Boolean(agree && offer))}
        </Button>
        <Button variant="text" disabled={working} onClick={onCancel}>{t('growthConsent.cancel')}</Button>
      </span>
    </section>
  )
}
