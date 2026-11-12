import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeArchive, runtimeArchiveZip, runtimeSetArchive, type ArchiveStatus } from '../../../lib/runtimeApi'

/** Settings for the one-way originals folder, and the zip of the same files. */
export function ArchiveFolder() {
  const { t } = useTranslation('saiSetup')
  const [status, setStatus] = useState<ArchiveStatus | null>(null)
  const [path, setPath] = useState('')
  const [busy, setBusy] = useState(false)
  const [unread, setUnread] = useState(false)

  useEffect(() => {
    let alive = true
    runtimeArchive()
      .then((next) => {
        if (!alive) return
        setStatus(next)
        setPath(next.path)
      })
      .catch(() => { if (alive) setUnread(true) })
    return () => { alive = false }
  }, [])

  const apply = async (change: { enabled?: boolean; path?: string; dismiss_interrupted?: string[] }) => {
    setBusy(true)
    try {
      const next = await runtimeSetArchive(change)
      setStatus(next)
      setPath(next.path)
      setUnread(false)
    } catch {
      setUnread(true)
    } finally {
      setBusy(false)
    }
  }

  const download = async () => {
    setBusy(true)
    try {
      const blob = await runtimeArchiveZip()
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = 'Sai-archive.zip'
      link.click()
      URL.revokeObjectURL(url)
    } catch {
      setUnread(true)
    } finally {
      setBusy(false)
    }
  }

  const on = status?.enabled ?? false
  const needsPath = status?.needs_path ?? false
  const pathDirty = status !== null && path !== status.path && (!needsPath || path.trim() !== '')
  const modified = status?.modified ?? []
  const blocked = status?.blocked ?? []
  const interrupted = status?.interrupted ?? []

  return (
    <section aria-labelledby="sn-set-archive">
      <h2 id="sn-set-archive">{t('archive.title')}</h2>
      <p>{t('archive.lead')}</p>
      {unread && <p className="sn-set-reason">{t('archive.unread')}</p>}
      <div className="sn-set-row">
        <div>
          <b>{t('archive.toggle')}</b>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={on}
          aria-label={t('archive.toggle')}
          className={`sn-set-switch${on ? ' is-on' : ''}`}
          disabled={status === null || busy || needsPath}
          onClick={() => void apply({ enabled: !on })}
        >
          <i aria-hidden />
        </button>
      </div>
      {needsPath && <p className="sn-set-reason" role="alert">{t('archive.needsPath')}</p>}
      <form className="sn-set-key__form" onSubmit={(event) => { event.preventDefault(); if (pathDirty) void apply({ path }) }}>
        <input
          value={path}
          onChange={(event) => setPath(event.target.value)}
          aria-label={t('archive.path')}
          spellCheck={false}
          disabled={status === null || busy}
        />
        <button type="submit" disabled={!pathDirty || busy}>{busy ? t('archive.saving') : t('archive.save')}</button>
      </form>
      {status?.last_error && <p className="sn-set-reason">{status.last_error}</p>}
      {modified.length > 0 && (
        <div>
          <p>{t('archive.modified')}</p>
          <ul>
            {modified.map((rel) => <li key={rel}>{rel}</li>)}
          </ul>
        </div>
      )}
      {interrupted.length > 0 && (
        <div>
          <p>{t('archive.interrupted')}</p>
          <ul>
            {interrupted.map((item) => (
              <li key={item.path}>
                <span>{t(`archive.interruptedState.${item.state}`)}</span> <code>{item.path}</code>{' '}
                {/* A stopped batch still owns its rows; the way out is turning export off or choosing a folder. */}
                {item.state !== 'stopped' && (
                  <button type="button" disabled={busy} onClick={() => void apply({ dismiss_interrupted: [item.path] })}>
                    {t('archive.dismiss')}
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {blocked.length > 0 && (
        <div>
          <p>{t('archive.blocked')}</p>
          <ul>
            {blocked.map((rel) => <li key={rel}>{rel}</li>)}
          </ul>
        </div>
      )}
      <button type="button" onClick={() => void download()} disabled={busy}>{t('archive.download')}</button>
    </section>
  )
}
