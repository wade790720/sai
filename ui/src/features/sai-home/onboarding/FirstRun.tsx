import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { LanguageSwitcher } from '../../../i18n/LanguageSwitcher'
import { runtimeAutoGrowth, runtimeFirstRunDone, runtimeProviders, type AutoGrowthPreview, type ProviderCard } from '../../../lib/runtimeApi'
import { KEY_IDS, saveModelKey, type KeyId } from '../settings/modelKeys'
import { useToast } from '../../../components/useToast'
import { Button } from '../../../components/Button'
import { Input } from '../../../components/Input'
import { Select } from '../../../components/Select'
import { Radio } from '../../../components/Radio'
import { Switch } from '../../../components/Switch'
import { layerRoot } from '../../../components/cx'
import { FirstRunContext, type SavedContext } from './FirstRunContext'
import { emptyContextDraft, type ContextDraft } from './contextDraft'
import { FirstRunSocial } from './FirstRunSocial'
import { FirstRunChatGPT } from './FirstRunChatGPT'
import { useCollectionImport } from '../collection/useCollectionImport'
import { providerName } from '../../../lib/engineName'
import '../settings/sai-setup.css'

const STEPS = ['tour', 'social', 'context', 'key'] as const
type Step = (typeof STEPS)[number]
const TOUR_POINTS = ['library', 'chat', 'map', 'today', 'privacy'] as const

