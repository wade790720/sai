import { useEffect, useState, type Dispatch, type SetStateAction } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeAddContext, runtimeDeleteContext, runtimeEditContext } from '../../../lib/runtimeApi'

const FIELDS = [
  { key: 'profile', category: 'PROFILE' },
  { key: 'project', category: 'PROJECT' },
  { key: 'goal', category: 'GOAL' },
  { key: 'preference', category: 'PREFERENCE' },
] as const

export type SavedContext = { id: string; content: string }
type Props = {
  onNext: () => void
  text: Record<string, string>
  setText: Dispatch<SetStateAction<Record<string, string>>>
  saved: Record<string, SavedContext>
  setSaved: Dispatch<SetStateAction<Record<string, SavedContext>>>
  onBusy: (busy: boolean) => void
}

/** 個人脈絡: each line becomes declared Personal Context through the same API as every other write. Coming back and continuing again edits or deletes what was written, never adds it twice. */
export function FirstRunContext({ onNext, text, setText, saved, setSaved, onBusy }: Props) {
  const { t } = useTranslation('saiSetup')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(0)
  useEffect(() => { onBusy(busy); return () => onBusy(false) }, [busy, onBusy])
  const value = (key: string) => (text[key] ?? '').trim()
  const dirty = FIELDS.filter((f) => value(f.key) !== (saved[f.key]?.content ?? ''))
  const hasSaved = Object.keys(saved).length > 0

  const save = async () => {
    setBusy(true)
    const next = { ...saved }
    let bad = 0
    for (const f of dirty) {
      const content = value(f.key)
      try {
        if (!content) {
          await runtimeDeleteContext(saved[f.key].id)
          delete next[f.key]
        } else if (saved[f.key]) {
          const item = await runtimeEditContext(saved[f.key].id, content, content.slice(0, 40))
          next[f.key] = { id: item.id, content }
        } else {
          const item = await runtimeAddContext(f.category, content.slice(0, 40), content)
          next[f.key] = { id: item.id, content }
        }
      } catch {
        bad += 1 // the line stays dirty, so a retry repeats only this one
      }
    }
    setSaved(next)
    setBusy(false)
    setFailed(bad)
    if (bad === 0) onNext()
  }

  return (
    <form onSubmit={(e) => { e.preventDefault(); if (busy) return; if (dirty.length) void save(); else if (hasSaved) onNext() }}>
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
        <button type="submit" className="is-primary" disabled={busy || (dirty.length === 0 && !hasSaved)}>{busy ? t('keys.saving') : t(dirty.length === 0 && hasSaved ? 'first.next' : 'first.context.save')}</button>
      </div>
    </form>
  )
}
