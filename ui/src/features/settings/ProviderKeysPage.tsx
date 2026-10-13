import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { LanguageSwitcher } from '../../i18n/LanguageSwitcher'
import {
  runtimeReadNowSettings,
  runtimeSearchStatus,
  runtimeSetReadNowSettings,
  runtimeSetSearchPermission,
  type SearchStatus,
} from '../../lib/runtimeApi'
import { ProviderControl } from './ProviderControl'
import { RuntimeControl } from './RuntimeControl'
import { SaiSurfaceShell } from '../../components/SaiSurfaceShell'
import { useSettingsCopy } from './settingsCopy'
import './settings.css'
import './premium-settings.css'

type SettingsSection = 'general' | 'engines' | 'runtime'

const sections = [
  { id: 'general', label: 'settings.general' },
  { id: 'engines', label: 'settings.engines' },
  { id: 'runtime', label: 'settings.runtime' },
] as const

function selectedSection(value: string | null): SettingsSection {
  return sections.find((section) => section.id === value)?.id ?? 'general'
}

/**
 * RUNTIME-SETTINGS-003: the Read-Now YouTube auto-transcript toggle. It only
 * decides whether a video with no transcript may be transcribed by a model;
 * which links are read at all, credentials and routes are untouched.
 */
function YoutubeTranscriptSetting() {
  const { t } = useTranslation('common')
  const copy = useSettingsCopy()
  const [on, setOn] = useState<boolean | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    runtimeReadNowSettings()
      .then((s) => setOn(s.youtube_model_transcript))
      .catch(() => setErr(t('settings.youtubeTranscript.unavailable')))
  }, [t])

  const toggle = async () => {
    if (on === null) return
    setBusy(true)
    setErr(null)
    setSaved(false)
    try {
      setOn((await runtimeSetReadNowSettings(!on)).youtube_model_transcript)
      setSaved(true)
    } catch {
      setErr(t('settings.youtubeTranscript.saveFailed'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="sai-settings__language" aria-labelledby="sai-settings-youtube-title">
      <div>
        <h2 id="sai-settings-youtube-title">{t('settings.youtubeTranscript.title')}</h2>
        <p>{t('settings.youtubeTranscript.hint')}</p>
        <p>{on === null ? copy('狀態未知，尚未讀取設定。') : t(on === false ? 'settings.youtubeTranscript.offDetail' : 'settings.youtubeTranscript.onDetail')}</p>
        <p className="sai-settings__consequence">{copy('若啟用，缺少字幕的影片可能交由模型轉錄，傳送影片內容並產生 API 費用。')}</p>
        <p role="status" className="sai-settings__feedback">{busy ? copy('儲存中…') : saved && !err ? copy('已儲存') : ''}</p>
        {err && <p role="alert">{err} {copy('確認 Runtime 連線後重試，尚未確認的變更不會顯示為已儲存。')}</p>}
      </div>
      {on === null ? <button className="sai-settings__retry" onClick={() => { setErr(null); void runtimeReadNowSettings().then(s => setOn(s.youtube_model_transcript)).catch(() => setErr(t('settings.youtubeTranscript.unavailable'))) }}>{copy('重新讀取')}</button> :
      <button
        type="button"
        className={`sai-engine-switch ${on ? 'is-on' : 'is-off'}`}
        role="switch"
        aria-checked={Boolean(on)}
        aria-labelledby="sai-settings-youtube-title"
        aria-busy={busy}
        disabled={busy || on === null}
        onClick={() => void toggle()}
      >
        <span className="sai-engine-switch__track" aria-hidden>
          <span className="sai-engine-switch__thumb" />
        </span>
        <span className="sai-engine-switch__label">
          {on === null ? '…' : t(on ? 'settings.youtubeTranscript.on' : 'settings.youtubeTranscript.off')}
        </span>
      </button>}
    </section>
  )
}

/**
 * LIVING-004C: may this Workspace use web search at all? Permission only —
 * each research run still needs its own explicit choice, and the key stays on
 * the server. The switch never shows or accepts a credential.
 */
function WebSearchSetting() {
  const { t } = useTranslation('common')
  const copy = useSettingsCopy()
  const [st, setSt] = useState<SearchStatus | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    runtimeSearchStatus()
      .then(setSt)
      .catch(() => setErr(t('settings.webSearch.unavailable')))
  }, [t])

  const toggle = async () => {
    if (!st) return
    setBusy(true)
    setErr(null)
    setSaved(false)
    try {
      setSt(await runtimeSetSearchPermission(!st.workspace_allowed))
      setSaved(true)
    } catch {
      setErr(t('settings.webSearch.saveFailed'))
    } finally {
      setBusy(false)
    }
  }

  const on = st?.workspace_allowed ?? null
  const unit = st ? t(`settings.webSearch.unit.${st.budget_unit}`, { defaultValue: st.budget_unit }) : ''
  const blockers = st
    ? [
        !st.enabled && t('settings.webSearch.notEnabled'),
        !st.key_configured && t('settings.webSearch.noKey', { keyEnv: st.key_env }),
        !st.reading_enabled && t('settings.webSearch.noReading'),
      ].filter(Boolean)
    : []
  return (
    <section className="sai-settings__language" aria-labelledby="sai-settings-websearch-title">
      <div>
        <h2 id="sai-settings-websearch-title">{t('settings.webSearch.title')}</h2>
        <p>{t('settings.webSearch.hint')}</p>
        {st && (
          <p>
            {t('settings.webSearch.terms', {
              provider: t(`settings.webSearch.providerName.${st.provider}`, { defaultValue: st.provider }),
              n: st.max_searches_per_run,
              budget: +st.monthly_budget.toFixed(3),
              spent: +st.spent_this_month.toFixed(3),
              unit,
            })}
          </p>
        )}
        {st?.provider === 'tavily' && <p>{t('settings.webSearch.retentionTavily')}</p>}
        <p className="sai-settings__consequence">{copy('允許權限不會立即搜尋；每次研究仍需明確選擇。')}</p>
        {on === null && <p>{copy('狀態未知，尚未讀取設定。')}</p>}
        {!!blockers.length && <details><summary>{copy('目前可用性')}</summary>{blockers.map((b) => <p key={String(b)}>{b}</p>)}</details>}
        <p role="status" className="sai-settings__feedback">{busy ? copy('儲存中…') : saved && !err ? copy('已儲存') : ''}</p>
        {err && <p role="alert">{err} {copy('確認 Runtime 連線後重試，尚未確認的變更不會顯示為已儲存。')}</p>}
      </div>
      {on === null ? <button className="sai-settings__retry" onClick={() => { setErr(null); void runtimeSearchStatus().then(setSt).catch(() => setErr(t('settings.webSearch.unavailable'))) }}>{copy('重新讀取')}</button> :
      <button
        type="button"
        className={`sai-engine-switch ${on ? 'is-on' : 'is-off'}`}
        role="switch"
        aria-checked={Boolean(on)}
        aria-labelledby="sai-settings-websearch-title"
        aria-busy={busy}
        disabled={busy || on === null}
        onClick={() => void toggle()}
      >
        <span className="sai-engine-switch__track" aria-hidden>
          <span className="sai-engine-switch__thumb" />
        </span>
        <span className="sai-engine-switch__label">
          {on === null ? '…' : t(on ? 'settings.webSearch.on' : 'settings.webSearch.off')}
        </span>
      </button>}
    </section>
  )
}

