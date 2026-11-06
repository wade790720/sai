import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import {
  runtimeProviderCheck,
  runtimeProviderModels,
  runtimeProviderSettings,
  runtimeProviders,
  runtimeSaveProviderKeys,
  type ControlCenter,
  type ProviderCard,
  type ProviderModelCatalog,
  type ReportedUsage,
  type RouteCheck,
  type RouteState,
  type TrackedUsage,
} from '../../lib/runtimeApi'
import { useDialogFocus } from './useDialogFocus'
import { useSettingsCopy } from './settingsCopy'
import { hasAuthoritativeQuota } from './calmUx'
import { ModelPicker, describeModel } from './ModelPicker'
import { LOGIN_TEXT, checkReport, clockHm, formatTokens, humanStatus, reasonWord, routeSentence, statusTone } from './statusLanguage'
import { CAPABILITY_LABEL, chainModelStatus, expiringSoon, localToday } from './modelChain'
import { connectionErrorMessage } from '../../lib/runtimeConnection'
import { Select } from '../../components/Listbox'
import { SubscriptionLogin } from './SubscriptionLogin'
import { ChainOrder } from './ChainOrder'
import './settings.css'

type KeyId = 'openai' | 'anthropic' | 'kimi' | 'groq' | 'qwen' | 'nvidia' | 'cerebras'

function asKeyPayload(id: string, value: string): Partial<Record<KeyId, string>> {
  return { [id as KeyId]: value }
}

function softError(err: unknown): string {
  const msg = err instanceof Error ? err.message : String(err)
  if (/failed to fetch|networkerror|load failed|network request failed/i.test(msg)) {
    return connectionErrorMessage()
  }
  return msg || '操作失敗'
}

/**
 * Calm AI Engines surface (RUNTIME-SETTINGS-002.1).
 * Keeps RUNTIME-SETTINGS-002 backend; hides router/debug noise by default.
 */

type DrawerMode =
  | { kind: 'engine'; card: ProviderCard }
  | { kind: 'add' }
  | null

/** Today: 14:02. Another day: 10/31 14:02. */
function whenShort(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const today = new Date().toDateString() === d.toDateString()
  return today ? clockHm(iso) : `${d.getMonth() + 1}/${d.getDate()} ${clockHm(iso)}`
}

/** The newest stored success of any route. It survives a runtime restart; `view.active` does not. */
function latestSuccess(cards: ProviderCard[]): { card: ProviderCard; model: string; at: string } | null {
  let best: { card: ProviderCard; model: string; at: string } | null = null
  for (const card of cards) {
    for (const r of [card.route, ...card.other_routes]) {
      if (r?.last_success_at && (!best || Date.parse(r.last_success_at) > Date.parse(best.at))) {
        best = { card, model: r.model, at: r.last_success_at }
      }
    }
  }
  return best
}

/**
 * One card per provider (UIUX-FIX-SETTINGS-001): key, model, health and the
 * switch together. `renderKey` draws the key form inside a card.
 */
