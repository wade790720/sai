import { Fragment, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { Link } from '../../../components/Link'
import { runtimeActivateStaged, runtimeAutoGrowthRetry } from '../../../lib/runtimeApi'
import { autoGrowthReason } from '../../sai-home/knowledge/library/autoGrowth'
import type { LibraryPage } from '../../sai-home/knowledge/library/model'
import { sourceRoute, stagedRunId } from './model'

/** Where Sai is with this source, in one line: in use or not, then 整理中, 整理好了 or why it was not organised. */
export function SourceStatus({ page, onChanged }: { page: LibraryPage; onChanged: () => void }) {
  const { t } = useTranslation('saiShell')
  return (
    <div data-testid="v85-source-status">
      {page.active && !page.off ? <Organised page={page} onChanged={onChanged} /> : <NotInUse page={page} onChanged={onChanged} />}
      {page.text_quality?.low_quality && <p className="why" data-testid="v85-source-garbled">{t('library.src.garbled')}</p>}
    </div>
  )
}

function useSend(send: () => Promise<unknown>, onChanged: () => void) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const run = async () => {
    setBusy(true); setFailed(false)
    try { await send(); onChanged() } catch { setFailed(true) } finally { setBusy(false) }
  }
  return { busy, failed, run }
}

/** The person turned it off, or it could not be taken into use when it arrived. */
function NotInUse({ page, onChanged }: { page: LibraryPage; onChanged: () => void }) {
  const { t, i18n } = useTranslation('saiShell')
  const run = stagedRunId(page.id)
  const activate = useSend(() => runtimeActivateStaged(run ?? ''), onChanged)
  if (!run && !page.off) return null
  if (page.personal) return <p className="why" data-testid="v85-source-personal">{t('library.src.personalNote')}</p>
  return <>
    {page.newer
      ? <p className="why" data-testid="v85-source-older">{t('library.src.olderNote')} <Link data-go={sourceRoute(page.newer)}>{t('library.src.openNewest')}</Link></p>
      : <p className="why">{t(page.off ? 'library.src.offNote' : 'library.src.stagedNote')}</p>}
    {!page.newer && Boolean(page.same_text?.length) && <p className="why" data-testid="v85-source-same-text">{t('library.src.sameTextInUse')}{page.same_text?.map((one, n) => <Fragment key={one.id}>
      {n > 0 && t('library.listSep')}<Link data-go={sourceRoute(one.id)}>{one.imported_at
        ? t('library.src.copyRow', { title: one.title, date: new Date(one.imported_at).toLocaleDateString(i18n.language, { dateStyle: 'medium' }) })
        : one.title}</Link></Fragment>)}</p>}
    {run && (!page.newer || page.beside) && <div className="opts"><Button variant={page.off ? 'primary' : undefined} data-testid="v85-activate-open" disabled={activate.busy} onClick={() => void activate.run()}>
      {t(page.off ? 'library.src.turnOn' : 'library.src.activateThis')}</Button></div>}
    {activate.failed && <p className="lerr" role="alert">{t('library.src.activateFailed')}</p>}
  </>
}

function Organised({ page, onChanged }: { page: LibraryPage; onChanged: () => void }) {
  const { t, i18n } = useTranslation('saiShell')
  const retry = useSend(() => runtimeAutoGrowthRetry(page.id), onChanged)
  const auto = page.auto_growth
  if (!auto) return null
  const steps = [auto.refine, auto.growth, ...(auto.organize ? [auto.organize] : [])]
  const stuck = [auto.refine, auto.growth].find((s) => s.state === 'uncertain' || s.state === 'failed')
  const pending = steps.find((s) => s.state === 'pending')
  const why = stuck ?? pending ?? auto.refine
  const state = stuck ? 'stuck' : pending ? (pending.reason ? 'waiting' : 'working') : auto.refine.state === 'done' || auto.refine.reason === 'as_is' ? 'done' : 'not'
  const reason = why.reason ?? (state === 'not' ? 'before_switch' : null)
  const toSettings = reason && !why.until && !stuck && state !== 'working' && !ABOUT_THE_SOURCE.has(reason)
  const startOnly = state === 'done' && auto.growth.reason === 'start_only'
  const parts = auto.growth.parts
  const unplaced = state === 'done' && !page.primary_region && auto.organize?.state === 'done'
  return <>
    <p className="why" role="status" data-testid="v85-auto" data-state={state} data-reason={reason || ''}>
      {t(`autoGrowth.page.${state}`)}
      {reason && autoGrowthReason(t, i18n.language, { reason, until: why.until })}
      {parts && t('autoGrowth.page.parts', { read: parts.read, count: parts.total })}
      {unplaced && t(auto.organize?.reason === 'new_region' ? 'autoGrowth.page.newRegion' : 'autoGrowth.page.unplaced')}
      {startOnly && t('autoGrowth.reason.start_only')}
      {(toSettings || startOnly) && <>{' '}<Link data-go="doc:settings">{t('autoGrowth.page.toSettings')}</Link></>}
    </p>
    {stuck && <div className="opts"><Button data-testid="v85-auto-retry" disabled={retry.busy} onClick={() => void retry.run()}>{t('autoGrowth.retry')}</Button></div>}
    {retry.failed && <p className="lerr" role="alert">{t('autoGrowth.retryFailed')}</p>}
  </>
}

/** Reasons that no setting changes. */
const ABOUT_THE_SOURCE = new Set(['before_switch', 'source_deleted', 'source_replaced', 'source_not_active', 'same_content', 'no_text', 'as_is'])
