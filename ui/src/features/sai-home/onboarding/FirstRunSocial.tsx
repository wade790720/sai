import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import type { CollectionImport } from '../collection/useCollectionImport'

const KNOWN = ['archive_invalid', 'not_instagram_export', 'instagram_json_invalid', 'archive_too_large', 'file_too_large']

/**
 * 連結社群: one Instagram export zip becomes Personal Context candidates. Nothing is activated and no model is called.
 * `imp` lives in FirstRun, so the import stays done when the person goes back to this step.
 * `imported`: candidates from the confirmed import, null until then.
 */
export function FirstRunSocial({ onNext, imp, imported, busy }: { onNext: () => void; imp: CollectionImport; imported: number | null; busy: boolean }) {
  const { t } = useTranslation('saiSetup')
  const input = useRef<HTMLInputElement>(null)
  const summary = imp.collection?.summary
  const months = summary?.readable ?? 0
  const confirmed = imported !== null
  const code = imp.failedUploads[0]?.code ?? imp.error
  const canConfirm = imp.phase === 'ready' && months > 0 && !confirmed && !imp.failedUploads.length
  const failed = Boolean(code) || (imp.phase === 'ready' && months === 0 && !confirmed)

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
      {confirmed && <p role="status" data-testid="first-social-done">{t('first.social.done', { count: imported })}</p>}
      <div className="sn-set-actions">
        <Button disabled={imp.phase === 'confirming'} onClick={onNext}>{confirmed ? t('first.next') : t('first.skip')}</Button>
        {canConfirm
          ? <Button variant="primary" onClick={() => imp.confirm({})}>{t('first.social.confirm')}</Button>
          : !confirmed && <Button variant="primary" disabled={busy} onClick={() => input.current?.click()}>{t('first.social.pick')}</Button>}
      </div>
    </form>
  )
}
