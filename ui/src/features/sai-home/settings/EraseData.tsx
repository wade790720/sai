import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { Input } from '../../../components/Input'
import { runtimeRequestErase } from '../../../lib/runtimeApi'

export function EraseData() {
  const { t } = useTranslation('saiSetup')
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const phrase = t('erase.phrase')
  const ready = typed.trim() === phrase && !busy

  const request = async () => {
    setBusy(true)
    setFailed(false)
    try {
      await runtimeRequestErase()
      location.reload() // EraseGate takes over the page
    } catch {
      setFailed(true)
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby="sn-set-erase">
      <h2 id="sn-set-erase">{t('erase.title')}</h2>
      <p>{t('erase.lead')}</p>
      <p>{t('erase.kept')}</p>
      <p id="sn-set-erase-type">{t('erase.typeLabel', { phrase })}</p>
      <form className="sn-set-key__form" onSubmit={(e) => { e.preventDefault(); if (ready) void request() }}>
        <Input value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" spellCheck={false}
          aria-labelledby="sn-set-erase-type" />
        <Button type="submit" variant="danger" disabled={!ready}>{t('erase.confirm')}</Button>
      </form>
      {failed && <p className="sn-set-reason" role="alert">{t('erase.failed')}</p>}
    </section>
  )
}