/** Local settings navigation; provider keys remain inside their engine drawer. */
export function ProviderKeysPage() {
  const { t } = useTranslation('common')
  const [params] = useSearchParams()
  const [epoch, setEpoch] = useState(0)
  const active = selectedSection(params.get('section'))
  const activeSection = sections.find((section) => section.id === active) ?? sections[0]

  return (
    <SaiSurfaceShell active="settings"><div className={`sai-settings sai-settings--premium sai-surface-layout${params.get('layout') === 'sidebar' ? ' is-sidebar' : ''}`}>
      <aside className="sai-settings__sidebar" aria-label={t('settings.title')}>
        <nav className="sai-settings__nav" aria-label={t('settings.categories')}>
          {sections.map((section) => (
            <Link
              key={section.id}
              to={`/settings?section=${section.id}`}
              className={`sai-settings__nav-link${active === section.id ? ' is-active' : ''}`}
              aria-current={active === section.id ? 'page' : undefined}
            >
              {t(section.label)}
            </Link>
          ))}
        </nav>
      </aside>

      <main className="sai-settings__main" id="sai-product-surface-content" tabIndex={-1}>
        <div className="sai-settings__content">
          <header className="sai-settings__header">
            <h1>{t(activeSection.label)}</h1>
            <p className="sai-settings__lead">{t(`settings.${active}Lead`)}</p>
          </header>

          {active === 'general' && (
            <section className="sai-settings__language" aria-labelledby="sai-settings-language-title">
              <div>
                <h2 id="sai-settings-language-title">{t('app.language')}</h2>
                <p>{t('settings.languageHint')}</p>
              </div>
              <LanguageSwitcher />
            </section>
          )}
          {active === 'general' && <YoutubeTranscriptSetting />}
          {active === 'general' && <WebSearchSetting />}

          {active === 'engines' && <ProviderControl refreshToken={epoch} />}
          {active === 'runtime' && (
            <RuntimeControl onUp={() => setEpoch((value) => value + 1)} />
          )}
        </div>
      </main>
    </div></SaiSurfaceShell>
  )
}
