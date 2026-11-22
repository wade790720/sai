import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { runtimeActivateStaged } from '../../../lib/runtimeApi'
import { ActivateConsent } from '../../sai-home/collection/ActivateConsent'
import { stagedRunId } from './model'
import type { LibraryContext } from './LibraryScreens'
import { Loading, SourceRow } from './rows'

export function IntakeScreen({ ctx }: { ctx: LibraryContext }) {
  const { t } = useTranslation('saiShell')
  const { lib } = ctx
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState<{ grown: boolean; failed: number } | null>(null)
  const [asking, setAsking] = useState(true)
  if (!lib.sources) return <Loading failed={lib.failed} onRetry={lib.refresh} />
  const staged = lib.sources.filter((s) => !s.active)
  const runs = staged.map((s) => stagedRunId(s.id)).filter((r): r is string => r !== null)

  const activate = async (grantId?: string) => {
    setBusy(true)
    let failed = 0
    // One at a time: each activation reloads the knowledge store and may spend the same growth grant.
    for (const run of runs) {
      try { await runtimeActivateStaged(run, grantId) } catch { failed += 1 }
    }
    setDone({ grown: Boolean(grantId), failed })
    setBusy(false)
    lib.refresh()
  }

  return (
    <div data-testid="v85-lib-intake">
      <div className="dateline">{t('library.paneLibrary')} · {t('library.crumb.intake')}</div>
      <h1 className="greet">{staged.length ? t('library.intake.title', { count: staged.length }) : t('library.intake.allSet')}</h1>
      <p className="sub">{staged.length ? t('library.intake.sub') : t('library.intake.subNone')}</p>
      <div className="libstats"><span>{t('library.intake.statStaged')} <b>{staged.length}</b> {t('library.intake.statUnit', { count: staged.length })}</span><span>{t('library.intake.statHere')} <b>{runs.length}</b> {t('library.intake.statUnit', { count: runs.length })}</span><span>{t('library.intake.localOnly')}</span></div>
      {staged.length > 0 && <>
        <h3 className="sh">{t('library.staged')}</h3>
        <div className="lrows">{staged.map((s) => <SourceRow key={s.id} s={s} />)}</div>
      </>}
      {done && (
        <div className="lconsent done" role="status">
          <small>{t('library.active')}</small>
          <p>{done.grown ? t('library.intake.doneGrown') : t('library.intake.doneNone')}{done.failed > 0 && ` ${t('library.intake.failedSome', { count: done.failed })}`}</p>
        </div>
      )}
      {runs.length > 0 && !done && (
        <div className="lconsent" data-n="lgrowc" data-testid="v85-intake-consent">
          <small>{t('library.intake.ask', { count: runs.length })}</small>
          {asking
            ? <ActivateConsent runIds={runs} busy={busy} onConfirm={(grantId) => void activate(grantId)} onCancel={() => setAsking(false)} />
            : <div className="opts"><Button onClick={() => setAsking(true)}>{t('library.intake.again')}</Button></div>}
        </div>
      )}
    </div>
  )
}
