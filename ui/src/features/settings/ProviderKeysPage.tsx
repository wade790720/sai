import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ProviderControl } from './ProviderControl'
import { RuntimeControl } from './RuntimeControl'
import './settings.css'

/**
 * AI Engines settings (RUNTIME-SETTINGS-002.1).
 * Keys live inside each engine drawer — no duplicate credential section.
 */
export function ProviderKeysPage() {
  const [epoch, setEpoch] = useState(0)

  return (
    <div className="sai-settings">
      <header className="sai-settings__header">
        <div>
          <p className="sai-settings__eyebrow">Local Workspace</p>
          <h1>AI 引擎</h1>
          <p className="sai-settings__lead">選擇與管理 Sai 的 AI 引擎。</p>
        </div>
        <Link to="/" className="sai-settings__back">
          ← 回主畫面
        </Link>
      </header>

      <RuntimeControl
        onUp={() => {
          setEpoch((e) => e + 1)
        }}
      />

      <ProviderControl refreshToken={epoch} />
    </div>
  )
}
