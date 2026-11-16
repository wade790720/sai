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

  const apply = async (change: { enabled?: boolean; path?: string }) => {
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
  const kept = status?.kept ?? []
  const blocked = status?.blocked ?? []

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
          className="d-toggle d-toggle-accent"
          disabled={status === null || busy || needsPath}
          onClick={() => void apply({ enabled: !on })}
        ></button>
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
        <button type="submit" className="d-btn d-btn-secondary" disabled={!pathDirty || busy}>{busy ? t('archive.saving') : t('archive.save')}</button>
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
      {on && (
        <div data-testid="archive-kept">
          {kept.length > 0 ? (
            <>
              <p>{t('archive.kept')}</p>
              <ul>
                {kept.map((rel) => <li key={rel}><code>{rel}</code></li>)}
              </ul>
            </>
          ) : (
            <p>{t('archive.keptEmpty')}</p>
          )}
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
      <button type="button" className="d-btn d-btn-secondary sn-set-archive__download" onClick={() => void download()} disabled={busy}>{t('archive.download')}</button>
    </section>
  )
}
