import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { LanguageSwitcher } from '../../../i18n/LanguageSwitcher'
import { runtimeFirstRunDone, runtimeProviders, type ProviderCard } from '../../../lib/runtimeApi'
import { KEY_IDS, saveModelKey, type KeyId } from '../settings/modelKeys'
import { useToast } from '../../../components/useToast'
import { Button } from '../../../components/Button'
import { Input } from '../../../components/Input'
import { Select } from '../../../components/Select'
import { Radio } from '../../../components/Radio'
import { layerRoot } from '../../../components/cx'
import { FirstRunContext, type SavedContext } from './FirstRunContext'
import { emptyContextDraft, type ContextDraft } from './contextDraft'
import { FirstRunSocial } from './FirstRunSocial'
import { FirstRunChatGPT } from './FirstRunChatGPT'
import { useCollectionImport } from '../collection/useCollectionImport'
import '../settings/sai-setup.css'

const STEPS = ['tour', 'social', 'context', 'key'] as const
type Step = (typeof STEPS)[number]
const TOUR_POINTS = ['library', 'chat', 'map', 'today', 'privacy'] as const

/** First run, once per Workspace: tour, 連結社群, 個人脈絡, then a model (ChatGPT sign-in or a key). Every step can be skipped. */
export function FirstRun({ onDone }: { onDone: (review?: boolean) => void }) {
  const { t } = useTranslation('saiSetup')
  const toast = useToast()
  const [step, setStep] = useState(0)
  const [cards, setCards] = useState<ProviderCard[]>([])
  const [provider, setProvider] = useState<KeyId>('anthropic')
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const [method, setMethod] = useState<'chatgpt' | 'key'>('chatgpt')
  const social = useCollectionImport()
  const imported = social.collection?.status === 'CONFIRMED' ? social.collection.summary?.personal.length ?? 0 : null
  const socialBusy = social.phase === 'uploading' || social.phase === 'inventory' || social.phase === 'confirming'
  const [contextDraft, setContextDraft] = useState<ContextDraft>(emptyContextDraft)
  const [contextSaved, setContextSaved] = useState<Record<string, SavedContext>>({})
  const [contextBusy, setContextBusy] = useState(false)
  const modalRef = useRef<HTMLDivElement>(null)
  // A provider switched off is never used by chat, so it does not skip the step.
  const hasKey = cards.some((c) => c.enabled && ((c.credential && c.configured) || c.login?.state === 'SIGNED_IN'))
  // Offered even while off: it ships switched off, and choosing it here switches it on. SAI_CODEX_SUBSCRIPTION=0 drops the card.
  const subscription = cards.find((c) => c.login)
  const viaChatgpt = !!subscription && method === 'chatgpt'
  const steps: readonly Step[] = hasKey ? STEPS.slice(0, -1) : STEPS
  const name = steps[Math.min(step, steps.length - 1)]
  const stepBusy = name === 'social' ? socialBusy : name === 'context' && contextBusy
  const next = () => (step >= steps.length - 1 ? finish() : setStep((n) => n + 1))
  const back = () => { setValue(''); setStep((n) => n - 1) }

  useEffect(() => {
    let alive = true
    runtimeProviders().then((view) => { if (alive) setCards(view.providers) }).catch(() => { /* ids still work as labels */ })
    return () => { alive = false }
  }, [])

  const label = (id: KeyId) => cards.find((c) => c.id === id)?.label ?? id
  const placeholder = t('keys.placeholder', { provider: label(provider) })

  const save = async () => {
    setBusy(true)
    try {
      const ok = await saveModelKey(provider, value)
      setValue('')
      toast(t(ok ? 'keys.saved' : 'keys.saveFailed'), ok ? 'info' : 'error')
      if (ok) finish()
    } catch {
      toast(t('keys.saveFailed'), 'error')
    } finally {
      setBusy(false)
    }
  }

  const finish = useCallback(() => {
    void runtimeFirstRunDone().catch(() => { /* unreachable runtime: the flow asks again next visit */ })
    onDone((imported ?? 0) > 0)
  }, [imported, onDone])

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
      if (e.key === 'Escape') finish()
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
              <Button onClick={finish}>{t('first.skipAll')}</Button>
              <Button variant="primary" onClick={next}>{t('first.next')}</Button>
            </div>
          </form>
        )}
        {name === 'social' && <FirstRunSocial onNext={next} imp={social} imported={imported} busy={socialBusy} />}
        {name === 'context' && <FirstRunContext onNext={next} draft={contextDraft} setDraft={setContextDraft} saved={contextSaved} setSaved={setContextSaved} busy={contextBusy} setBusy={setContextBusy} />}
        {name === 'key' && (
          <form onSubmit={(e) => { e.preventDefault(); if (!viaChatgpt && value.trim()) void save() }}>
            <h2 id="sn-set-first-title">{t(subscription ? 'first.modelTitle' : 'first.keyTitle')}</h2>
            <p>{t(subscription ? 'first.modelLead' : 'keys.lead')}</p>
            {subscription && (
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
            {subscription && viaChatgpt ? (
              <FirstRunChatGPT card={subscription} onSignedIn={finish} onSkip={finish} />
            ) : (
              <>
                <div className="sn-set-first__key">
                  <Select value={provider} onChange={(v) => setProvider(v as KeyId)} label={t('keys.provider')} options={KEY_IDS.map((id) => ({ value: id, label: label(id) }))} />
                  <Input variant="password" autoComplete="off" spellCheck={false} value={value} onChange={(e) => setValue(e.target.value)} placeholder={placeholder} aria-label={placeholder} />
                </div>
                <div className="sn-set-actions">
                  <Button onClick={() => { setValue(''); finish() }}>{t('first.skip')}</Button>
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
