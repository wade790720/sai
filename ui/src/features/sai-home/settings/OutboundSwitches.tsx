import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeAboutYou, runtimeReadNowSettings, runtimeReflexSettings, runtimeRemoveProviderKeys, runtimeSaveProviderKeys, runtimeSetPortraitEnabled, runtimeSearchStatus, runtimeSetReadNowSettings, runtimeSetReflexSettings, runtimeSetSearchPermission, runtimeSetStandingSearchConsent, type ReflexSettings, type ReflexSwitches, type SearchStatus } from '../../../lib/runtimeApi'
import { Button } from '../../../components/Button'
import { Input } from '../../../components/Input'
import { Switch } from '../../../components/Switch'
import { useToast } from '../../../components/Toast'
import { notSavedReason, useSettingsCopy } from '../../settings/settingsCopy'

/**
 * The outbound switches. Web search sets the Workspace permission (LIVING-004C):
 * a research run asks before it searches. "Search when needed" is the person's
 * standing consent (ADR-066); it needs web search on and only adds to it.
 */
export function OutboundSwitches() {
  const { t } = useTranslation('saiSetup')
  const toast = useToast()
  const copy = useSettingsCopy()
  const [search, setSearch] = useState<SearchStatus | null>(null)
  const [youtube, setYoutube] = useState<boolean | null>(null)
  const [reflex, setReflex] = useState<ReflexSettings | null>(null)
  const [portrait, setPortrait] = useState<boolean | null>(null)
  const [unread, setUnread] = useState({ search: false, youtube: false, reflex: false, portrait: false })
  const [busy, setBusy] = useState<'search' | 'auto' | 'youtube' | 'reflex' | 'portrait' | null>(null)

  useEffect(() => {
    let alive = true
    runtimeSearchStatus()
      .then((s) => { if (alive) setSearch(s) })
      .catch(() => { if (alive) setUnread((u) => ({ ...u, search: true })) })
    runtimeReadNowSettings()
      .then((s) => { if (alive) setYoutube(s.youtube_model_transcript) })
      .catch(() => { if (alive) setUnread((u) => ({ ...u, youtube: true })) })
    runtimeReflexSettings()
      .then((s) => { if (alive) setReflex(s) })
      .catch(() => { if (alive) setUnread((u) => ({ ...u, reflex: true })) })
    runtimeAboutYou()
      .then((s) => { if (alive) setPortrait(s.portrait_enabled) })
      .catch(() => { if (alive) setUnread((u) => ({ ...u, portrait: true })) })
    return () => { alive = false }
  }, [])

  const run = async (which: 'search' | 'auto' | 'youtube' | 'reflex' | 'portrait', change: () => Promise<void>) => {
    setBusy(which)
    try {
      await change()
    } catch (e) {
      const notSaved = notSavedReason(e)
      toast(notSaved ? copy(notSaved) : t('outbound.saveFailed'), 'error')
    } finally {
      setBusy(null)
    }
  }

  // `available` also needs the permission itself, so check the other three conditions.
  const blocker = search && (!search.enabled ? 'notEnabled' : !search.key_configured ? 'noKey' : !search.reading_enabled ? 'noReading' : null)
  const allowed = search?.workspace_allowed ?? false
  const searchReason = unread.search ? t('outbound.unknown') : blocker && !allowed ? t(`outbound.${blocker}`) : null
  // The server revokes the receipt when web search is turned off or its route changes,
  // and every save returns the fresh status, so this switch shows off right away.
  // A receipt that is only paused (no key, config off, reading off) stays visible and revocable.
  const standing = search?.standing_consent ?? null
  const autoOn = Boolean(standing)
  const autoReason = unread.search ? null
    : autoOn ? (standing?.active ? null : t('outbound.autoPaused'))
      : search && !search.available ? t(blocker ? `outbound.${blocker}` : 'outbound.needsSearch') : null

  return (
    <div className="sn-set-switches">
      <SwitchRow
        label={t('outbound.webSearch')}
        lead={t('outbound.webSearchLead')}
        reason={searchReason}
        on={allowed}
        disabled={!search || busy !== null || (Boolean(blocker) && !allowed)}
        onToggle={() => void run('search', async () => { setSearch(await runtimeSetSearchPermission(!allowed)) })}
      />
      {search && <SearchKeyRow configured={search.key_configured} onChanged={async () => setSearch(await runtimeSearchStatus())} />}
      <SwitchRow
        label={t('outbound.auto')}
        lead={t('outbound.autoLead')}
        reason={autoReason}
        on={autoOn}
        disabled={!search || busy !== null || (!search.available && !autoOn)}
        onToggle={() => void run('auto', async () => { setSearch(await runtimeSetStandingSearchConsent(!autoOn)) })}
      />
      <SwitchRow
        label={t('outbound.yt')}
        lead={t('outbound.ytLead')}
        reason={unread.youtube ? t('outbound.unknown') : null}
        on={youtube ?? false}
        disabled={youtube === null || busy !== null}
        onToggle={() => void run('youtube', async () => { setYoutube((await runtimeSetReadNowSettings(!youtube)).youtube_model_transcript) })}
      />
      {/* ADR-120: on by default; off stops the model calls and keeps the article out of every chat. */}
      <SwitchRow
        label={t('outbound.portrait')}
        lead={t('outbound.portraitLead')}
        reason={unread.portrait ? t('outbound.unknown') : null}
        on={portrait ?? false}
        disabled={portrait === null || busy !== null}
        onToggle={() => void run('portrait', async () => { setPortrait((await runtimeSetPortraitEnabled(!portrait)).portrait_enabled) })}
      />
      {/* ADR-073 / ADR-121: each off by default; turning one off always works, even without a key. The 區域 name suggestions had no screen left, so their switch is gone. */}
      {(['jev_shadow', 'jev_evidence_formal', 'jev_domain_shadow'] as (keyof ReflexSwitches)[]).map((name) => (
        <SwitchRow
          key={name}
          label={t(`outbound.reflex_${name}`)}
          lead={t(`outbound.reflex_${name}Lead`)}
          reason={unread.reflex ? t('outbound.unknown') : reflex && !reflex.key_configured ? t('outbound.reflexNoKey')
            : name === 'jev_evidence_formal' && reflex && !reflex.jev_shadow ? t('outbound.reflexFormalNeedsShadow') : null}
          on={reflex?.[name] ?? false}
          // Formal evidence sends the same text as the shadow, so it needs the shadow switch on.
          disabled={!reflex || busy !== null || (!reflex[name] && (!reflex.key_configured
            || (name === 'jev_evidence_formal' && !reflex.jev_shadow)))}
          onToggle={() => void run('reflex', async () => { setReflex(await runtimeSetReflexSettings({ [name]: !reflex?.[name] })) })}
        />
      ))}
    </div>
  )
}

