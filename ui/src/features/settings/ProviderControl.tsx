import { useCallback, useEffect, useMemo, useState } from 'react'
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
import { hasAuthoritativeQuota } from './calmUx'
import { ModelPicker, describeModel } from './ModelPicker'
import { formatTokens, humanStatus, statusTone } from './statusLanguage'
import { connectionErrorMessage } from '../../lib/runtimeConnection'

type KeyId = 'openai' | 'anthropic' | 'kimi' | 'groq' | 'qwen'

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

export function ProviderControl({ refreshToken = 0 }: { refreshToken?: number }) {
  const [view, setView] = useState<ControlCenter | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [drawer, setDrawer] = useState<DrawerMode>(null)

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

  const cloud = useMemo(
    () => (view?.providers || []).filter((p) => p.kind === 'cloud' && p.id !== 'mock'),
    [view],
  )
  const local = useMemo(
    () => (view?.providers || []).filter((p) => p.kind === 'local'),
    [view],
  )

  if (error && !view) {
    return (
      <section className="sai-engines">
        <div className="sai-engines__inline-err">
          <span>暫時無法取得引擎狀態</span>
          <button type="button" onClick={() => void load()}>
            重試
          </button>
        </div>
      </section>
    )
  }

  if (!view) {
    return (
      <section className="sai-engines">
        <p className="sai-engines__muted">讀取中…</p>
      </section>
    )
  }

  const activeCard = view.active
    ? view.providers.find((p) => p.id === view.active!.provider)
    : null

  return (
    <section className="sai-engines">
      {error && (
        <div className="sai-engines__inline-err">
          <span>暫時無法取得引擎狀態</span>
          <button type="button" onClick={() => void load()}>
            重試
          </button>
        </div>
      )}

      <div className="sai-engines__now">
        <p className="sai-engines__label">目前使用</p>
        {view.active ? (
          <div className="sai-engines__now-body">
            <div>
              <strong>{activeCard?.label ?? view.active.provider}</strong>
              <code>{view.active.model}</code>
            </div>
            <span
              className={`sai-engines__pill is-${statusTone(
                activeCard?.health ?? 'AVAILABLE',
                activeCard?.route,
                activeCard?.configured,
              )}`}
            >
              {humanStatus(
                activeCard?.health ?? 'AVAILABLE',
                activeCard?.route,
                activeCard?.configured,
              )}
            </span>
          </div>
        ) : (
          <p className="sai-engines__muted">這次啟動後尚未回答 — 連線一個引擎後開始對話即可。</p>
        )}
      </div>

      <div className="sai-engines__section-head">
        <h2>已連接</h2>
        <button type="button" className="sai-engines__add" onClick={() => setDrawer({ kind: 'add' })}>
          ＋ 新增引擎
        </button>
      </div>

      <div className="sai-engines__grid">
        {cloud.map((card) => (
          <EngineCard
            key={card.id}
            card={card}
            active={view.active?.provider === card.id}
            onOpen={() => setDrawer({ kind: 'engine', card })}
            onToggle={async (enabled) => {
              setView(await runtimeProviderSettings(card.id, { enabled }))
            }}
          />
        ))}
      </div>

      {local.length > 0 && (
        <>
          <h2 className="sai-engines__local-title">本機模型</h2>
          <div className="sai-engines__grid">
            {local.map((card) => (
              <EngineCard
                key={card.id}
                card={card}
                local
                active={view.active?.provider === card.id}
                onOpen={() => setDrawer({ kind: 'engine', card })}
                onToggle={async (enabled) => {
                  setView(await runtimeProviderSettings(card.id, { enabled }))
                }}
              />
            ))}
          </div>
        </>
      )}

      <details className="sai-engines__advanced-root">
        <summary>進階 · Router 診斷</summary>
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

function EngineCard({
  card,
  active,
  local,
  onOpen,
  onToggle,
}: {
  card: ProviderCard
  active?: boolean
  local?: boolean
  onOpen: () => void
  /** Persist enable/disable via existing POST …/settings. Must throw on failure. */
  onToggle: (enabled: boolean) => Promise<void>
}) {
  const [busy, setBusy] = useState(false)
  const [enabled, setEnabled] = useState(card.enabled)
  const [toggleErr, setToggleErr] = useState<string | null>(null)
  const tone = statusTone(card.health, card.route, card.configured)
  const status = humanStatus(card.health, card.route, card.configured)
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
    setEnabled(next)
    try {
      await onToggle(next)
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
          {local ? '本機模型' : card.label}
        </span>
        <span className="sai-engine-card__model">{card.model}</span>
        <span className={`sai-engines__pill is-${tone}`}>{status}</span>
        {trackedPct != null && (
          <span className="sai-engine-card__quota">
            {card.usage_tracked!.exhausted ? '額度已用完' : `${trackedPct}% 剩餘`}
          </span>
        )}
      </button>
      <div className="sai-engine-card__foot">
        <button
          type="button"
          className={`sai-engine-switch ${enabled ? 'is-on' : 'is-off'}`}
          role="switch"
          aria-checked={enabled}
          aria-label={`${local ? '本機模型' : card.label} ${enabled ? '啟用' : '停用'}`}
          disabled={busy}
          onClick={(e) => {
            e.stopPropagation()
            void handleToggle()
          }}
        >
          <span className="sai-engine-switch__track" aria-hidden>
            <span className="sai-engine-switch__thumb" />
          </span>
          <span className="sai-engine-switch__label">{enabled ? 'ON' : 'OFF'}</span>
        </button>
        {toggleErr && <p className="sai-engine-card__err">{toggleErr}</p>}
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

  useEffect(() => {
    setModel(card.model)
    setKeyDraft('')
    setMsg(null)
    setErr(null)
    setCheck(null)
    setQuotaOpen(false)
  }, [card.id, card.model])

  const tone = statusTone(card.health, card.route, card.configured)
  const status = humanStatus(card.health, card.route, card.configured)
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
      if (model.trim() && model.trim() !== card.model) {
        const res = await runtimeProviderSettings(card.id, { model: model.trim() })
        onView(res)
        setCheck(res.check)
        if (res.check && !res.check.ok) {
          setErr(humanStatus(res.check.error_code || 'UNKNOWN', null, true))
          setMsg(null)
        } else {
          setMsg('已儲存')
        }
      } else {
        onView(await runtimeProviders())
        setMsg('已儲存')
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
      if (res.check?.ok) setMsg(`連線成功 · ${Math.round(res.check.latency_ms ?? 0)} ms`)
      else setErr(humanStatus(res.check?.error_code || 'UNKNOWN', null, true))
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
        },
      })
      onView(res)
      setQuotaOpen(false)
      setMsg('追蹤額度已儲存')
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
        role="dialog"
        aria-label={`${card.label} 設定`}
        onClick={(e) => e.stopPropagation()}
      >
        <header className="sai-drawer__head">
          <div>
            <p className="sai-engines__label">{card.kind === 'local' ? '本機模型' : 'AI 引擎'}</p>
            <h2>{card.kind === 'local' ? '本機模型' : card.label}</h2>
          </div>
          <button type="button" className="sai-drawer__close" onClick={onClose} aria-label="關閉">
            ×
          </button>
        </header>

        <div className="sai-drawer__body">
          <div className="sai-drawer__row">
            <span>狀態</span>
            <span className={`sai-engines__pill is-${tone}`}>{status}</span>
          </div>

          <label className="sai-drawer__field">
            <span>模型</span>
            <ModelPicker
              value={model}
              onChange={setModel}
              label={`${card.label} 模型`}
              models={Array.from(new Set([...listed, card.model, model].filter(Boolean))).map((m) =>
                describeModel(
                  m,
                  [card.route, ...card.other_routes].filter((r): r is RouteState => !!r),
                  card.usage_tracked_models,
                  live && !listed.includes(m),
                ),
              )}
            />
            {live && (
              <small className="sai-drawer__hint">
                {`${card.label} 目前提供 ${listed.length} 個對話模型`}
              </small>
            )}
            {!live && catalog?.error && (
              <small className="sai-drawer__hint">無法取得即時清單，顯示預設清單</small>
            )}
            {live && catalog?.current_listed === false && (
              <small className="sai-drawer__hint is-warn">
                {`目前的模型 ${catalog.current_model} 已不在 ${card.label} 的可用清單中，請改選一個`}
              </small>
            )}
            <input
              className="sai-drawer__custom-model"
              value={model}
              spellCheck={false}
              aria-label="自訂模型 id"
              placeholder="或輸入自訂模型 id"
              onChange={(e) => setModel(e.target.value)}
            />
          </label>

          {card.credential && (
            <label className="sai-drawer__field">
              <span>API Key</span>
              {card.configured && card.credential.hint && !keyDraft && (
                <p className="sai-drawer__masked" aria-label="已設定的金鑰提示">
                  ••••••••••••{card.credential.hint.replace(/^···/, '')}
                </p>
              )}
              <input
                type="password"
                autoComplete="off"
                spellCheck={false}
                placeholder={card.configured ? '更換 — 留空不變更' : '貼上 API Key'}
                value={keyDraft}
                onChange={(e) => setKeyDraft(e.target.value)}
              />
            </label>
          )}

          <div className="sai-drawer__usage">
            <p className="sai-engines__label">帳戶用量</p>
            <UsageBlock
              card={card}
              selectedModel={model.trim() || card.model}
              observedTokens={observedForModel}
              configuring={quotaOpen}
              onConfigure={() => setQuotaOpen(true)}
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
                查看主控台
              </a>
            )}
          </div>

          {msg && <p className="sai-engines__ok">{msg}</p>}
          {err && <p className="sai-engines__bad">{err}</p>}
          {check?.ok && (
            <p className="sai-engines__ok">
              測試通過 · {check.model} · {Math.round(check.latency_ms ?? 0)} ms
            </p>
          )}

          <div className="sai-drawer__actions">
            <button type="button" className="is-ghost" disabled={busy !== null} onClick={() => void test()}>
              {busy === 'test' ? '測試中…' : '測試連線'}
            </button>
            <button type="button" disabled={busy !== null} onClick={() => void save()}>
              {busy === 'save' ? '儲存中…' : '儲存'}
            </button>
          </div>

          <button
            type="button"
            className="sai-drawer__adv-toggle"
            onClick={() => setAdvanced((v) => !v)}
          >
            進階設定 {advanced ? '⌃' : '›'}
          </button>
          {advanced && <AdvancedPanel card={card} />}
        </div>
      </aside>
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
  onConfigure: () => void
  onCancelConfigure: () => void
  onSaveQuota: (d: {
    label: string
    total: string
    baseline_used: string
    expiration: string
  }) => void
  busy: boolean
}) {
  const reported = card.usage_provider_reported
  const tracked =
    card.usage_tracked_models?.[selectedModel] ??
    (selectedModel === card.model ? card.usage_tracked : null)

  if (hasAuthoritativeQuota(reported)) {
    return (
      <TrackedBar
        label="帳戶額度"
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
        <button type="button" className="sai-drawer__quota-link" onClick={onConfigure}>
          重新校準
        </button>
      </>
    )
  }

  return (
    <>
      <p className="sai-drawer__obs">
        Sai 已使用 <strong>{formatTokens(observedTokens)}</strong> tokens
      </p>
      <button type="button" className="sai-drawer__quota-link" onClick={onConfigure}>
        設定追蹤額度
      </button>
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
        {exhausted ? '0 remaining' : `剩餘約 ${percentRemaining}%`}
      </p>
      {expiration && <p className="sai-engines__track-exp">到期 {expiration.replace(/-/g, '/')}</p>}
      {source === 'SAI_TRACKED' && (
        <p className="sai-engines__track-src">
          Sai 追蹤
          <span
            className="sai-engines__info"
            title="依你設定的額度與 Sai 實際使用量估算；其他程式或平台使用同一 API Key 的用量不會自動包含。"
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
  if (!hasAuthoritativeQuota(reported)) return null
  return (
    <TrackedBar
      label="帳戶額度"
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
  const [label, setLabel] = useState(initial?.label || '免費額度')
  const [total, setTotal] = useState(initial ? String(initial.total) : '1000000')
  const [baseline, setBaseline] = useState(
    initial ? String(initial.estimated_used) : observedHint ? String(observedHint) : '0',
  )
  const [expiration, setExpiration] = useState(initial?.expiration || '')

  return (
    <div className="sai-drawer__quota-form">
      <label className="sai-drawer__field">
        <span>追蹤名稱</span>
        <input value={label} onChange={(e) => setLabel(e.target.value)} />
      </label>
      <label className="sai-drawer__field">
        <span>總額度（tokens）</span>
        <input inputMode="numeric" value={total} onChange={(e) => setTotal(e.target.value)} />
      </label>
      <label className="sai-drawer__field">
        <span>目前已使用（tokens）</span>
        <input inputMode="numeric" value={baseline} onChange={(e) => setBaseline(e.target.value)} />
      </label>
      <label className="sai-drawer__field">
        <span>到期日</span>
        <input
          type="date"
          value={expiration}
          onChange={(e) => setExpiration(e.target.value)}
        />
      </label>
      <div className="sai-drawer__actions">
        <button type="button" className="is-ghost" disabled={busy} onClick={onCancel}>
          取消
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => onSave({ label, total, baseline_used: baseline, expiration })}
        >
          {busy ? '儲存中…' : '儲存'}
        </button>
      </div>
    </div>
  )
}

function AdvancedPanel({ card }: { card: ProviderCard }) {
  const r = card.route
  return (
    <dl className="sai-drawer__adv">
      <dt>Endpoint</dt>
      <dd className="sai-engines__mono">{card.endpoint || '—'}</dd>
      <dt>設定來源</dt>
      <dd>
        {card.model_source}
        {card.env_overridden && ` · env override ${card.env_var}`}
      </dd>
      <dt>環境變數</dt>
      <dd className="sai-engines__mono">{card.credential?.env || card.env_var || '—'}</dd>
      <dt>用量來源</dt>
      <dd>{card.usage_tracked?.source || (card.usage_provider_reported ? 'PROVIDER_REPORTED' : '—')}</dd>
      <dt>延遲</dt>
      <dd>{r?.last_latency_ms != null ? `${Math.round(r.last_latency_ms)} ms` : '—'}</dd>
      <dt>上次檢查</dt>
      <dd>{r?.last_checked_at ? new Date(r.last_checked_at).toLocaleString() : '—'}</dd>
      <dt>冷卻至</dt>
      <dd>{r?.cooldown_until ? new Date(r.cooldown_until).toLocaleString() : '—'}</dd>
      <dt>錯誤類別</dt>
      <dd>{r?.last_error_category || '—'}</dd>
      <dt>原生錯誤碼</dt>
      <dd className="sai-engines__mono">{r?.last_provider_error_code || '—'}</dd>
      <dt>安全錯誤訊息</dt>
      <dd>{r?.last_safe_error_message || '—'}</dd>
      {card.other_routes.length > 0 && (
        <>
          <dt>其他模型狀態</dt>
          <dd>
            <ul className="sai-drawer__other">
              {card.other_routes.map((o) => (
                <li key={o.model}>
                  <code>{o.model}</code> · {humanStatus(o.health, o, true)}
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
  return (
    <div className="sai-engines__diag">
      <p>
        備援順序：{view.fallback_order.join(' → ') || '—'}
        {view.unavailable_routes > 0 && ` · ${view.unavailable_routes} 條冷卻中`}
      </p>
      <ul>
        {view.providers
          .filter((p) => p.id !== 'mock')
          .map((p) => (
            <li key={p.id}>
              <strong>{p.label}</strong>
              {' → '}
              {humanStatus(p.health, p.route, p.configured)}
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
  { id: 'custom', label: 'Custom（本機 / OpenAI Compatible）' },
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
      setErr('請貼上 API Key')
      return
    }
    if (isCustom && !model.trim()) {
      setErr('請填寫模型 id')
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
      <aside className="sai-drawer" role="dialog" aria-label="新增引擎" onClick={(e) => e.stopPropagation()}>
        <header className="sai-drawer__head">
          <div>
            <p className="sai-engines__label">新增</p>
            <h2>新增引擎</h2>
          </div>
          <button type="button" className="sai-drawer__close" onClick={onClose} aria-label="關閉">
            ×
          </button>
        </header>
        <div className="sai-drawer__body">
          <label className="sai-drawer__field">
            <span>服務商</span>
            <select value={preset} onChange={(e) => setPreset(e.target.value)}>
              {ADD_PRESETS.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
            </select>
          </label>
          <label className="sai-drawer__field">
            <span>模型</span>
            {isCustom ? (
              <input
                value={model}
                spellCheck={false}
                placeholder="例如 qwen2.5:7b"
                onChange={(e) => setModel(e.target.value)}
              />
            ) : (
              <select value={model} onChange={(e) => setModel(e.target.value)}>
                {(card?.known_models?.length ? card.known_models : [model || '']).map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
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
                placeholder="貼上 API Key"
              />
            </label>
          )}
          {isCustom ? (
            <p className="sai-engines__muted">
              Custom 對應本機 OpenAI Compatible。Endpoint／金鑰請在環境變數設定；此處只設定模型 id。
            </p>
          ) : (
            <p className="sai-engines__muted">已知服務商的 endpoint 已內建，無需填寫。</p>
          )}
          {err && <p className="sai-engines__bad">{err}</p>}
          <div className="sai-drawer__actions">
            <button type="button" disabled={busy} onClick={() => void submit()}>
              {busy ? '新增中…' : '新增'}
            </button>
          </div>
        </div>
      </aside>
    </div>
  )
}
