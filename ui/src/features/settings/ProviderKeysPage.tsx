import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import {
  runtimeProviderKeys,
  runtimeSaveProviderKeys,
  type ProviderKeyStatus,
} from '../../lib/runtimeApi'
import { RuntimeControl } from './RuntimeControl'
import './settings.css'

type DraftMap = Record<string, string>

export function ProviderKeysPage() {
  const [rows, setRows] = useState<ProviderKeyStatus[]>([])
  const [draft, setDraft] = useState<DraftMap>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState<string | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)

  async function reload() {
    setLoadError(null)
    try {
      const list = await runtimeProviderKeys()
      setRows(list)
    } catch (err) {
      setLoadError(
        err instanceof Error
          ? err.message
          : '無法連線 runtime（請確認 python -m sai.runtime.server）',
      )
    }
  }

  useEffect(() => {
    void reload()
  }, [])

  async function onSave(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    setSaved(null)
    try {
      const payload: Partial<
        Record<'openai' | 'anthropic' | 'kimi' | 'llama4' | 'qwen', string>
      > = {}
      for (const row of rows) {
        const v = (draft[row.id] || '').trim()
        if (v) {
          payload[row.id as 'openai' | 'anthropic' | 'kimi' | 'llama4' | 'qwen'] = v
        }
      }
      if (Object.keys(payload).length === 0) {
        setError('請至少填入一組金鑰（留空＝不變更）')
        return
      }
      const result = await runtimeSaveProviderKeys(payload)
      setRows(result.providers || [])
      setDraft({})
      setSaved(
        result.written?.length
          ? `已寫入本地 .env.local：${result.written.join(', ')}`
          : '沒有變更',
      )
    } catch (err) {
      setError(err instanceof Error ? err.message : '儲存失敗')
    } finally {
      setBusy(false)
    }
  }

  const paid = rows.filter((r) => r.tier === 'paid')
  const free = rows.filter((r) => r.tier === 'free')

  return (
    <div className="sai-settings">
      <header className="sai-settings__header">
        <div>
          <p className="sai-settings__eyebrow">Local Workspace</p>
          <h1>Provider Keys</h1>
          <p className="sai-settings__lead">
            金鑰只送到本機 Sai runtime（:8787），寫入 gitignore 的{' '}
            <code>.env.local</code>。瀏覽器不保存、LOG／YAML 不寫入。
          </p>
        </div>
        <Link to="/" className="sai-settings__back">
          ← 回主畫面
        </Link>
      </header>

      {loadError && (
        <div className="sai-settings__banner is-error">
          {loadError}
          <button type="button" onClick={() => void reload()}>
            重試
          </button>
        </div>
      )}

      <RuntimeControl onUp={() => void reload()} />

      <form className="sai-settings__form" onSubmit={(e) => void onSave(e)}>
        <section className="sai-settings__section">
          <h2>付費 API</h2>
          <p className="sai-settings__hint">
            與 Cursor／Claude Pro／ChatGPT Plus 無關 — 這是開發者 API 計費。
          </p>
          {paid.map((row) => (
            <KeyField
              key={row.id}
              row={row}
              value={draft[row.id] || ''}
              onChange={(v) => setDraft((d) => ({ ...d, [row.id]: v }))}
            />
          ))}
        </section>

        <section className="sai-settings__section">
          <h2>免費／免費額度</h2>
          <p className="sai-settings__hint">
            Kimi K3（Moonshot）、Llama 4 Scout（Groq）、Qwen（DashScope）—
            仍需各自平台 API key，通常有免費額度。
          </p>
          {free.map((row) => (
            <KeyField
              key={row.id}
              row={row}
              value={draft[row.id] || ''}
              onChange={(v) => setDraft((d) => ({ ...d, [row.id]: v }))}
            />
          ))}
        </section>

        {error && <p className="sai-settings__msg is-error">{error}</p>}
        {saved && <p className="sai-settings__msg is-ok">{saved}</p>}

        <div className="sai-settings__actions">
          <button type="submit" disabled={busy}>
            {busy ? '儲存中…' : '儲存到本機'}
          </button>
          <button type="button" className="is-ghost" onClick={() => void reload()} disabled={busy}>
            重新檢查狀態
          </button>
        </div>
      </form>
    </div>
  )
}

function KeyField({
  row,
  value,
  onChange,
}: {
  row: ProviderKeyStatus
  value: string
  onChange: (v: string) => void
}) {
  return (
    <label className="sai-settings__field">
      <span className="sai-settings__field-top">
        <span className="sai-settings__label">{row.label}</span>
        <span className={`sai-settings__tier is-${row.tier}`}>
          {row.tier === 'paid' ? '付費' : '免費額度'}
        </span>
        <span className={`sai-settings__badge ${row.configured ? 'is-on' : 'is-off'}`}>
          {row.configured ? `已設定 ${row.hint || ''}` : '未設定'}
        </span>
      </span>
      <input
        type="password"
        name={row.id}
        autoComplete="off"
        spellCheck={false}
        placeholder={row.configured ? `已設定 ${row.hint || ''} — 留空不變更` : `貼上 ${row.env}`}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      <span className="sai-settings__meta">
        <code>{row.env}</code>
        {row.note ? ` · ${row.note}` : ''}
        {' · '}
        <a href={row.docs_url} target="_blank" rel="noreferrer">
          取得 key
        </a>
      </span>
    </label>
  )
}
