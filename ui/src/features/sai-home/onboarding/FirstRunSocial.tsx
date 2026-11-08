import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useCollectionImport } from '../collection/useCollectionImport'

const KNOWN = ['archive_invalid', 'not_instagram_export', 'instagram_json_invalid', 'archive_too_large', 'file_too_large']

/** 連結社群: one Instagram export zip becomes Personal Context candidates. Nothing is activated and no model is called. */
export function FirstRunSocial({ onNext, imported, onImported, onBusy }: { onNext: () => void; imported: number | null; onImported: (candidates: number) => void; onBusy: (busy: boolean) => void }) {
  const { t } = useTranslation('saiSetup')
  const imp = useCollectionImport()
  const input = useRef<HTMLInputElement>(null)
  const summary = imp.collection?.summary
  const months = summary?.readable ?? 0
  // An import confirmed before a trip back is remembered by the parent; this hook starts empty again.
  const confirmed = imp.collection?.status === 'CONFIRMED' || imported !== null
  const busy = imp.phase === 'uploading' || imp.phase === 'inventory' || imp.phase === 'confirming'
  const code = imp.failedUploads[0]?.code ?? imp.error
  // A failed confirm leaves the inventory in place, so retry confirms it again instead of asking for the zip.
  const canConfirm = imp.phase === 'ready' && months > 0 && !confirmed && !imp.failedUploads.length
  const failed = Boolean(code) || (imp.phase === 'ready' && months === 0 && !confirmed)
  const candidates = summary?.personal.length ?? 0
  const justConfirmed = imp.collection?.status === 'CONFIRMED'
  useEffect(() => { if (justConfirmed) onImported(candidates) }, [justConfirmed, candidates, onImported])
  useEffect(() => { onBusy(busy); return () => onBusy(false) }, [busy, onBusy])

  return (
    <form onSubmit={(e) => e.preventDefault()}>
      <h2 id="sn-set-first-title">{t('first.social.title')}</h2>
      <p>{t('first.social.lead')}</p>
      <input ref={input} type="file" accept=".zip,application/zip" hidden aria-label={t('first.social.pick')}
        onChange={(e) => {
          const file = e.target.files?.[0]
          if (file) imp.start([{ file, path: 'instagram.zip' }], 'instagram')
          e.target.value = ''
        }} />
      {busy && <p role="status">{t(imp.phase === 'confirming' ? 'first.social.saving' : 'first.social.reading')}</p>}
      {failed && !busy && (
        <p role="alert" data-testid="first-social-error">
          {code ? t(KNOWN.includes(code) ? `first.social.error.${code}` : 'first.social.error.other', { code }) : t('first.social.error.empty')}
        </p>
      )}
      {canConfirm && !failed && <p role="status">{t('first.social.found', { count: months })}</p>}
      {confirmed && <p role="status" data-testid="first-social-done">{t('first.social.done', { count: imported ?? candidates })}</p>}
      <div className="sn-set-actions">
        <button type="button" disabled={imp.phase === 'confirming'} onClick={onNext}>{confirmed ? t('first.next') : t('first.skip')}</button>
        {canConfirm
          ? <button type="button" className="is-primary" onClick={() => imp.confirm({})}>{t('first.social.confirm')}</button>
          : !confirmed && <button type="button" className="is-primary" disabled={busy} onClick={() => input.current?.click()}>{t('first.social.pick')}</button>}
      </div>
    </form>
  )
}