export function ProviderControl({
  refreshToken = 0,
  lead,
  renderKey,
}: {
  refreshToken?: number
  lead?: ReactNode
  renderKey?: (card: ProviderCard, reload: () => Promise<void>) => ReactNode
}) {
  const copy = useSettingsCopy()
  const [view, setView] = useState<ControlCenter | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [drawer, setDrawer] = useState<DrawerMode>(null)
  const closeDrawer = useCallback(() => setDrawer(null), [])
  useDialogFocus(!!drawer, closeDrawer)

  const load = useCallback(async () => {
    try {
      setView(await runtimeProviders())
      setError(null)
    } catch (err) {
      setError(softError(err))
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load, refreshToken])

  // Subscription first, then cloud, then local; the local card keeps its own left border.
  const cards = useMemo(
    () => [
      ...(view?.providers || []).filter((p) => p.kind === 'subscription'),
      ...(view?.providers || []).filter((p) => p.kind === 'cloud' && p.id !== 'mock'),
      ...(view?.providers || []).filter((p) => p.kind === 'local'),
    ],
    [view],
  )

  const head = (
    <>
      <div className="sai-engines__section-head">
        <h2 id="sai-engines-title">{copy('模型供應商')}</h2>
        {view && (
          <button type="button" className="sai-engines__add" onClick={() => setDrawer({ kind: 'add' })}>
            {copy('＋ 新增供應商')}
          </button>
        )}
      </div>
      {lead && <p>{lead}</p>}
    </>
  )

  if (error && !view) {
    return (
      <section className="sai-engines" aria-labelledby="sai-engines-title">
        {head}
        <div className="sai-engines__inline-err" role="alert">
          <span>{copy("暫時無法取得引擎狀態")}</span>
          <button type="button" onClick={() => void load()}>
            {copy("重試")}
          </button>
        </div>
      </section>
    )
  }

  if (!view) {
    return (
      <section className="sai-engines" aria-labelledby="sai-engines-title">
        {head}
        <p role="status" className="sai-engines__muted">{copy("讀取中…")}</p>
      </section>
    )
  }

  // S-5: `active` is cleared on each runtime restart; fall back to the stored success, then to the next route.
  const stored = latestSuccess(view.providers)
  const last = view.active
    ? { card: view.providers.find((p) => p.id === view.active!.provider), provider: view.active.provider, model: view.active.model, at: view.active.at }
    : stored && { card: stored.card, provider: stored.card.id, model: stored.model, at: stored.at }
  const nextCard = view.next_route ? view.providers.find((p) => p.id === view.next_route!.provider) : null
  const expiring = expiringSoon(view.providers, localToday())

  return (
    <section className="sai-engines" aria-labelledby="sai-engines-title">
      {head}
      {error && (
        <div className="sai-engines__inline-err" role="alert">
          <span>{copy("暫時無法取得引擎狀態")}</span>
          <button type="button" onClick={() => void load()}>
            {copy("重試")}
          </button>
        </div>
      )}

      <div className="sai-engines__now">
        {last ? (
          <p className="sai-engines__now-line">
            <span className="sai-engines__label">{copy('最近一次成功')}</span>
            <strong>{last.card ? (last.card.kind === 'local' ? copy('本機模型') : last.card.label) : last.provider}</strong>
            <code title={last.model}>{last.model}</code>
            <span className="sai-engines__muted">{whenShort(last.at)}</span>
          </p>
        ) : view.next_route ? (
          <p className="sai-engines__now-line">
            <span className="sai-engines__label">{copy('下一次會先用')}</span>
            <strong>{nextCard ? (nextCard.kind === 'local' ? copy('本機模型') : nextCard.label) : view.next_route.provider}</strong>
            <code title={view.next_route.model}>{view.next_route.model}</code>
          </p>
        ) : (
          <p className="sai-engines__muted">{copy('還沒有可用的模型供應商。先在下面的卡片加入一把金鑰。')}</p>
        )}
      </div>

      <ChainOrder view={view} onView={setView} />

      {/* MODEL-CHAIN-001 §7: any free quota that ends within 7 days. */}
      {expiring.length > 0 && (
        <div className="sai-engines__expiry" role="status">
          <p className="sai-engines__label">{copy('免費額度到期提醒')}</p>
          <ul>
            {expiring.map((r) => (
              <li key={`${r.provider}:${r.model}`}>
                {r.provider} · <code>{r.model}</code> · {copy('到期')} {r.expiration.replace(/-/g, '/')}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="sai-engines__grid">
        {cards.map((card) => (
          <EngineCard
            key={card.id}
            card={card}
            local={card.kind === 'local'}
            active={view.active?.provider === card.id}
            keySlot={renderKey?.(card, load)}
            onView={setView}
            onOpen={() => setDrawer({ kind: 'engine', card })}
            onToggle={async (enabled) => {
              setView(await runtimeProviderSettings(card.id, { enabled }))
            }}
          />
        ))}
      </div>

      <details className="sai-engines__advanced-root">
        <summary>{copy("進階 · 模型路由診斷")}</summary>
        <RouterDiagnostics view={view} />
      </details>

      {drawer?.kind === 'engine' && (
        <EngineDrawer
          card={view.providers.find((p) => p.id === drawer.card.id) || drawer.card}
          onClose={() => setDrawer(null)}
          onView={(v) => {
            setView(v)
            const next = v.providers.find((p) => p.id === drawer.card.id)
            if (next) setDrawer({ kind: 'engine', card: next })
          }}
        />
      )}

      {drawer?.kind === 'add' && (
        <AddEngineDrawer
          providers={view.providers}
          onClose={() => setDrawer(null)}
          onDone={async () => {
            await load()
            setDrawer(null)
          }}
        />
      )}
    </section>
  )
}

/** A subscription that is not signed in says so, instead of "no key". */
function cardStatus(card: ProviderCard): string {
  return card.login && card.login.state !== 'SIGNED_IN'
    ? LOGIN_TEXT[card.login.state]
    : humanStatus(card.health, card.route, card.configured)
}

function EngineCard({
  card,
  active,
  local,
  keySlot,
  onView,
  onOpen,
  onToggle,
}: {
  card: ProviderCard
  active?: boolean
  local?: boolean
  keySlot?: ReactNode
  onView: (view: ControlCenter) => void
  onOpen: () => void
  /** Persist enable/disable via existing POST …/settings. Must throw on failure. */
  onToggle: (enabled: boolean) => Promise<void>
}) {
  const copy = useSettingsCopy()
  const [busy, setBusy] = useState(false)
  const [enabled, setEnabled] = useState(card.enabled)
  const [saved, setSaved] = useState(false)
  const [toggleErr, setToggleErr] = useState<string | null>(null)
  const tone = statusTone(card.health, card.route, card.configured)
  const status = cardStatus(card)
  const forcedBy = card.enabled_forced_by
  const modelText = card.chain_next
    ? `${card.chain_next.model}（${copy('鏈')} ${card.chain_next.position}/${card.chain_next.length}）`
    : card.model
  const trackedPct =
    card.usage_tracked && card.usage_tracked.total > 0
      ? card.usage_tracked.percent_remaining
      : null

  useEffect(() => {
    setEnabled(card.enabled)
  }, [card.enabled, card.id])

  async function handleToggle() {
    if (busy) return
    const previous = enabled
    const next = !previous
    setBusy(true)
    setToggleErr(null)
    setSaved(false)
    setEnabled(next)
    try {
      await onToggle(next)
      setSaved(true)
    } catch (e) {
      setEnabled(previous)
      setToggleErr(softError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <article
      className={`sai-engine-card ${local ? 'is-local' : ''} ${active ? 'is-active' : ''} ${
        enabled ? '' : 'is-off'
      }`}
    >
      <button type="button" className="sai-engine-card__main" onClick={onOpen}>
        <span className={`sai-engines__dot is-${tone}`} aria-hidden />
        <span className="sai-engine-card__name">
          {local ? copy('本機模型') : card.label}
        </span>
        {/* S-4: the full name wraps; the title repeats it for a hover. */}
        <span className="sai-engine-card__model" title={modelText}>{modelText}</span>
        <span className={`sai-engines__pill is-${tone}`}>{copy(status)}</span>
        {card.route?.last_checked_at && (
          <span className="sai-engine-card__checked">{routeSentence(card.route, copy)}</span>
        )}
        {trackedPct != null && (
          <span className="sai-engine-card__quota">
            {card.usage_tracked!.exhausted ? copy('額度已用完') : `${trackedPct}% ${copy('剩餘')}`}
          </span>
        )}
      </button>
      {(keySlot || card.login) && (
        <div className="sai-engine-card__key">
          {keySlot ?? <SubscriptionLogin card={card} onView={onView} />}
        </div>
      )}
      <div className="sai-engine-card__foot">
        <button
          type="button"
          className={`sai-engine-switch ${enabled ? 'is-on' : 'is-off'}`}
          role="switch"
          aria-checked={enabled} aria-busy={busy}
          aria-label={`${local ? copy('本機模型') : card.label} ${enabled ? copy('啟用') : copy('停用')}`}
          disabled={busy || !!forcedBy}
          onClick={(e) => {
            e.stopPropagation()
            void handleToggle()
          }}
        >
          <span className="sai-engine-switch__track" aria-hidden>
            <span className="sai-engine-switch__thumb" />
          </span>
          <span className="sai-engine-switch__label">{busy ? copy('儲存中…') : copy(enabled ? '啟用' : '停用')}</span>
        </button>
        {forcedBy && <p className="sai-settings__feedback">{copy(`由 .env.local 的 ${forcedBy} 控制`)}</p>}
        <p role="status" className="sai-settings__feedback">{saved && !toggleErr && !busy ? copy('已儲存') : ''}</p>
        {toggleErr && <p role="alert" className="sai-engine-card__err">{copy(toggleErr)} {copy('請先檢查執行環境的程序與連線，再試一次。')}</p>}
      </div>
    </article>
  )
}

function EngineDrawer({
  card,
  onClose,
  onView,
}: {
  card: ProviderCard
  onClose: () => void
  onView: (v: ControlCenter & { check?: RouteCheck | null }) => void
}) {
  const copy = useSettingsCopy()
  const [model, setModel] = useState(card.model)
  // RUNTIME-SETTINGS-GROQ-001: list what the provider serves NOW, not a
  // config list that goes stale when a model is retired.
  const [catalog, setCatalog] = useState<ProviderModelCatalog | null>(null)
  useEffect(() => {
    let alive = true
    if (card.configured) {
      runtimeProviderModels(card.id)
        .then((c) => alive && setCatalog(c))
        .catch(() => undefined)
    }
    return () => {
      alive = false
    }
  }, [card.id, card.configured])
  const listed = catalog?.models ?? card.known_models
  const live = catalog?.source === 'live'
  const [keyDraft, setKeyDraft] = useState('')
  const [busy, setBusy] = useState<'save' | 'test' | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [check, setCheck] = useState<RouteCheck | null>(null)
  const [advanced, setAdvanced] = useState(false)
  const [quotaOpen, setQuotaOpen] = useState(false)
  const subscription = card.kind === 'subscription'

  useEffect(() => {
    setModel(card.model)
    setKeyDraft('')
    setMsg(null)
    setErr(null)
    setCheck(null)
    setQuotaOpen(false)
  }, [card.id, card.model])

  const named = model.trim() || card.model
  const known =
    [card.route, ...card.other_routes].find((r): r is RouteState => !!r && r.model === named) ?? null
  const viewingCurrent = named === card.model
  const shownHealth = known?.health ?? (viewingCurrent ? card.health : 'UNKNOWN')
  const tone = statusTone(shownHealth, known, card.configured)
  const status =
    card.login && card.login.state !== 'SIGNED_IN' ? LOGIN_TEXT[card.login.state] : humanStatus(shownHealth, known, card.configured)
  const observedForModel = card.usage_observed
    .filter((u) => u.model === (model.trim() || card.model))
    .reduce((n, u) => n + u.input_tokens + u.output_tokens, 0)

  async function save() {
    setBusy('save')
    setErr(null)
    setMsg(null)
    try {
      if (keyDraft.trim() && card.credential) {
        await runtimeSaveProviderKeys(asKeyPayload(card.id, keyDraft.trim()))
        setKeyDraft('')
      }
      if (model.trim() !== card.model && (model.trim() || subscription)) {
        const res = await runtimeProviderSettings(card.id, { model: model.trim() })
        onView(res)
        setCheck(res.check)
        if (res.check && !res.check.ok) setMsg(null)
        else setMsg(copy('已儲存'))
      } else {
        onView(await runtimeProviders())
        setMsg(copy('已儲存'))
      }
    } catch (e) {
      setErr(softError(e))
    } finally {
      setBusy(null)
    }
  }

  async function test() {
    setBusy('test')
    setErr(null)
    try {
      const res = await runtimeProviderCheck(card.id, model.trim() || undefined)
      onView(res)
      setCheck(res.check)
      setMsg(null)
    } catch (e) {
      setErr(softError(e))
    } finally {
      setBusy(null)
    }
  }

  async function saveQuota(draft: {
    label: string
    total: string
    baseline_used: string
    expiration: string
  }) {
    setBusy('save')
    setErr(null)
    try {
      const res = await runtimeProviderSettings(card.id, {
        model: model.trim() || card.model,
        quota: {
          label: draft.label.trim() || '免費額度',
          total: Number(draft.total.replace(/,/g, '')),
          baseline_used: Number(draft.baseline_used.replace(/,/g, '')),
          expiration: draft.expiration.trim() || null,
          // MODEL-CHAIN-001: a free quota with an end date is a one-time allocation.
          window: draft.expiration.trim() ? 'allocation' : null,
        },
      })
      onView(res)
      setQuotaOpen(false)
      setMsg(copy('追蹤額度已儲存'))
    } catch (e) {
      setErr(softError(e))
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="sai-drawer-backdrop" onClick={onClose} role="presentation">
      <aside
        className="sai-drawer"
        role="dialog" aria-modal="true" tabIndex={-1}
        aria-label={`${card.label} ${copy('設定')}`}
        onClick={(e) => e.stopPropagation()}
      >
        <header className="sai-drawer__head">
          <div>
            <h2>{card.kind === 'local' ? copy('本機模型') : card.label}</h2>
          </div>
          <button type="button" className="sai-drawer__close" onClick={onClose} aria-label={copy("關閉")}>
            ×
          </button>
        </header>

        <div className="sai-drawer__body">
          <div className="sai-drawer__row">
            <span>{copy("狀態")}</span>
            <span className={`sai-engines__pill is-${tone}`}>{copy(status)}</span>
          </div>
          {known?.last_checked_at && (
            <p className="sai-drawer__hint">{routeSentence(known, copy)}</p>
          )}

          <label className="sai-drawer__field">
            <span>{copy("模型")}</span>
            <ModelPicker
              value={model}
              onChange={setModel}
              label={`${card.label} ${copy('模型')}`}
              models={[
                // A subscription CLI picks its own model when none is named; that choice comes first.
                ...(subscription ? [''] : []),
                ...Array.from(new Set([...listed, card.model, model].filter(Boolean))),
              ].map((m) => ({
                ...describeModel(
                  m,
                  [card.route, ...card.other_routes].filter((r): r is RouteState => !!r),
                  card.usage_tracked_models,
                  live && !listed.includes(m),
                ),
                ...(m === '' ? { name: 'Codex 預設' } : {}),
              }))}
            />
            {live && (
              <small className="sai-drawer__hint">
                {`${card.label} ${copy('目前提供')} ${listed.length} ${copy('個對話模型')}`}
              </small>
            )}
            {!live && catalog?.error && !subscription && (
              <small className="sai-drawer__hint">{copy("無法取得即時清單，顯示預設清單")}</small>
            )}
            {live && catalog?.current_listed === false && (
              <small className="sai-drawer__hint is-warn">
                {`${copy('目前的模型')} ${catalog.current_model} ${copy('已不在')} ${card.label} ${copy('的可用清單中，請改選一個')}`}
              </small>
            )}
            <input
              className="sai-drawer__custom-model"
              value={model}
              spellCheck={false}
              aria-label={copy("自訂模型代號")}
              placeholder={copy("或輸入自訂模型代號")}
              onChange={(e) => setModel(e.target.value)}
            />
          </label>

          {!!card.model_chain?.length && <ChainBlock card={card} onPick={setModel} />}

          {card.credential && (
            <label className="sai-drawer__field">
              <span>API Key</span>
              {card.configured && card.credential.hint && !keyDraft && (
                <p className="sai-drawer__masked" aria-label={copy("已設定的金鑰提示")}>
                  ••••••••••••{card.credential.hint.replace(/^···/, '')}
                </p>
              )}
              <input
                type="password"
                autoComplete="off"
                spellCheck={false}
                placeholder={card.configured ? copy('更換 — 留空不變更') : copy('貼上 API Key')}
                value={keyDraft}
                onChange={(e) => setKeyDraft(e.target.value)}
              />
            </label>
          )}

          <div className="sai-drawer__usage">
            <p className="sai-engines__label">{copy("帳戶用量")}</p>
            <UsageBlock
              card={card}
              selectedModel={model.trim() || card.model}
              observedTokens={observedForModel}
              configuring={quotaOpen}
              onConfigure={subscription ? undefined : () => setQuotaOpen(true)}
              onCancelConfigure={() => setQuotaOpen(false)}
              onSaveQuota={(d) => void saveQuota(d)}
              busy={busy !== null}
            />
            {card.credential && (
              <a
                href={card.credential.docs_url}
                target="_blank"
                rel="noopener noreferrer"
              >
                {copy("查看主控台")}
              </a>
            )}
          </div>

          {msg && <p role="status" className="sai-engines__ok">{copy(msg)}</p>}
          {err && <p role="alert" className="sai-engines__bad">{copy(err)} {copy('請先檢查執行環境的程序與連線，再試一次。')}</p>}
          {check && (
            <p role="status" className={check.ok ? 'sai-engines__ok' : 'sai-engines__bad'}>
              {checkReport(check, copy)}
            </p>
          )}

          <p className="sai-settings__consequence">
            {subscription
              ? copy('測試連線會用掉一次 ChatGPT 方案額度，不按量計費。')
              : copy('儲存模型或測試連線可能呼叫模型供應商並產生 API 費用。金鑰保持遮罩；留空不變更。')}
          </p>
          <div className="sai-drawer__actions">
            <button type="button" className="is-ghost" disabled={busy !== null} onClick={() => void test()}>
              {busy === 'test' ? copy('測試中…') : copy('測試連線')}
            </button>
            <button type="button" disabled={busy !== null} onClick={() => void save()}>
              {busy === 'save' ? copy('儲存中…') : copy('儲存')}
            </button>
          </div>

          <button
            type="button"
            className="sai-drawer__adv-toggle" aria-expanded={advanced}
            onClick={() => setAdvanced((v) => !v)}
          >
            {copy('進階設定')} {advanced ? '⌃' : '›'}
          </button>
          {advanced && <AdvancedPanel card={card} />}
        </div>
      </aside>
    </div>
  )
}

/** MODEL-CHAIN-001: each capability's chain. Picking a model puts it in the
 *  model field; saving it there makes it the first model of the chain. */
function ChainBlock({ card, onPick }: { card: ProviderCard; onPick: (model: string) => void }) {
  const copy = useSettingsCopy()
  return (
    <div className="sai-drawer__chain">
      <p className="sai-engines__label">{copy('模型鏈')}</p>
      {card.model_chain!.map((group) => (
        <div key={group.capability} className="sai-drawer__chain-group">
          <p className="sai-drawer__chain-cap">{copy(CAPABILITY_LABEL[group.capability] ?? group.capability)}</p>
          <ol>
            {group.models.map((m) => {
              const st = chainModelStatus(m)
              return (
                <li key={m.model} className={m.in_use ? 'is-in-use' : ''}>
                  <code>{m.model}</code>
                  {m.first && <span className="sai-drawer__chain-tag">{copy('首選')}</span>}
                  {m.in_use && <span className="sai-drawer__chain-tag is-in-use">{copy('使用中')}</span>}
                  <span className={`sai-engines__pill is-${st.tone}`}>{copy(st.text)}</span>
                  {m.percent_remaining != null && <span className="sai-drawer__chain-meta">{`${m.percent_remaining}% ${copy('剩餘')}`}</span>}
                  {m.expiration && <span className="sai-drawer__chain-meta">{`${copy('到期')} ${m.expiration.replace(/-/g, '/')}`}</span>}
                  {!m.first && (
                    <button type="button" className="sai-drawer__quota-link" onClick={() => onPick(m.model)}>
                      {copy('設為首選')}
                    </button>
                  )}
                </li>
              )
            })}
          </ol>
        </div>
      ))}
    </div>
  )
}

function UsageBlock({
  card,
  selectedModel,
  observedTokens,
  configuring,
  onConfigure,
  onCancelConfigure,
  onSaveQuota,
  busy,
}: {
  card: ProviderCard
  selectedModel: string
  observedTokens: number
  configuring: boolean
  /** Absent: no Sai-tracked quota (a subscription plan has no token allowance to track). */
  onConfigure?: () => void
  onCancelConfigure: () => void
  onSaveQuota: (d: {
    label: string
    total: string
    baseline_used: string
    expiration: string
  }) => void
  busy: boolean
}) {
  const copy = useSettingsCopy()
  const reported = card.usage_provider_reported
  const tracked =
    card.usage_tracked_models?.[selectedModel] ??
    (selectedModel === card.model ? card.usage_tracked : null)

  if (hasAuthoritativeQuota(reported)) {
    return (
      <TrackedBar
        label={copy("帳戶額度")}
        used={reported!.used}
        total={reported!.limit}
        percentRemaining={Math.max(0, 100 - (reported!.used / reported!.limit) * 100)}
        exhausted={reported!.used >= reported!.limit}
        source="PROVIDER_REPORTED"
      />
    )
  }

  if (configuring) {
    return (
      <QuotaForm
        key={selectedModel}
        initial={tracked}
        observedHint={observedTokens}
        busy={busy}
        onCancel={onCancelConfigure}
        onSave={onSaveQuota}
      />
    )
  }

  if (tracked && tracked.total > 0) {
    return (
      <>
        <TrackedBar
          label={tracked.label || '免費額度'}
          used={tracked.estimated_used}
          total={tracked.total}
          percentRemaining={tracked.percent_remaining}
          exhausted={tracked.exhausted}
          expiration={tracked.expiration}
          source="SAI_TRACKED"
        />
        {onConfigure && (
          <button type="button" className="sai-drawer__quota-link" onClick={onConfigure}>
            {copy("重新校準")}
          </button>
        )}
      </>
    )
  }

  return (
    <>
      <p className="sai-drawer__obs">
        {copy("Sai 已使用")} <strong>{formatTokens(observedTokens)}</strong> tokens
      </p>
      {onConfigure && (
        <button type="button" className="sai-drawer__quota-link" onClick={onConfigure}>
          {copy("設定追蹤額度")}
        </button>
      )}
    </>
  )
}

function TrackedBar({
  label,
  used,
  total,
  percentRemaining,
  exhausted,
  expiration,
  source,
}: {
  label: string
  used: number
  total: number
  percentRemaining: number
  exhausted: boolean
  expiration?: string | null
  source: 'SAI_TRACKED' | 'PROVIDER_REPORTED'
}) {
  const copy = useSettingsCopy()
  const usedPct = total > 0 ? Math.min(100, Math.max(0, (used / total) * 100)) : 0
  const tone = exhausted ? 'exhausted' : percentRemaining <= 20 ? 'low' : 'ok'
  return (
    <div className={`sai-engines__track is-${tone}`} data-usage-source={source}>
      <p className="sai-engines__track-label">{label}</p>
      <div
        className="sai-engines__bar"
        role="meter"
        aria-valuenow={Math.max(0, used)}
        aria-valuemax={total}
      >
        <span style={{ width: `${usedPct}%` }} />
      </div>
      <p className="sai-engines__track-meta">
        <span title={`${used.toLocaleString()} / ${total.toLocaleString()} tokens`}>
          {formatTokens(Math.max(0, used))} / {formatTokens(total)} tokens
        </span>
      </p>
      <p className="sai-engines__track-pct">
        {exhausted ? '0 remaining' : `${copy('剩餘約')} ${percentRemaining}%`}
      </p>
      {expiration && <p className="sai-engines__track-exp">{copy('到期')} {expiration.replace(/-/g, '/')}</p>}
      {source === 'SAI_TRACKED' && (
        <p className="sai-engines__track-src">
          {copy("Sai 追蹤")}
          <span
            className="sai-engines__info"
            title={copy("依你設定的額度與 Sai 實際使用量估算；其他程式或平台使用同一 API Key 的用量不會自動包含。")}
          >
            ⓘ
          </span>
        </p>
      )}
    </div>
  )
}

/** Authoritative provider bar — only with numerator + denominator. */
export function UsageBar({ reported }: { reported: NonNullable<ReportedUsage> }) {
  const copy = useSettingsCopy()
  if (!hasAuthoritativeQuota(reported)) return null
  return (
    <TrackedBar
      label={copy("帳戶額度")}
      used={reported.used}
      total={reported.limit}
      percentRemaining={Math.max(0, 100 - (reported.used / reported.limit) * 100)}
      exhausted={reported.used >= reported.limit}
      source="PROVIDER_REPORTED"
    />
  )
}

function QuotaForm({
  initial,
  observedHint,
  busy,
  onCancel,
  onSave,
}: {
  initial: TrackedUsage | null
  observedHint: number
  busy: boolean
  onCancel: () => void
  onSave: (d: {
    label: string
    total: string
    baseline_used: string
    expiration: string
  }) => void
}) {
  const copy = useSettingsCopy()
  const [label, setLabel] = useState(initial?.label || '免費額度')
  const [total, setTotal] = useState(initial ? String(initial.total) : '1000000')
  const [baseline, setBaseline] = useState(
    initial ? String(initial.estimated_used) : observedHint ? String(observedHint) : '0',
  )
  const [expiration, setExpiration] = useState(initial?.expiration || '')

  return (
    <div className="sai-drawer__quota-form">
      <label className="sai-drawer__field">
        <span>{copy("追蹤名稱")}</span>
        <input value={label} onChange={(e) => setLabel(e.target.value)} />
      </label>
      <label className="sai-drawer__field">
        <span>{copy("總額度（tokens）")}</span>
        <input inputMode="numeric" value={total} onChange={(e) => setTotal(e.target.value)} />
      </label>
      <label className="sai-drawer__field">
        <span>{copy("目前已使用（tokens）")}</span>
        <input inputMode="numeric" value={baseline} onChange={(e) => setBaseline(e.target.value)} />
      </label>
      <label className="sai-drawer__field">
        <span>{copy("到期日")}</span>
        <input
          type="date"
          value={expiration}
          onChange={(e) => setExpiration(e.target.value)}
        />
      </label>
      <div className="sai-drawer__actions">
        <button type="button" className="is-ghost" disabled={busy} onClick={onCancel}>
          {copy("取消")}
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => onSave({ label, total, baseline_used: baseline, expiration })}
        >
          {busy ? copy('儲存中…') : copy('儲存')}
        </button>
      </div>
    </div>
  )
}

function AdvancedPanel({ card }: { card: ProviderCard }) {
  const copy = useSettingsCopy()
  const r = card.route
  return (
    <dl className="sai-drawer__adv">
      <dt>Endpoint</dt>
      <dd className="sai-engines__mono">{card.endpoint || '—'}</dd>
      <dt>{copy("設定來源")}</dt>
      <dd>
        {card.model_source}
        {card.env_overridden && ` · env override ${card.env_var}`}
      </dd>
      <dt>{copy("環境變數")}</dt>
      <dd className="sai-engines__mono">{card.credential?.env || card.env_var || '—'}</dd>
      <dt>{copy("用量來源")}</dt>
      <dd>{card.usage_tracked?.source || (card.usage_provider_reported ? 'PROVIDER_REPORTED' : '—')}</dd>
      <dt>{copy("延遲")}</dt>
      <dd>{r?.last_latency_ms != null ? `${Math.round(r.last_latency_ms)} ms` : '—'}</dd>
      <dt>{copy("上次檢查")}</dt>
      <dd>{r?.last_checked_at ? new Date(r.last_checked_at).toLocaleString() : '—'}</dd>
      <dt>{copy("冷卻至")}</dt>
      <dd>{r?.cooldown_until ? new Date(r.cooldown_until).toLocaleString() : '—'}</dd>
      <dt>{copy("錯誤類別")}</dt>
      <dd>{r && r.health !== 'AVAILABLE' && r.last_error_code ? copy(reasonWord(r.last_error_code)) : '—'}</dd>
      <dt>{copy("原生錯誤碼")}</dt>
      <dd className="sai-engines__mono">{r?.last_provider_error_code || '—'}</dd>
      <dt>{copy("安全錯誤訊息")}</dt>
      <dd>{r?.last_safe_error_message || '—'}</dd>
      {card.other_routes.length > 0 && (
        <>
          <dt>{copy("其他模型狀態")}</dt>
          <dd>
            <ul className="sai-drawer__other">
              {card.other_routes.map((o) => (
                <li key={o.model}>
                  <code>{o.model}</code> · {o.last_checked_at ? routeSentence(o, copy) : copy(humanStatus(o.health, o, true))}
                  {o.last_provider_error_code && (
                    <span className="sai-engines__mono"> · {o.last_provider_error_code}</span>
                  )}
                </li>
              ))}
            </ul>
          </dd>
        </>
      )}
    </dl>
  )
}

function RouterDiagnostics({ view }: { view: ControlCenter }) {
  const copy = useSettingsCopy()
  return (
    <div className="sai-engines__diag">
      <p>
        {copy('備援順序：')}{view.fallback_order.join(' → ') || '—'}
        {view.unavailable_routes > 0 && ` · ${view.unavailable_routes} ${copy('條冷卻中')}`}
      </p>
      <ul>
        {view.providers
          .filter((p) => p.id !== 'mock')
          .map((p) => (
            <li key={p.id}>
              <strong>{p.label}</strong>
              {' → '}
              {copy(cardStatus(p))}
              {p.route?.last_provider_error_code && (
                <span className="sai-engines__mono"> ({p.route.last_provider_error_code})</span>
              )}
            </li>
          ))}
      </ul>
    </div>
  )
}

const ADD_PRESETS = [
  { id: 'openai', label: 'OpenAI' },
  { id: 'anthropic', label: 'Claude' },
  { id: 'qwen', label: 'Qwen' },
  { id: 'kimi', label: 'Kimi' },
  { id: 'groq', label: 'Groq' },
  { id: 'custom', label: '自訂（本機／OpenAI 相容）' },
] as const

function AddEngineDrawer({
  providers,
  onClose,
  onDone,
}: {
  providers: ProviderCard[]
  onClose: () => void
  onDone: () => Promise<void>
}) {
  const copy = useSettingsCopy()
  const [preset, setPreset] = useState<string>('qwen')
  const [key, setKey] = useState('')
  const [model, setModel] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  const isCustom = preset === 'custom'
  const providerId = isCustom ? 'local_openai_compatible' : preset
  const card = providers.find((p) => p.id === providerId)

  useEffect(() => {
    if (card) setModel(card.model)
  }, [card])

  async function submit() {
    if (!isCustom && !key.trim()) {
      setErr(copy('請貼上 API Key'))
      return
    }
    if (isCustom && !model.trim()) {
      setErr(copy('請填寫模型代號'))
      return
    }
    setBusy(true)
    setErr(null)
    try {
      if (!isCustom && key.trim()) {
        await runtimeSaveProviderKeys(asKeyPayload(preset, key.trim()))
      }
      if (model.trim() && (!card || model.trim() !== card.model)) {
        await runtimeProviderSettings(providerId, { model: model.trim() })
      }
      await onDone()
    } catch (e) {
      setErr(softError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="sai-drawer-backdrop" onClick={onClose} role="presentation">
      <aside className="sai-drawer" role="dialog" aria-modal="true" tabIndex={-1} aria-label={copy("新增供應商")} onClick={(e) => e.stopPropagation()}>
        <header className="sai-drawer__head">
          <div>
            <h2>{copy("新增供應商")}</h2>
          </div>
          <button type="button" className="sai-drawer__close" onClick={onClose} aria-label={copy("關閉")}>
            ×
          </button>
        </header>
        <div className="sai-drawer__body">
          <label className="sai-drawer__field">
            <span>{copy("服務商")}</span>
            <Select value={preset} onChange={setPreset} label={copy("服務商")} options={ADD_PRESETS.map((p) => ({ value: p.id, label: copy(p.label) }))} />
          </label>
          <label className="sai-drawer__field">
            <span>{copy("模型")}</span>
            {isCustom ? (
              <input
                value={model}
                spellCheck={false}
                placeholder={copy("例如 qwen2.5:7b")}
                onChange={(e) => setModel(e.target.value)}
              />
            ) : (
              <Select value={model} onChange={setModel} label={copy("模型")} options={(card?.known_models?.length ? card.known_models : [model || '']).map((m) => ({ value: m, label: m }))} />
            )}
          </label>
          {!isCustom && (
            <label className="sai-drawer__field">
              <span>API Key</span>
              <input
                type="password"
                autoComplete="off"
                value={key}
                onChange={(e) => setKey(e.target.value)}
                placeholder={copy("貼上 API Key")}
              />
            </label>
          )}
          {isCustom ? (
            <p className="sai-engines__muted">
              {copy("「自訂」使用本機的 OpenAI 相容服務。服務網址和金鑰要在環境變數設定。這裡只設定模型代號。")}
            </p>
          ) : (
            <p className="sai-engines__muted">{copy("已知服務商的 endpoint 已內建，無需填寫。")}</p>
          )}
          <p className="sai-settings__consequence">{copy('金鑰只透過原有的安全流程送到執行環境。新增模型可能呼叫供應商，並產生費用。')}</p>
          {err && <p role="alert" className="sai-engines__bad">{copy(err)} {copy('請先檢查執行環境的程序與連線，再試一次。')}</p>}
          <div className="sai-drawer__actions">
            <button type="button" disabled={busy} onClick={() => void submit()}>
              {busy ? copy('新增中…') : copy('新增')}
            </button>
          </div>
        </div>
      </aside>
    </div>
  )
}
