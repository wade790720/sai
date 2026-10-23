import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeReadNowSettings, runtimeSearchStatus, runtimeSetReadNowSettings, runtimeSetSearchPermission, type SearchStatus } from '../../../lib/runtimeApi'
import { useToast } from '../shell/Toast'

/**
 * The two outbound switches. Web search only sets the Workspace permission
 * (LIVING-004C): it is OFF by default and every research run still asks.
 */
export function OutboundSwitches() {
  const { t } = useTranslation('saiSetup')
  const toast = useToast()
  const [search, setSearch] = useState<SearchStatus | null>(null)
  const [youtube, setYoutube] = useState<boolean | null>(null)
  const [unread, setUnread] = useState({ search: false, youtube: false })
  const [busy, setBusy] = useState<'search' | 'youtube' | null>(null)

  useEffect(() => {
    let alive = true
    runtimeSearchStatus()
      .then((s) => { if (alive) setSearch(s) })
      .catch(() => { if (alive) setUnread((u) => ({ ...u, search: true })) })
    runtimeReadNowSettings()
      .then((s) => { if (alive) setYoutube(s.youtube_model_transcript) })
      .catch(() => { if (alive) setUnread((u) => ({ ...u, youtube: true })) })
    return () => { alive = false }
  }, [])

  const run = async (which: 'search' | 'youtube', change: () => Promise<void>) => {
    setBusy(which)
    try {
      await change()
    } catch {
      toast(t('outbound.saveFailed'))
    } finally {
      setBusy(null)
    }
  }

  // `available` also needs the permission itself, so check the other three conditions.
  const blocker = search && (!search.enabled ? 'notEnabled' : !search.key_configured ? 'noKey' : !search.reading_enabled ? 'noReading' : null)
  const allowed = search?.workspace_allowed ?? false
  const searchReason = unread.search ? t('outbound.unknown') : blocker && !allowed ? t(`outbound.${blocker}`) : null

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
      <SwitchRow
        label={t('outbound.yt')}
        lead={t('outbound.ytLead')}
        reason={unread.youtube ? t('outbound.unknown') : null}
        on={youtube ?? false}
        disabled={youtube === null || busy !== null}
        onToggle={() => void run('youtube', async () => { setYoutube((await runtimeSetReadNowSettings(!youtube)).youtube_model_transcript) })}
      />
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
      <button type="button" role="switch" aria-checked={on} aria-label={label} className={`sn-set-switch${on ? ' is-on' : ''}`} disabled={disabled} onClick={onToggle}>
        <i aria-hidden />
      </button>
    </div>
  )
}
