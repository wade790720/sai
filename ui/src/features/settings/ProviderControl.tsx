import { useCallback, useEffect, useState, type ReactNode } from 'react'
import {
  runtimeProviderCheck,
  runtimeProviderModels,
  runtimeProviderSettings,
  runtimeProviders,
  runtimeSaveProviderKeys,
  type ControlCenter,
  type ProviderCard,
  type ProviderModelCatalog,
  type RouteCheck,
  type RouteState,
} from '../../lib/runtimeApi'
import { useDialogFocus } from './useDialogFocus'
import { useSettingsCopy } from './settingsCopy'
import { ModelPicker, describeModel } from './ModelPicker'
import { checkReport, humanStatus, providerStatus, reasonWord, routeSentence } from './statusLanguage'
import { connectionErrorMessage } from '../../lib/runtimeConnection'
import { Select } from '../../components/Listbox'
import { SubscriptionLogin } from './SubscriptionLogin'
import { ChainOrder, PINNED_HINT, moved, saveChain } from './ChainOrder'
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

type DrawerMode =
  | { kind: 'engine'; id: string }
  | { kind: 'add' }
  | null

/**
 * The model chain and nothing else: one row per provider, top to bottom in the
 * order Sai tries them. Everything about one provider sits behind its 編輯.
 * `renderKey` draws the API key form inside the editor.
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

  // While a background check runs and an editor is open, refresh every few seconds so 檢查中 turns into a result.
  const sweeping = !!view?.check_all?.running && drawer?.kind === 'engine'
  useEffect(() => {
    if (!sweeping) return
    const t = window.setInterval(() => void load(), 3000)
    return () => window.clearInterval(t)
  }, [sweeping, load])

  const head = (
    <>
      <div className="sai-engines__section-head">
        <h2 id="sai-engines-title">{copy('模型供應商')}</h2>
        {view && (
          <button type="button" className="d-btn d-btn-secondary" data-testid="engines-add" onClick={() => setDrawer({ kind: 'add' })}>
            {copy('+ 新增供應商')}
          </button>
        )}
      </div>
      {lead && <p>{lead}</p>}
    </>
  )

  const failed = error && (
    <div className="sai-engines__inline-err" role="alert">
      <span>{copy("暫時無法取得引擎狀態")}</span>
      <button type="button" onClick={() => void load()}>
        {copy("重試")}
      </button>
    </div>
  )

  if (!view) {
    return (
      <section className="sai-engines" aria-labelledby="sai-engines-title">
        {head}
        {failed || <p role="status" className="sai-engines__muted">{copy("讀取中…")}</p>}
      </section>
    )
  }

  const editing = drawer?.kind === 'engine' ? view.providers.find((p) => p.id === drawer.id) : undefined

  return (
    <section className="sai-engines" aria-labelledby="sai-engines-title">
      {head}
      {failed}

      <ChainOrder view={view} onView={setView} onEdit={(card) => setDrawer({ kind: 'engine', id: card.id })} />

      {editing && (
        <EngineDrawer
          card={editing}
          providers={view.providers}
          checking={view.check_all?.checking?.[editing.id] ?? []}
          keySlot={renderKey?.(editing, load)}
          onClose={closeDrawer}
          onView={setView}
        />
      )}

      {drawer?.kind === 'add' && (
        <AddEngineDrawer
          providers={view.providers}
          onClose={closeDrawer}
          onDone={async () => {
            await load()
            setDrawer(null)
          }}
        />
      )}
    </section>
  )
}

function EngineDrawer({
  card,
  providers,
  checking,
  keySlot,
  onClose,
  onView,
}: {
  card: ProviderCard
  /** The whole chain, in order: 上移 / 下移 and 可以當備援 save it. */
  providers: ProviderCard[]
  /** Models of this provider still waiting in the background check. */
  checking: string[]
  keySlot?: ReactNode
  onClose: () => void
  onView: (v: ControlCenter) => void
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
  const [busy, setBusy] = useState<'save' | 'test' | 'chain' | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [check, setCheck] = useState<RouteCheck | null>(null)
  const [advanced, setAdvanced] = useState(false)
  const subscription = card.kind === 'subscription'
  const name = card.kind === 'local' ? copy('本機模型') : card.label
  const position = providers.findIndex((p) => p.id === card.id)

  useEffect(() => {
    setModel(card.model)
    setMsg(null)
    setErr(null)
    setCheck(null)
  }, [card.id, card.model])

  const named = model.trim() || card.model
  const known =
    [card.route, ...card.other_routes].find((r): r is RouteState => !!r && r.model === named) ?? null
  const viewingCurrent = named === card.model
  const shownHealth = known?.health ?? (viewingCurrent ? card.health : 'UNKNOWN')
  const { text: status, tone } = providerStatus(card, shownHealth, known)

  /** Run one change; the chain and switch report through the same message lines. */
  async function run(kind: 'save' | 'test' | 'chain', change: () => Promise<ControlCenter & { check?: RouteCheck | null }>, saved: string | null) {
    setBusy(kind)
    setErr(null)
    setMsg(null)
    try {
      const res = await change()
      onView(res)
      setCheck(res.check ?? null)
      if (!res.check || res.check.ok) setMsg(saved)
    } catch (e) {
      setErr(softError(e))
    } finally {
      setBusy(null)
    }
  }

  const save = () => run('save', () =>
    model.trim() !== card.model && (model.trim() || subscription)
      ? runtimeProviderSettings(card.id, { model: model.trim() })
      : runtimeProviders(), copy('已儲存'))
  const test = () => run('test', () => runtimeProviderCheck(card.id, model.trim() || undefined), null)
  const chain = (next: ProviderCard[] | null) => next && run('chain', () => saveChain(next), copy('已儲存'))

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
            <h2>{name}</h2>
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

          <div className="sai-drawer__row">
            <span>{copy('啟用')}</span>
            <button
              type="button"
              className={`sai-engine-switch ${card.enabled ? 'is-on' : 'is-off'}`}
              role="switch"
              aria-checked={card.enabled}
              aria-label={`${name} ${copy('啟用')}`}
              disabled={busy !== null || !!card.enabled_forced_by}
              onClick={() => void run('chain', () => runtimeProviderSettings(card.id, { enabled: !card.enabled }), copy('已儲存'))}
            >
              <span className="sai-engine-switch__track" aria-hidden>
                <span className="sai-engine-switch__thumb" />
              </span>
              <span className="sai-engine-switch__label">{copy(card.enabled ? '啟用' : '停用')}</span>
            </button>
          </div>
          {card.enabled_forced_by && (
            <p className="sai-drawer__hint">{copy(`由 .env.local 的 ${card.enabled_forced_by} 控制`)}</p>
          )}

          <div className="sai-drawer__row">
            <span>{copy('可以當備援')}</span>
            <button
              type="button"
              className={`sai-engine-switch ${card.fallback !== false ? 'is-on' : 'is-off'}`}
              role="switch"
              aria-checked={card.fallback !== false}
              aria-label={`${name} ${copy('可以當備援')}`}
              disabled={busy !== null}
              onClick={() => void chain(providers.map((p) => (p.id === card.id ? { ...p, fallback: card.fallback === false } : p)))}
            >
              <span className="sai-engine-switch__track" aria-hidden>
                <span className="sai-engine-switch__thumb" />
              </span>
              <span className="sai-engine-switch__label">{copy(card.fallback !== false ? '開' : '關')}</span>
            </button>
          </div>

          <div className="sai-drawer__row">
            <span>{`${copy('模型鏈順序')} ${position + 1}/${providers.length}`}</span>
            <span className="sai-drawer__moves">
              <button type="button" disabled={busy !== null || !moved(providers, position, position - 1)}
                onClick={() => void chain(moved(providers, position, position - 1))}>{copy('上移')}</button>
              <button type="button" disabled={busy !== null || !moved(providers, position, position + 1)}
                onClick={() => void chain(moved(providers, position, position + 1))}>{copy('下移')}</button>
            </span>
          </div>
          {card.pinned_first && <p className="sai-drawer__hint">{copy(PINNED_HINT)}</p>}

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
                  live && m !== '' && !listed.includes(m),
                  checking.includes(m),
                ),
                ...(m === '' ? { name: 'Codex 預設' } : {}),
              }))}
            />
            {!live && catalog?.error && (
              <small className="sai-drawer__hint">{copy("無法取得即時清單，顯示預設清單")}</small>
            )}
            {live && catalog?.current_listed === false && (
              <small className="sai-drawer__hint is-warn">
                {`${copy('目前的模型')} ${catalog.current_model} ${copy('已不在')} ${card.label} ${copy('的可用清單中，請改選一個')}`}
              </small>
            )}
          </label>

          {keySlot && (
            <div className="sai-drawer__field sai-drawer__key">
              <span>API Key</span>
              {keySlot}
            </div>
          )}

          {card.login && <SubscriptionLogin card={card} onView={onView} />}

          {msg && <p role="status" className="sai-engines__ok">{msg}</p>}
          {err && <p role="alert" className="sai-engines__bad">{copy(err)} {copy('請先檢查執行環境的程序與連線，再試一次。')}</p>}
          {check && (
            <p role="status" className={check.ok ? 'sai-engines__ok' : 'sai-engines__bad'}>
              {checkReport(check, copy)}
            </p>
          )}

          {subscription && (
            <p className="sai-settings__consequence">{copy('測試連線會用掉一次 ChatGPT 方案額度，不按量計費。')}</p>
          )}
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
      <dd>{card.usage_provider_reported ? 'PROVIDER_REPORTED' : '—'}</dd>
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

const ADD_PRESETS = [
  { id: 'openai', label: 'OpenAI' },
  { id: 'anthropic', label: 'Claude' },
  { id: 'qwen', label: 'Qwen' },
  { id: 'kimi', label: 'Kimi' },
  { id: 'groq', label: 'Groq' },
  { id: 'custom', label: '自訂（本機/OpenAI 相容）' },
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
            <Select look="daisy" value={preset} onChange={setPreset} label={copy("服務商")} options={ADD_PRESETS.map((p) => ({ value: p.id, label: copy(p.label) }))} />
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
              <Select look="daisy" value={model} onChange={setModel} label={copy("模型")} options={(card?.known_models?.length ? card.known_models : [model || '']).map((m) => ({ value: m, label: m }))} />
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
            <button type="button" className="d-btn d-btn-primary" disabled={busy} onClick={() => void submit()}>
              {busy ? copy('新增中…') : copy('新增')}
            </button>
          </div>
        </div>
      </aside>
    </div>
  )
}
