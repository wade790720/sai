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
import { isNotSavedText, notSavedReason, useSettingsCopy } from './settingsCopy'
import { ModelPicker } from './ModelPicker'
import { describeModel } from './modelStatus'
import { TONE_BADGE, checkReport, humanStatus, providerStatus, reasonWord, routeSentence } from './statusLanguage'
import { connectionErrorMessage } from '../../lib/runtimeConnection'
import { Badge } from '../../components/Badge'
import { Button } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Input } from '../../components/Input'
import { Select } from '../../components/Select'
import { Switch } from '../../components/Switch'
import { SubscriptionLogin } from './SubscriptionLogin'
import { ChainOrder, PINNED_HINT } from './ChainOrder'
import { moved, saveChain } from './chain'
import './settings.css'

type KeyId = 'openai' | 'anthropic' | 'kimi' | 'groq' | 'qwen' | 'nvidia' | 'cerebras'

function asKeyPayload(id: string, value: string): Partial<Record<KeyId, string>> {
  return { [id as KeyId]: value }
}

function softError(err: unknown): string {
  const notSaved = notSavedReason(err)
  if (notSaved) return notSaved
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

  const load = useCallback(() => runtimeProviders()
    .then((next) => {
      setView(next)
      setError(null)
    })
    .catch((err: unknown) => setError(softError(err))), [])

  useEffect(() => {
    void load()
  }, [load, refreshToken])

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
          <Button onClick={() => setDrawer({ kind: 'add' })}>{copy('+ 新增供應商')}</Button>
        )}
      </div>
      {lead && <p>{lead}</p>}
    </>
  )

  const failed = error && (
    <div className="sai-engines__inline-err" role="alert">
      <span>{copy("暫時無法取得引擎狀態")}</span>
      <Button variant="text" onClick={() => void load()}>{copy("重試")}</Button>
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
          key={editing.id}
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
  providers: ProviderCard[]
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
  // The runtime can change this card's model while the drawer is open (a key saved, a default filled in);
  // follow it so Save never writes the stale one back. The saved message stays.
  const [seenModel, setSeenModel] = useState(card.model)
  if (seenModel !== card.model) {
    setSeenModel(card.model)
    setModel(card.model)
    setCheck(null)
  }
  const subscription = card.kind === 'subscription'
  const name = card.kind === 'local' ? copy('本機模型') : card.label
  const position = providers.findIndex((p) => p.id === card.id)

  const routes = [card.route, ...card.other_routes].filter((r): r is RouteState => !!r)
  const named = model.trim() || card.model
  const known = routes.find((r) => r.model === named) ?? null
  const viewingCurrent = named === card.model
  const shownHealth = known?.health ?? (viewingCurrent ? card.health : 'UNKNOWN')
  const { text: status, tone } = providerStatus(card, shownHealth, known)

  async function run(kind: 'save' | 'test' | 'chain', change: () => Promise<ControlCenter & { check?: RouteCheck | null }>, saved: string | null) {
    setBusy(kind)
    setErr(null)
    setMsg(null)
    try {
      const res = await change()
      onView(res)
      setCheck(res.check ?? null)
      if (!res.check || res.check.ok) setMsg(saved)
      return res
    } catch (e) {
      setErr(softError(e))
    } finally {
      setBusy(null)
    }
  }

  const save = async () => {
    const res = await run('save', () =>
      model.trim() !== card.model && (model.trim() || subscription)
        ? runtimeProviderSettings(card.id, { model: model.trim() })
        : runtimeProviders(), copy('已儲存'))
    const savedModel = res?.providers.find((p) => p.id === card.id)?.model
    if (savedModel !== undefined && savedModel !== card.model) setModel(savedModel)
  }
  const test = () => run('test', () => runtimeProviderCheck(card.id, model.trim() || undefined), null)
  const chain = (next: ProviderCard[] | null) => next && run('chain', () => saveChain(next), copy('已儲存'))

  return (
    <Dialog open variant="drawer" title={name} closeLabel={copy('關閉')} onClose={onClose}>
        <div className="sai-drawer__body">
          <div className="sai-drawer__row">
            <span>{copy("狀態")}</span>
            <Badge tone={TONE_BADGE[tone]} data-testid="provider-status">{copy(status)}</Badge>
          </div>
          {known?.last_checked_at && (
            <p className="sai-drawer__hint">{routeSentence(known, copy)}</p>
          )}

          <div className="sai-drawer__row">
            <span>{copy('啟用')}</span>
            <span className="sai-drawer__switch">
              <span>{copy(card.enabled ? '啟用' : '停用')}</span>
              <Switch
                checked={card.enabled}
                label={`${name} ${copy('啟用')}`}
                disabled={busy !== null || !!card.enabled_forced_by}
                onChange={(enabled) => void run('chain', () => runtimeProviderSettings(card.id, { enabled }), copy('已儲存'))}
              />
            </span>
          </div>
          {card.enabled_forced_by && (
            <p className="sai-drawer__hint">{copy(`由 .env.local 的 ${card.enabled_forced_by} 控制`)}</p>
          )}

          <div className="sai-drawer__row">
            <span>{copy('可以當備援')}</span>
            <span className="sai-drawer__switch">
              <span>{copy(card.fallback !== false ? '開' : '關')}</span>
              <Switch
                checked={card.fallback !== false}
                label={`${name} ${copy('可以當備援')}`}
                disabled={busy !== null}
                onChange={(fallback) => void chain(providers.map((p) => (p.id === card.id ? { ...p, fallback } : p)))}
              />
            </span>
          </div>

          <div className="sai-drawer__row">
            <span>{`${copy('模型鏈順序')} ${position + 1}/${providers.length}`}</span>
            <span className="sai-drawer__moves">
              <Button disabled={busy !== null || !moved(providers, position, position - 1)}
                onClick={() => void chain(moved(providers, position, position - 1))}>{copy('上移')}</Button>
              <Button disabled={busy !== null || !moved(providers, position, position + 1)}
                onClick={() => void chain(moved(providers, position, position + 1))}>{copy('下移')}</Button>
            </span>
          </div>
          {card.pinned_first && <p className="sai-drawer__hint">{copy(PINNED_HINT)}</p>}

          <div className="sai-drawer__field">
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
                  routes,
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
          </div>

          {keySlot && (
            <div className="sai-drawer__field sai-drawer__key">
              <span>API Key</span>
              {keySlot}
            </div>
          )}

          {card.login && <SubscriptionLogin card={card} onView={onView} />}

          {msg && <p role="status" className="sai-engines__ok">{msg}</p>}
          {err && <p role="alert" className="sai-engines__bad">{copy(err)}{!isNotSavedText(err) && <> {copy('請先檢查執行環境的程序與連線，再試一次。')}</>}</p>}
          {check && (
            <p role="status" className={check.ok ? 'sai-engines__ok' : 'sai-engines__bad'}>
              {checkReport(check, copy)}
            </p>
          )}

          {subscription && (
            <p className="sai-settings__consequence">{copy('測試連線會用掉一次 ChatGPT 方案額度，不按量計費。')}</p>
          )}
          <div className="sai-drawer__actions">
            <Button disabled={busy !== null} onClick={() => void test()}>
              {busy === 'test' ? copy('測試中…') : copy('測試連線')}
            </Button>
            <Button variant="primary" disabled={busy !== null} onClick={() => void save()}>
              {busy === 'save' ? copy('儲存中…') : copy('儲存')}
            </Button>
          </div>

          <Button variant="text" className="sai-drawer__adv-toggle" aria-expanded={advanced} onClick={() => setAdvanced((v) => !v)}>
            {copy('進階設定')} {advanced ? '⌃' : '›'}
          </Button>
          {advanced && <AdvancedPanel card={card} />}
        </div>
    </Dialog>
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
  { id: 'groq', label: 'Groq' },
  { id: 'kimi', label: 'Kimi' },
  { id: 'openai', label: 'OpenAI' },
  { id: 'anthropic', label: 'Claude' },
  { id: 'qwen', label: 'Qwen' },
  { id: 'custom', label: '自訂（本機/OpenAI 相容）' },
] as const

const presetProvider = (preset: string) => (preset === 'custom' ? 'local_openai_compatible' : preset)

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
  const [preset, setPreset] = useState<string>(ADD_PRESETS[0].id)
  const [key, setKey] = useState('')
  const [model, setModel] = useState(() => providers.find((p) => p.id === presetProvider(ADD_PRESETS[0].id))?.model ?? '')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  const isCustom = preset === 'custom'
  const providerId = presetProvider(preset)
  const card = providers.find((p) => p.id === providerId)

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
    <Dialog open variant="drawer" title={copy('新增供應商')} closeLabel={copy('關閉')} onClose={onClose}>
        <div className="sai-drawer__body">
          <div className="sai-drawer__field">
            <span>{copy("服務商")}</span>
            <Select value={preset} onChange={(next) => {
              setPreset(next)
              const nextCard = providers.find((p) => p.id === presetProvider(next))
              if (nextCard) setModel(nextCard.model)
            }} label={copy("服務商")} options={ADD_PRESETS.map((p) => ({ value: p.id, label: copy(p.label) }))} />
          </div>
          <div className="sai-drawer__field">
            <span>{copy("模型")}</span>
            {isCustom ? (
              <Input
                aria-label={copy("模型")}
                value={model}
                spellCheck={false}
                placeholder={copy("例如 qwen2.5:7b")}
                onChange={(e) => setModel(e.target.value)}
              />
            ) : (
              <Select value={model} onChange={setModel} label={copy("模型")} options={(card?.known_models?.length ? card.known_models : [model || '']).map((m) => ({ value: m, label: m }))} />
            )}
          </div>
          {!isCustom && (
            <label className="sai-drawer__field">
              <span>API Key</span>
              <Input
                variant="password"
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
          {err && <p role="alert" className="sai-engines__bad">{copy(err)}{!isNotSavedText(err) && <> {copy('請先檢查執行環境的程序與連線，再試一次。')}</>}</p>}
          <div className="sai-drawer__actions">
            <Button variant="primary" disabled={busy} onClick={() => void submit()}>
              {busy ? copy('新增中…') : copy('新增')}
            </Button>
          </div>
        </div>
    </Dialog>
  )
}
