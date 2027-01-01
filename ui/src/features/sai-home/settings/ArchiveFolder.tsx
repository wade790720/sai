import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { Input } from '../../../components/Input'
import { Switch } from '../../../components/Switch'
import { runtimeArchive, runtimeArchiveZip, runtimeSetArchive, type ArchiveError, type ArchiveMissing, type ArchiveStatus } from '../../../lib/runtimeApi'
import { DamagedRecords } from './DamagedRecords'

function ErrorText({ error }: { error: ArchiveError }) {
  const { t } = useTranslation('saiSetup')
  const then = `${error.again ? 'again' : 'held'}${error.waits ? 'Waits' : ''}` as const
  const first = t(`archive.error.${error.code}`, { file: error.file, detail: error.detail, then: t(`archive.errorThen.${then}`) })
  return (error.count ?? 1) > 1 ? t('archive.errorMany', { count: error.count, first }) : first
}

export function ArchiveFolder() {
  const { t } = useTranslation('saiSetup')
  const [status, setStatus] = useState<ArchiveStatus | null>(null)
  const [path, setPath] = useState('')
  const [busy, setBusy] = useState(false)
  const [unread, setUnread] = useState(false)
  const [missing, setMissing] = useState<ArchiveMissing | null>(null)
  const [failed, setFailed] = useState(false)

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

  const reread = () => void runtimeArchive().then(setStatus).catch(() => setUnread(true))

  const download = async () => {
    setBusy(true)
    setMissing(null)
    setFailed(false)
    try {
      const { blob, missing } = await runtimeArchiveZip()
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = missing ? 'Sai-archive-incomplete.zip' : 'Sai-archive.zip'
      link.click()
      URL.revokeObjectURL(url)
      setMissing(missing)
    } catch {
      setFailed(true)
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
  const importAgain = status?.import_again ?? []

  return (
    <section aria-labelledby="sn-set-archive">
      <h2 id="sn-set-archive">{t('archive.title')}</h2>
      <p>{t('archive.lead')}</p>
      {unread && <p className="sn-set-reason">{t('archive.unread')}</p>}
      <div className="sn-set-row">
        <div>
          <b>{t('archive.toggle')}</b>
        </div>
        <Switch
          checked={on}
          label={t('archive.toggle')}
          disabled={status === null || busy || needsPath}
          onChange={(enabled) => void apply({ enabled })}
        />
      </div>
      {needsPath && <p className="sn-set-reason" role="alert">{t('archive.needsPath')}</p>}
      <form className="sn-set-key__form" onSubmit={(event) => { event.preventDefault(); if (pathDirty) void apply({ path }) }}>
        <Input
          value={path}
          onChange={(event) => setPath(event.target.value)}
          aria-label={t('archive.path')}
          spellCheck={false}
          disabled={status === null || busy}
        />
        <Button type="submit" disabled={!pathDirty || busy}>{busy ? t('archive.saving') : t('archive.save')}</Button>
      </form>
      {status?.last_error && <p className="sn-set-reason"><ErrorText error={status.last_error} /></p>}
      {on && importAgain.length > 0 && (
        <div data-testid="archive-import-again">
          <p>{t('archive.importAgain')}</p>
          <ul>
            {importAgain.map((name, index) => <li key={index}>{name}</li>)}
          </ul>
        </div>
      )}
      <DamagedRecords onRemoved={reread} />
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
      <Button className="sn-set-archive__download" onClick={() => void download()} disabled={busy}>{t('archive.download')}</Button>
      <div role="status" className="sn-set-archive__missing">
        {failed && <p>{t('archive.downloadFailed')}</p>}
        {missing?.count === 0 && <p>{t('archive.missingUnknown')}</p>}
        {missing !== null && missing.count > 0 && (
          <>
            <p>{t('archive.missing', { count: missing.count })}</p>
            {missing.records.length > 0 && <p>{t('archive.missingRecords', { records: missing.records.join(t('archive.listMark')) })}</p>}
            {missing.originals > 0 && <p>{t('archive.missingOriginals', { count: missing.originals })}</p>}
            <p>{t('archive.missingAdvice')}</p>
            <ul>
              {missing.files.map((name, index) => <li key={index}>{name}</li>)}
            </ul>
            {missing.count > missing.files.length && <p>{t('archive.missingMore', { count: missing.count - missing.files.length })}</p>}
          </>
        )}
      </div>
    </section>
  )
}