export function FirstRun({ onDone }: { onDone: (review?: boolean) => void }) {
  const { t } = useTranslation('saiSetup')
  const toast = useToast()
  const [step, setStep] = useState(0)
  const [cards, setCards] = useState<ProviderCard[]>([])
  const [provider, setProvider] = useState<KeyId>('anthropic')
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const [method, setMethod] = useState<'chatgpt' | 'key'>('chatgpt')
  const [autoOn, setAutoOn] = useState(true)
  const [preview, setPreview] = useState<AutoGrowthPreview | null>(null)
  const [cap, setCap] = useState('')
  const [price, setPrice] = useState('')
  const [paidAsk, setPaidAsk] = useState(false)
  const social = useCollectionImport()
  const imported = social.collection?.status === 'CONFIRMED' ? social.collection.summary?.personal.length ?? 0 : null
  const socialBusy = social.phase === 'uploading' || social.phase === 'inventory' || social.phase === 'confirming'
  const [contextDraft, setContextDraft] = useState<ContextDraft>(emptyContextDraft)
  const [contextSaved, setContextSaved] = useState<Record<string, SavedContext>>({})
  const [contextBusy, setContextBusy] = useState(false)
  const modalRef = useRef<HTMLDivElement>(null)
  const lineRef = useRef<AutoGrowthPreview | null>(null)
  const hasKey = cards.some((c) => c.enabled && ((c.credential && c.configured) || c.login?.state === 'SIGNED_IN'))
  const subscription = cards.find((c) => c.login)
  const viaChatgpt = !!subscription && method === 'chatgpt'
  const steps: readonly Step[] = hasKey && !paidAsk ? STEPS.slice(0, -1) : STEPS
  const name = steps[Math.min(step, steps.length - 1)]
  const stepBusy = name === 'social' ? socialBusy : name === 'context' && contextBusy
  const next = () => (step >= steps.length - 1 ? finish() : setStep((n) => n + 1))
  const back = () => { setValue(''); setStep((n) => n - 1) }

  const applyPreview = (next: AutoGrowthPreview) => {
    lineRef.current = next
    setPreview(next)
    setCap(String(next.default_tokens || ''))
  }

  useEffect(() => {
    let alive = true
    runtimeProviders().then((view) => { if (alive) setCards(view.providers) }).catch(() => {})
    runtimeAutoGrowth().then((view) => {
      if (!alive) return
      applyPreview(view.preview)
    }).catch(() => {})
    return () => { alive = false }
  }, [])

  const label = (id: KeyId) => providerName(id, cards.find((c) => c.id === id)?.label)
  const placeholder = t('keys.placeholder', { provider: label(provider) })

  const finish = useCallback(async (confirmPaid = false, line?: AutoGrowthPreview | null) => {
    if (paidAsk && !confirmPaid) return
    const shown = line ?? lineRef.current ?? preview
    const tokens = Number(cap)
    if (autoOn && shown?.pay_per_use && !(tokens > 0)) return
    try {
      await runtimeFirstRunDone({
        auto_organize: autoOn,
        ...(autoOn && tokens > 0 ? { max_tokens: tokens } : {}),
        ...(autoOn && shown?.pay_per_use && Number(price) > 0 ? { price_per_mtok_usd: Number(price) } : {}),
        ...(shown?.provider ? { provider: shown.provider, egress_host: shown.egress_host } : {}),
      })
    } catch {
      toast(t('first.auto.failed'), 'error')
      return
    }
    onDone((imported ?? 0) > 0)
  }, [autoOn, cap, imported, onDone, paidAsk, preview, price, t, toast])

  const save = async () => {
    setBusy(true)
    try {
      const ok = await saveModelKey(provider, value)
      setValue('')
      toast(t(ok ? 'keys.saved' : 'keys.saveFailed'), ok ? 'info' : 'error')
      if (!ok) return
      await afterKey()
    } catch {
      toast(t('keys.saveFailed'), 'error')
    } finally {
      setBusy(false)
    }
  }

  const afterKey = async () => {
    const view = await runtimeAutoGrowth()
    applyPreview(view.preview)
    runtimeProviders().then((cardsView) => setCards(cardsView.providers)).catch(() => {})
    if (autoOn && view.preview.pay_per_use) {
      setPaidAsk(true)
      return
    }
    await finish(false, view.preview)
  }

  useEffect(() => {
    const modal = modalRef.current
    const layer = modal?.parentElement
    if (!modal || !layer) return
    const held = new Set<HTMLElement>()
    const hold = () => {
      for (let el = modal.previousElementSibling; el; el = el.previousElementSibling) {
        if (el instanceof HTMLElement && !el.inert) { el.inert = true; held.add(el) }
      }
    }
    hold()
    const watch = new MutationObserver(hold)
    watch.observe(layer, { childList: true })
    return () => { watch.disconnect(); held.forEach((el) => { el.inert = false }) }
  }, [])
  useEffect(() => {
    modalRef.current?.querySelector<HTMLElement>('input:not([hidden]), select, button')?.focus()
  }, [step])

  return createPortal(
    <div ref={modalRef} className="sn-set-modal" onKeyDown={(e) => {
      e.stopPropagation()
      if (e.key === 'Escape') void finish()
    }}>
      <div className="sn-set-first" role="dialog" aria-modal="true" aria-labelledby="sn-set-first-title">
        <div className="sn-set-first__top">
          <b>{t('first.title')}</b>
          <LanguageSwitcher className="sn-set-lang" />
        </div>
        <div className="sn-set-steps" role="img" aria-label={t('first.steps', { n: step + 1, total: steps.length })}>
          {steps.map((id, i) => <i key={id} className={i <= step ? 'is-on' : ''} />)}
        </div>
        {step > 0 && <Button variant="text" className="sn-set-first__back" disabled={busy || stepBusy} onClick={back}>{t('first.back')}</Button>}
        {name === 'tour' && (
          <form onSubmit={(e) => e.preventDefault()}>
            <h2 id="sn-set-first-title">{t('first.tour.title')}</h2>
            <p>{t('first.tour.lead')}</p>
            <ul className="sn-set-first__points">
              {TOUR_POINTS.map((id) => <li key={id}><b>{t(`first.tour.${id}`)}</b> {t(`first.tour.${id}Body`)}</li>)}
            </ul>
            <div className="sn-set-actions">
              <Button onClick={() => void finish()}>{t('first.skipAll')}</Button>
              <Button variant="primary" onClick={next}>{t('first.next')}</Button>
            </div>
          </form>
        )}
        {name === 'social' && <FirstRunSocial onNext={next} imp={social} imported={imported} busy={socialBusy} />}
        {name === 'context' && <FirstRunContext onNext={next} draft={contextDraft} setDraft={setContextDraft} saved={contextSaved} setSaved={setContextSaved} busy={contextBusy} setBusy={setContextBusy} />}
        <div className="sn-set-row" data-testid="first-run-auto">
          <div>
            <b>{t('first.auto.title')}</b>
            {preview?.provider && <span data-testid="first-run-auto-route">{t('first.auto.route', {
              provider: providerName(preview.provider), host: preview.egress_host, cap: Number(cap || preview.default_tokens).toLocaleString(),
            })}</span>}
            {preview?.pay_per_use && autoOn && <>
              <label>{t('first.auto.cap')} <Input variant="number" min={1} data-testid="first-run-auto-cap" value={cap} onChange={(e) => setCap(e.target.value)} /></label>
              <label>{t('first.auto.price')} <Input variant="number" min={0} step="any" data-testid="first-run-auto-price" value={price} onChange={(e) => setPrice(e.target.value)} /></label>
            </>}
          </div>
          <Switch checked={autoOn} label={t('first.auto.title')} onChange={setAutoOn} />
        </div>
        {name === 'key' && (
          <form onSubmit={(e) => { e.preventDefault(); if (paidAsk) void finish(true); else if (!viaChatgpt && value.trim()) void save() }}>
            <h2 id="sn-set-first-title">{t(subscription ? 'first.modelTitle' : 'first.keyTitle')}</h2>
            <p>{t(subscription ? 'first.modelLead' : 'keys.lead')}</p>
            {subscription && !paidAsk && (
              <fieldset className="sn-set-first__group">
                <legend>{t('first.modelHow')}</legend>
                <div className="sn-set-first__choices">
                  {(['chatgpt', 'key'] as const).map((id) => (
                    <label key={id} className="sn-set-first__choice">
                      <Radio name="sn-set-first-model" checked={method === id} onChange={() => setMethod(id)} />
                      <span>{t(`first.method.${id}`)}</span>
                    </label>
                  ))}
                </div>
              </fieldset>
            )}
            {paidAsk ? (
              <div className="sn-set-actions">
                <Button type="submit" variant="primary" disabled={busy || (autoOn && !(Number(cap) > 0))}>{t('first.auto.done')}</Button>
              </div>
            ) : subscription && viaChatgpt ? (
              <FirstRunChatGPT card={subscription} onSignedIn={() => void afterKey()} onSkip={() => void finish()} />
            ) : (
              <>
                <div className="sn-set-first__key">
                  <Select value={provider} onChange={(v) => setProvider(v as KeyId)} label={t('keys.provider')} options={KEY_IDS.map((id) => ({ value: id, label: label(id) }))} />
                  <Input variant="password" autoComplete="off" spellCheck={false} value={value} onChange={(e) => setValue(e.target.value)} placeholder={placeholder} aria-label={placeholder} />
                </div>
                <div className="sn-set-actions">
                  <Button onClick={() => { setValue(''); void finish() }}>{t('first.skip')}</Button>
                  <Button type="submit" variant="primary" disabled={busy || !value.trim()}>{busy ? t('keys.saving') : t('keys.save')}</Button>
                </div>
              </>
            )}
          </form>
        )}
      </div>
    </div>,
    layerRoot(),
  )
}
