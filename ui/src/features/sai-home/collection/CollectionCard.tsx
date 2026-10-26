import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Select } from '../../../components/Listbox'
import { changedRoutes, pendingFolders, triageRows, type Route } from './model'
import type { CollectionImport } from './useCollectionImport'

/**
 * INTAKE-COLLECTION-001: the drop's inventory beside the orb (the answer card's place).
 * Readable / unreadable with a reason / figures / topics per folder, then the
 * Knowledge vs Personal Context split, then activation — all or one folder.
 */
export function CollectionCard({ imp }: { imp: CollectionImport }) {
  const { t } = useTranslation('saiShell')
  const [picks, setPicks] = useState<Record<string, Route>>({})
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
            <p className="col-summary" data-testid="col-summary" data-readable={s.readable} data-figures={s.figures}>
              {t('collection.summary', {
                readable: s.readable,
                unreadable: Object.values(s.unreadable).reduce((a, b) => a + b, 0),
                figures: s.figures,
                unsupported: Object.values(s.unsupported).reduce((a, b) => a + b, 0),
              })}
            </p>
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
                        : <button type="button" className="col-btn" disabled={busy} onClick={() => imp.activate(f.name)}>{t('collection.activateFolder')}</button>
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
                <button type="button" className="col-btn is-primary" data-testid="col-confirm" disabled={busy}
                  onClick={() => imp.confirm(changedRoutes(c, picks))}>{t('collection.confirm')}</button>
              </section>
            )}
            {confirmed && (
              <section className="col-done">
                {s.personal.length > 0 && <p className="col-note">{t('collection.personalSent', { count: s.personal.length })}</p>}
                {pending.length > 0
                  ? <button type="button" className="col-btn is-primary" data-testid="col-activate-all" disabled={busy} onClick={() => imp.activate()}>{t('collection.activateAll')}</button>
                  : <p className="col-note" data-testid="col-all-active">{t('collection.allActive', { count: s.activated })}</p>}
              </section>
            )}
            {(imp.phase === 'confirming' || imp.phase === 'activating') && <p className="col-note">{t(`collection.${imp.phase}`)}</p>}
            {imp.phase === 'ready' && imp.error && <p className="col-error">{t('collection.failed', { code: imp.error })}</p>}
          </>
        )}
      </div>
    </aside>
  )
}
