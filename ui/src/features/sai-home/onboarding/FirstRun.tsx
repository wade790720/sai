import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LanguageSwitcher } from '../../../i18n/LanguageSwitcher'
import { modeKey, runtimeProviders, type ProviderCard } from '../../../lib/runtimeApi'
import { KEY_IDS, saveModelKey, type KeyId } from '../settings/modelKeys'
import { SandboxStart } from '../sandbox/Sandbox'
import { inSandbox } from '../sandbox/mode'
import { OutboundSwitches } from '../settings/OutboundSwitches'
import { useToast } from '../shell/Toast'
import { Select } from '../../../components/Listbox'
import '../settings/sai-setup.css'

const doneKey = () => modeKey('sai.firstRun.done')

/** First run: one model key (optional), then the outbound switches. Shown once. */
export function FirstRun({ onDone }: { onDone: () => void }) {
  const { t } = useTranslation('saiSetup')
  const { t: ts } = useTranslation('saiSandbox')
  const sandbox = inSandbox()
  const toast = useToast()
  const [step, setStep] = useState<1 | 2>(1)
  const [cards, setCards] = useState<ProviderCard[]>([])
  const [provider, setProvider] = useState<KeyId>('anthropic')
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const modalRef = useRef<HTMLDivElement>(null)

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
      toast(t(ok ? 'keys.saved' : 'keys.saveFailed'))
      if (ok) setStep(2)
    } catch {
      toast(t('keys.saveFailed'))
    } finally {
      setBusy(false)
    }
  }

  const finish = () => {
    markFirstRunDone()
    onDone()
  }

  // A real modal for keyboard and screen-reader users: the page behind is inert,
  // focus starts inside on each step, and Escape skips setup (Settings can reopen it).
  useEffect(() => {
    const modal = modalRef.current
    if (!modal?.parentElement) return
    const behind = [...modal.parentElement.children].filter((el): el is HTMLElement => el !== modal && el instanceof HTMLElement)
    behind.forEach((el) => { el.inert = true })
    return () => behind.forEach((el) => { el.inert = false })
  }, [])
  useEffect(() => {
    modalRef.current?.querySelector<HTMLElement>('input, select, button')?.focus()
  }, [step])

  return (
    <div ref={modalRef} className="sn-set-modal" onKeyDown={(e) => { if (e.key === 'Escape') finish() }}>
      <div className="sn-set-first" role="dialog" aria-modal="true" aria-labelledby="sn-set-first-title">
        <div className="sn-set-first__top">
          <span className="sn-set-orb" aria-hidden />
          <b>{t('first.title')}</b>
          <LanguageSwitcher className="sn-set-lang" />
        </div>
        <div className="sn-set-steps" role="img" aria-label={t('first.steps', { n: step })}>
          <i className="is-on" />
          <i className={step === 2 ? 'is-on' : ''} />
        </div>
        {step === 1 ? (
          <form onSubmit={(e) => { e.preventDefault(); if (!sandbox && value.trim()) void save() }}>
            <h2 id="sn-set-first-title">{t('first.keyTitle')}</h2>
            <p>{t('keys.lead')}</p>
            <SandboxStart variant="link" />
            {sandbox ? <p>{ts('noKeys')}</p> : (
              <div className="sn-set-first__key">
                <Select value={provider} onChange={(v) => setProvider(v as KeyId)} label={t('keys.provider')} options={KEY_IDS.map((id) => ({ value: id, label: label(id) }))} />
                <input type="password" autoComplete="off" spellCheck={false} value={value} onChange={(e) => setValue(e.target.value)} placeholder={placeholder} aria-label={placeholder} />
              </div>
            )}
            <div className="sn-set-actions">
              <button type="button" onClick={() => { setValue(''); setStep(2) }}>{t('first.skip')}</button>
              {!sandbox && <button type="submit" className="is-primary" disabled={busy || !value.trim()}>{busy ? t('keys.saving') : t('keys.save')}</button>}
            </div>
          </form>
        ) : (
          <>
            <h2 id="sn-set-first-title">{t('first.outTitle')}</h2>
            {sandbox ? <p>{ts('personOnly')}</p> : <OutboundSwitches />}
            <div className="sn-set-actions">
              <button type="button" className="is-primary" onClick={finish}>{t('first.start')}</button>
            </div>
          </>
        )}
      </div>
    </div>
  )
}

// eslint-disable-next-line react-refresh/only-export-components
export function markFirstRunDone(): void {
  try {
    localStorage.setItem(doneKey(), '1')
  } catch {
    /* storage blocked: setup shows again next visit */
  }
}

// eslint-disable-next-line react-refresh/only-export-components
export function needsFirstRun(): boolean {
  try {
    return localStorage.getItem(doneKey()) === null
  } catch {
    return true
  }
}
