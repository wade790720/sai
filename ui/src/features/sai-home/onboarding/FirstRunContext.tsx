import { useEffect, useState, type Dispatch, type SetStateAction } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { Checkbox } from '../../../components/Checkbox'
import { Input } from '../../../components/Input'
import { Select } from '../../../components/Select'
import { runtimeAddContext, runtimeDeleteContext, runtimeEditContext } from '../../../lib/runtimeApi'

const FIELDS = [
  { key: 'profile', category: 'PROFILE' },
  { key: 'project', category: 'PROJECT' },
  { key: 'goal', category: 'GOAL' },
  { key: 'preference', category: 'PREFERENCE' },
] as const

type ChoiceKey = 'profile' | 'project' | 'preference'
const CHOICES: Record<ChoiceKey, { options: readonly string[]; multiple: boolean }> = {
  profile: { options: ['engineer', 'designer', 'pm', 'marketer', 'sales', 'founder', 'researcher', 'teacher', 'student'], multiple: false },
  project: { options: ['work', 'venture', 'learning', 'exam', 'writing', 'creating'], multiple: true },
  preference: { options: ['short', 'conclusion', 'examples', 'plain', 'direct'], multiple: true },
}
const OTHER = 'other'

export type Pick = { ids: string[]; other: string }
export type ContextDraft = { goal: string; picks: Record<ChoiceKey, Pick> }
export const emptyContextDraft = (): ContextDraft => ({
  goal: '',
  picks: { profile: { ids: [], other: '' }, project: { ids: [], other: '' }, preference: { ids: [], other: '' } },
})

export type SavedContext = { id: string; content: string }
type Props = {
  onNext: () => void
  draft: ContextDraft
  setDraft: Dispatch<SetStateAction<ContextDraft>>
  saved: Record<string, SavedContext>
  setSaved: Dispatch<SetStateAction<Record<string, SavedContext>>>
  onBusy: (busy: boolean) => void
}

/** 個人脈絡: each question becomes one declared Personal Context line through the same API as every other write. Coming back and continuing again edits or deletes what was written, never adds it twice. */
export function FirstRunContext({ onNext, draft, setDraft, saved, setSaved, onBusy }: Props) {
  const { t } = useTranslation('saiSetup')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(0)
  useEffect(() => { onBusy(busy); return () => onBusy(false) }, [busy, onBusy])

  // The picks hold option ids, so the sentence is rebuilt in the current language.
  const sentence = (key: ChoiceKey) => {
    const { ids, other } = draft.picks[key]
    const parts = CHOICES[key].options.filter((id) => ids.includes(id)).map((id) => t(`first.context.options.${key}.${id}.fragment`))
    const typed = ids.includes(OTHER) ? withoutPrefix(other, key) : ''
    // Free text alone has no fragment grammar (no article in English), so it gets its own frame.
    const frame = key === 'profile' && !parts.length ? 'first.context.profileOtherSentence' : `first.context.${key}Sentence`
    if (typed) parts.push(typed)
    if (!parts.length) return ''
    return t(frame, { list: parts.join(t('first.context.join')) })
  }
  // People often type the whole sentence ("我是插畫家"); drop the frame's own opening so it is not said twice.
  const withoutPrefix = (text: string, key: ChoiceKey) => {
    let out = text.trim()
    const frames = key === 'profile' ? ['first.context.profileSentence', 'first.context.profileOtherSentence'] : [`first.context.${key}Sentence`]
    for (const frame of frames) {
      // Without its closing colon, so "我現在在做一個 app" matches "我現在在做：" too.
      const prefix = t(frame, { list: '' }).replace(/[\s:：,，]+$/, '')
      const rest = out.slice(prefix.length)
      // A Latin prefix must end on a word boundary: "I amateur" is not "I am" + "ateur".
      const boundary = !/[a-z]$/i.test(prefix) || !/^[a-z]/i.test(rest)
      if (prefix && boundary && out.toLowerCase().startsWith(prefix.toLowerCase())) out = rest.replace(/^[\s:：,，]+/, '')
    }
    return out
  }
  const value = (key: string) => (key === 'goal' ? draft.goal.trim() : sentence(key as ChoiceKey))
  const dirty = FIELDS.filter((f) => value(f.key) !== (saved[f.key]?.content ?? ''))
  const hasSaved = Object.keys(saved).length > 0

  const setPick = (key: ChoiceKey, change: (p: Pick) => Pick) =>
    setDraft((d) => ({ ...d, picks: { ...d.picks, [key]: change(d.picks[key]) } }))
  const choose = (key: ChoiceKey, id: string) => setPick(key, (p) => {
    const on = p.ids.includes(id)
    if (!CHOICES[key].multiple) return { ...p, ids: on ? [] : [id] }
    return { ...p, ids: on ? p.ids.filter((x) => x !== id) : [...p.ids, id] }
  })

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
      {FIELDS.map((f) => {
        if (f.key === 'goal') {
          return (
            <label key={f.key} className="sn-set-first__field">
              <span>{t('first.context.goal')}</span>
              <Input value={draft.goal} maxLength={200} autoComplete="off" disabled={busy}
                placeholder={t('first.context.goalExample')} onChange={(e) => setDraft((d) => ({ ...d, goal: e.target.value }))} />
            </label>
          )
        }
        const key = f.key
        const { options, multiple } = CHOICES[key]
        const pick = draft.picks[key]
        return (
          <fieldset key={key} className="sn-set-first__group" disabled={busy}>
            <legend>{t(`first.context.${key}`)}</legend>
            {multiple ? (
              <div className="sn-set-first__choices">
                {[...options, OTHER].map((id) => (
                  <label key={id} className="sn-set-first__choice">
                    <Checkbox checked={pick.ids.includes(id)} onChange={() => choose(key, id)} />
                    <span>{t(id === OTHER ? 'first.context.other' : `first.context.options.${key}.${id}.label`)}</span>
                  </label>
                ))}
              </div>
            ) : (
              // More than five single choices: a Select. The empty row unpicks, as a second click on a radio did.
              <Select value={pick.ids[0] ?? ''} disabled={busy} label={t(`first.context.${key}`)} placeholder="—"
                options={[{ value: '', label: '—' }, ...[...options, OTHER].map((id) => ({ value: id, label: t(id === OTHER ? 'first.context.other' : `first.context.options.${key}.${id}.label`) }))]}
                onChange={(id) => setPick(key, (p) => ({ ...p, ids: id ? [id] : [] }))} />
            )}
            {pick.ids.includes(OTHER) && (
              <Input className="sn-set-first__other" value={pick.other} maxLength={200} autoComplete="off"
                aria-label={t('first.context.otherLabel', { question: t(`first.context.${key}`) })}
                placeholder={t('first.context.otherExample')} onChange={(e) => setPick(key, (p) => ({ ...p, other: e.target.value }))} />
            )}
          </fieldset>
        )
      })}
      {failed > 0 && <p role="alert">{t('first.context.failed', { count: failed })}</p>}
      <div className="sn-set-actions">
        <Button disabled={busy} onClick={onNext}>{t('first.skip')}</Button>
        <Button type="submit" variant="primary" disabled={busy || (dirty.length === 0 && !hasSaved)}>{busy ? t('keys.saving') : t(dirty.length === 0 && hasSaved ? 'first.next' : 'first.context.save')}</Button>
      </div>
    </form>
  )
}
