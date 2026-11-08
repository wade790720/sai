import { useEffect, useState } from 'react'

type Volumes = { volumes: [string, string][]; current: string }

export function DataVolumeSwitch() {
  const [state, setState] = useState<Volumes | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    fetch('/__sai/volume')
      .then((r) => (r.ok ? r.json() : null))
      .then((body: Volumes | null) => { if (body?.volumes) setState(body) })
      .catch(() => undefined)
  }, [])

  if (!state) return null

  const pick = (id: string) => {
    setBusy(true)
    setError('')
    fetch(`/__sai/volume/${id}`, { method: 'POST' })
      .then((r) => r.json())
      .then((body: { ok?: boolean; runtime?: { detail?: string } }) => {
        // Every screen loads its data once at page start, so a full reload makes them all read the new volume.
        if (body.ok) location.reload()
        else { setBusy(false); setError(body.runtime?.detail ?? '切換失敗') }
      })
      .catch(() => { setBusy(false); setError('切換失敗') })
  }

  return (
    <div className="v84-volumes" role="group" aria-label="資料量">
      <span>資料量</span>
      {state.volumes.map(([id, label]) => (
        <button key={id} type="button" aria-pressed={id === state.current} disabled={busy} onClick={() => pick(id)}>{label}</button>
      ))}
      {busy && <span role="status">切換中，第一次要先產生資料⋯</span>}
      {error && <span role="alert">{error}</span>}
    </div>
  )
}