function SwitchRow({ label, lead, reason, on, disabled, onToggle }: {
  label: string; lead: string; reason: string | null; on: boolean; disabled: boolean; onToggle: () => void
}) {
  return (
    <div className="sn-set-row">
      <div>
        <b>{label}</b>
        <span>{lead}</span>
        {reason && <span className="sn-set-reason">{reason}</span>}
      </div>
      <Switch checked={on} label={label} disabled={disabled} onChange={onToggle} />
    </div>
  )
}

/**
 * The Tavily key, through the same runtime path as the model keys: the value goes
 * only to `.env.local` on this computer. The page learns only whether a key is set.
 */
function SearchKeyRow({ configured, onChanged }: { configured: boolean; onChanged: () => Promise<void> }) {
  const { t } = useTranslation('saiSetup')
  const toast = useToast()
  const [editing, setEditing] = useState(false)
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)

  const apply = async (change: () => Promise<string>) => {
    setBusy(true)
    try {
      toast(await change())
      setValue('')
      setEditing(false)
      await onChanged()
    } catch {
      toast(t('keys.saveFailed'), 'error')
    } finally {
      setBusy(false)
    }
  }
  const save = () => apply(async () => {
    const res = await runtimeSaveProviderKeys({ tavily: value.trim() })
    return t(res.written.includes('tavily') ? 'keys.saved' : 'keys.saveFailed')
  })
  const remove = () => apply(async () => {
    await runtimeRemoveProviderKeys(['tavily'])
    // A key from the system environment survives; say so instead of claiming it is gone.
    const still = (await runtimeSearchStatus()).key_configured
    return t(still ? 'outbound.searchKeyStillSet' : 'outbound.searchKeyRemoved')
  })

  return (
    <div className="sn-set-key">
      {configured && !editing ? (
        <span className="sn-set-key__form">
          <span className="sn-set-key__mask">{t('outbound.searchKey')} <span aria-hidden>••••••••</span></span>
          <Button disabled={busy} onClick={() => setEditing(true)} aria-label={t('outbound.searchKeyEdit')}>{t('keys.replace')}</Button>
          <Button disabled={busy} onClick={() => void remove()} aria-label={t('outbound.searchKeyRemoveLabel')}>{t('outbound.searchKeyRemove')}</Button>
        </span>
      ) : (
        <form className="sn-set-key__form" onSubmit={(e) => { e.preventDefault(); if (value.trim()) void save() }}>
          <Input variant="password" autoComplete="off" spellCheck={false} value={value} onChange={(e) => setValue(e.target.value)} placeholder={t('outbound.searchKeyPlaceholder')} aria-label={t('outbound.searchKeyPlaceholder')} />
          {configured && <Button onClick={() => { setValue(''); setEditing(false) }}>{t('keys.cancel')}</Button>}
          <Button type="submit" variant="primary" disabled={busy || !value.trim()}>{busy ? t('keys.saving') : t('keys.save')}</Button>
        </form>
      )}
      {!configured && <span className="sn-set-reason">{t('outbound.searchKeyNone')}</span>}
    </div>
  )
}
