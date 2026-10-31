import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Select } from '../../../components/Listbox'
import { runtimeActivateGrowthGrant } from '../../../lib/runtimeApi'
import { ActivateConsent, type ActivateConsentChoice } from './ActivateConsent'
import { activationRunIds, changedRoutes, intakeProgress, pendingFolders, triageRows, type Route } from './model'
import type { CollectionImport } from './useCollectionImport'

/**
 * INTAKE-COLLECTION-001: the drop's inventory beside the orb (the answer card's place).
 * INTAKE-GROWTH-CONSENT-001: growth consent sits beside confirm; that click releases Knowledge
 * (with grant_id when ticked) then confirms Personal. Personal files wait here, with the reason.
 * The four counts are staged, shelved, waiting and unreadable.
 */
export function CollectionCard({ imp }: { imp: CollectionImport }) {
  const { t } = useTranslation('saiShell')
  const [picks, setPicks] = useState<Record<string, Route>>({})
  // LIB-ACTIVATE-GROWTH-GRANT-001: an Activate press opens the growth consent first; `folder` undefined means all.
  const [asking, setAsking] = useState<{ folder?: string } | null>(null)
  const [consent, setConsent] = useState<ActivateConsentChoice>({ agree: false, offer: null, maxTokens: 0 })
  const [confirmBusy, setConfirmBusy] = useState(false)
  const onChoice = useCallback((next: ActivateConsentChoice) => setConsent(next), [])
  const c = imp.collection
  const s = c?.summary
  const busy = imp.phase !== 'ready' && imp.phase !== 'failed'
  const reason = (code: string) => t(`collection.reason.${code}`, { defaultValue: code })
  const folderName = (name: string) => name || t('collection.topLevel')
  const routeOptions = [
    { value: 'knowledge', label: t('collection.route.knowledge') },
    { value: 'personal', label: t('collection.route.personal') },
  ]
  const confirmed = c?.status === 'CONFIRMED'
  const pending = c ? pendingFolders(c) : []
  const progress = c ? intakeProgress(c) : null
  const dirty = c ? Object.keys(changedRoutes(c, picks)).length > 0 : false
  const growthRuns = c && !confirmed ? activationRunIds(c) : []
  // Knowledge shelves on confirm (with optional growth), so always offer it while inventoried.
  const showConfirm = !confirmed && (Boolean(progress && (progress.waiting > 0 || progress.staged > 0)) || dirty || growthRuns.length > 0)

  const onConfirmSplit = async () => {
    if (!c || confirmBusy) return
    setConfirmBusy(true)
    try {
      let grantId: string | undefined
      if (consent.agree && consent.offer) {
        try {
          grantId = (await runtimeActivateGrowthGrant(consent.offer, { max_tokens: consent.maxTokens || undefined })).id
        } catch {
          grantId = undefined // still shelf; card will say growth was skipped
        }
      }
      imp.confirm(changedRoutes(c, picks), grantId)
    } finally {
      setConfirmBusy(false)
    }
  }

  return (
    <aside className="sn-answer sn-collection" aria-label={t('collection.label')} data-testid="collection-card">
      <div className="a-head">
        <span>{t('collection.label')}{c?.name ? ` · ${c.name}` : ''}</span>
        <button type="button" className="a-close" onClick={imp.close} aria-label={t('common.close')}>×</button>
      </div>
      <div className="a-body" aria-live="polite">
        {imp.phase === 'uploading' && (
          <div className="col-progress">
            <span>{t('collection.uploading', { done: imp.done, total: imp.total })}</span>
            <progress max={imp.total} value={imp.done} />
          </div>
        )}
        {imp.phase === 'inventory' && <p className="col-note">{t('collection.inventorying')}</p>}
        {imp.phase === 'failed' && <p className="col-error">{t('collection.failed', { code: imp.error })}</p>}
        {imp.failedUploads.length > 0 && (
          <details className="col-list">
            <summary>{t('collection.uploadFailed', { count: imp.failedUploads.length })}</summary>
            <ul>{imp.failedUploads.map((f) => <li key={f.path}><span>{f.path}</span><b>{reason(f.code)}</b></li>)}</ul>
          </details>
        )}
        {c && s && (
          <>
            {progress && (
              <p className="col-summary" data-testid="col-progress"
                data-staged={progress.staged} data-shelved={progress.shelved}
                data-waiting={progress.waiting} data-unreadable={progress.unreadable}>
                {t('collection.progress', progress)}
              </p>
            )}
            <p className="col-summary" data-testid="col-summary" data-readable={s.readable} data-figures={s.figures}>
              {t('collection.summary', {
                readable: s.readable,
                unreadable: Object.values(s.unreadable).reduce((a, b) => a + b, 0),
                figures: s.figures,
                unsupported: Object.values(s.unsupported).reduce((a, b) => a + b, 0),
              })}
            </p>
            {imp.activateFailures.length > 0 && (
              <details className="col-list" open>
                <summary>{t('collection.activateFailed', { count: imp.activateFailures.length })}</summary>
                <ul>{imp.activateFailures.map((f) => <li key={f.path}><span>{f.path}</span><b>{f.error}</b></li>)}</ul>
              </details>
            )}
            {s.problems.length > 0 && (
              <details className="col-list">
                <summary>{t('collection.problems', { count: s.problems.length })}</summary>
                <ul>{s.problems.map((p) => <li key={p.path}><span>{p.path}</span><b>{reason(p.reason)}</b></li>)}</ul>
              </details>
            )}
            <section className="col-folders">
              <h4>{t('collection.folders')}</h4>
              {s.folders.map((f) => (
                <div key={f.name} className="col-folder" data-testid={`col-folder-${f.name || 'top'}`}>
                  <div className="col-folder-head">
                    <b>{folderName(f.name)}</b>
                    <span>{t('collection.folderCounts', { readable: f.readable, figures: f.figures })}</span>
                    {confirmed && f.knowledge > 0 && (
                      f.activated >= f.knowledge
                        ? <em>{t('collection.activated')}</em>
                        : <button type="button" className="col-btn" disabled={busy} onClick={() => setAsking({ folder: f.name })}>{t('collection.activateFolder')}</button>
                    )}
                  </div>
                  {f.topics.length > 0 && <div className="col-topics">{f.topics.slice(0, 5).map((tp) => <i key={tp}>{tp}</i>)}</div>}
                </div>
              ))}
            </section>
            {!confirmed && (
              <section className="col-triage">
                <h4>{t('collection.triage')}</h4>
                <p className="col-note">{t('collection.triageHint')}</p>
                {triageRows(c).map((i) => (
                  <div key={i.path} className={`col-row ${i.route_proposed === 'personal' ? 'is-personal' : ''}`}>
                    <span title={i.path}>{i.title || i.path}{i.signals?.length ? <small>{i.signals.map((g) => t(`collection.signal.${g}`, { defaultValue: g })).join('、')}</small> : null}</span>
                    <Select value={picks[i.path] ?? i.route ?? 'knowledge'} options={routeOptions} label={i.path}
                      onChange={(v) => setPicks((p) => ({ ...p, [i.path]: v as Route }))} className="col-route" />
                  </div>
                ))}
                {growthRuns.length > 0 && (
                  <ActivateConsent runIds={growthRuns} busy={busy || confirmBusy} actions="none" onChoice={onChoice} />
                )}
                {showConfirm && (
                  <button type="button" className="col-btn is-primary" data-testid="col-confirm" disabled={busy || confirmBusy}
                    onClick={() => void onConfirmSplit()}>{t('collection.confirm')}</button>
                )}
              </section>
            )}
            {confirmed && (
              <section className="col-done">
                {s.personal.length > 0 && <p className="col-note">{t('collection.personalSent', { count: s.personal.length })}</p>}
                {pending.length > 0
                  ? <button type="button" className="col-btn is-primary" data-testid="col-activate-all" disabled={busy} onClick={() => setAsking({})}>{t('collection.activateAll')}</button>
                  : <p className="col-note" data-testid="col-all-active">{t('collection.allActive', { count: s.activated })}</p>}
              </section>
            )}
            {asking && (
              <ActivateConsent runIds={activationRunIds(c, asking.folder)} busy={busy}
                onConfirm={(grantId) => { imp.activate(asking.folder, grantId); setAsking(null) }}
                onCancel={() => setAsking(null)} />
            )}
            {imp.phase === 'ready' && imp.growthSkipped && !asking && !imp.error && (
              <p className="col-note" data-testid="col-growth-skipped">
                <b>{t('growthConsent.skipped')}</b> {t('growthConsent.batchNoGrowth')}
              </p>
            )}
            {(imp.phase === 'confirming' || imp.phase === 'activating') && <p className="col-note">{t(`collection.${imp.phase}`)}</p>}
            {imp.phase === 'ready' && imp.error && <p className="col-error">{t('collection.failed', { code: imp.error })}</p>}
          </>
        )}
      </div>
    </aside>
  )
}
