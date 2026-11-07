import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeAddContext } from '../../../lib/runtimeApi'

const FIELDS = [
  { key: 'profile', category: 'PROFILE' },
  { key: 'project', category: 'PROJECT' },
  { key: 'goal', category: 'GOAL' },
  { key: 'preference', category: 'PREFERENCE' },
] as const

/** 個人脈絡: each line the person types becomes declared Personal Context, through the same API as every other write. */
export function FirstRunContext({ onNext }: { onNext: () => void }) {
  const { t } = useTranslation('saiSetup')
  const [text, setText] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(0)
  const filled = FIELDS.filter((f) => (text[f.key] ?? '').trim())

  const save = async () => {
    setBusy(true)
    const left: Record<string, string> = {}
    let bad = 0
    for (const f of filled) {
      const content = text[f.key].trim()
      try {
        await runtimeAddContext(f.category, content.slice(0, 40), content)
      } catch {
        bad += 1
        left[f.key] = text[f.key] // only the lines that did not save stay, so a retry never writes one twice
      }
    }
    setBusy(false)
    setFailed(bad)
    if (bad === 0) onNext()
    else setText(left)
  }

  return (
    <form onSubmit={(e) => { e.preventDefault(); if (filled.length && !busy) void save() }}>
      <h2 id="sn-set-first-title">{t('first.context.title')}</h2>
      <p>{t('first.context.lead')}</p>
      {FIELDS.map((f) => (
        <label key={f.key} className="sn-set-first__field">
          <span>{t(`first.context.${f.key}`)}</span>
          <input value={text[f.key] ?? ''} maxLength={200} autoComplete="off" disabled={busy}
            placeholder={t(`first.context.${f.key}Example`)} onChange={(e) => setText((p) => ({ ...p, [f.key]: e.target.value }))} />
        </label>
      ))}
      {failed > 0 && <p role="alert">{t('first.context.failed', { count: failed })}</p>}
      <div className="sn-set-actions">
        <button type="button" disabled={busy} onClick={onNext}>{t('first.skip')}</button>
        <button type="submit" className="is-primary" disabled={busy || filled.length === 0}>{busy ? t('keys.saving') : t('first.context.save')}</button>
      </div>
    </form>
  )
}
