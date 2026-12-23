import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { useToast } from '../../../components/useToast'

/** 「有用」 and 「沒用」. The latest click counts, so the choice can change. `save` throws when Sai could not record it. */
export function UsefulChoice({ label, useful, save }: {
  label: string
  useful: boolean | null
  save: (useful: boolean) => Promise<void>
}) {
  const { t } = useTranslation('saiChat')
  const toast = useToast()
  const [busy, setBusy] = useState(false)

  const choose = async (next: boolean) => {
    if (busy || useful === next) return
    setBusy(true)
    try {
      await save(next)
    } catch {
      toast(t('feedback.error'), 'error')
    }
    setBusy(false)
  }

  return (
    <span className="sn-chat-fb" role="group" aria-label={label}>
      <Button aria-pressed={useful === true} disabled={busy} onClick={() => void choose(true)}>{t('feedback.useful')}</Button>
      <Button aria-pressed={useful === false} disabled={busy} onClick={() => void choose(false)}>{t('feedback.notUseful')}</Button>
    </span>
  )
}
