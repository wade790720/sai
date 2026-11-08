import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimePersonalContextClaimAct, type PersonalContextClaimAction } from '../../../lib/runtimeApi'
import { PALETTES, readTheme } from '../shell/orbitTheme'
import { useToast } from '../shell/Toast'
import { claimErrorKey, LAYERS, loadSelfModel, PERIODS, type SelfModel, type Statement } from './claims'
import { Evidence } from './Evidence'
import { itemBadge, localDate } from './model'
import { importOrigin, ItemOrigin } from './ReviewView'
import { ChangeList, Narrative, sourceLine, type Act } from './SelfDocumentView'
import '../growth/growth.css'
import './selfDocument.css'

/**
 * 「Sai 眼中的你」: the layered self and goal model. Each sentence is a Personal Context claim, grouped by
 * layer, category and time, with its source; the person confirms, corrects, crosses out or puts it away.
 */
export function SelfModelView({ onStart }: { onStart?: () => void }) {
  const { t } = useTranslation('saiSelf')
  const { t: ts } = useTranslation('saiShell')
  const toast = useToast()
  const [model, setModel] = useState<SelfModel | null>(null)
  const [failed, setFailed] = useState(false)
  const [showChanges, setShowChanges] = useState(false)

  const reload = useCallback(() => loadSelfModel().then((m) => { setModel(m); setFailed(false) }, () => setFailed(true)), [])
  useEffect(() => { void reload() }, [reload])

  const act: Act = useCallback(async (run, done, fail) => {
    try {
      await run()
      if (done) toast(t(done))
      await reload()
      return true
    } catch (e) {
      toast(t(fail ?? claimErrorKey(e)))
      await reload()
      return false
    }
  }, [reload, t, toast])

  const pal = PALETTES[readTheme()]
  const route = model?.doc.route
  const routeLabel = !route ? t('narrative.routeNone')
    : t(route.external ? 'narrative.routeExternal' : 'narrative.route', { route: route.model ? `${route.provider} / ${route.model}` : route.provider })
  const statements = model?.statements ?? []

  return (
    <div className="sn-g sn-self sn-self-model" style={{ ['--ce' as string]: pal.memory }}>
      <header className="sn-g-head sn-self-head">
        <div>
          <h1>{t('model.title')}</h1>
          <p>{t('model.subtitle')}</p>
        </div>
        {model && (
          <div className="sn-g-actions">
            <button type="button" aria-expanded={showChanges} onClick={() => setShowChanges((s) => !s)}>{t('model.changes')}</button>
          </div>
        )}
      </header>

      {failed && <p className="sn-g-empty" role="alert">{t('loadFailed')}</p>}
      {!model && !failed && <p className="sn-g-empty">{t('loading')}</p>}
      {model && showChanges && <ChangeList changes={model.doc.changes} />}

      {model && statements.length === 0 && (
        <section className="sn-g-card">
          <p className="sn-g-empty">{t('model.empty')}</p>
          {onStart && <div className="sn-g-actions"><button type="button" className="primary" onClick={onStart}>{t('model.start')}</button></div>}
        </section>
      )}

      {model && statements.length > 0 && LAYERS.map(({ layer, categories }) => {
        const shown = categories.filter((c) => statements.some((s) => s.category === c))
        if (shown.length === 0 && layer === 'other') return null
        return (
          <section key={layer} className="sn-self-layer" aria-label={t(`model.layer.${layer}`)}>
            <h2>{t(`model.layer.${layer}`)}</h2>
            {shown.length === 0 && <p className="sn-g-empty">{t(`model.layerEmpty.${layer}`)}</p>}
            {shown.map((category) => {
              const section = model.doc.sections.find((s) => s.category === category)
              const mine = statements.filter((s) => s.category === category)
              return (
                <section key={category} className="sn-g-card sn-self-sec" aria-label={ts(`category.${category}`)}>
                  <h3>{ts(`category.${category}`)}</h3>
                  {section && (
                    <Narrative section={section} cited={mine.flatMap((s) => (s.item ? [{ id: s.item.id, title: s.claim.text }] : []))}
                      routeLabel={routeLabel} canGenerate={!!route} act={act} />
                  )}
                  {PERIODS.map((period) => {
                    const at = mine.filter((s) => s.period === period)
                    return at.length > 0 && (
                      <div key={period} className="sn-self-period">
                        <h4>{t(`model.period.${period}`)}</h4>
                        <ul className="sn-self-items">{at.map((s) => <StatementRow key={s.claim.id} statement={s} act={act} />)}</ul>
                      </div>
                    )
                  })}
                </section>
              )
            })}
          </section>
        )
      })}
    </div>
  )
}

/** One sentence. Only the person's own action changes it; the confidence number is never shown. */
function StatementRow({ statement: { claim, item }, act }: { statement: Statement; act: Act }) {
  const { t } = useTranslation('saiSelf')
  const [editing, setEditing] = useState<string | null>(null)
  const run = (action: PersonalContextClaimAction, done: string, text?: string) =>
    act(() => runtimePersonalContextClaimAct(claim.id, action, claim.version, text), done)
  const badge = item ? itemBadge(item) : claim.status === 'candidate' ? 'inferred' : 'confirmed'

  if (editing !== null) return (
    <li className="sn-self-item">
      <form onSubmit={(e) => { e.preventDefault(); void run('correct', 'item.corrected', editing.trim()).then((ok) => ok && setEditing(null)) }}>
        <label className="sn-self-field">{t('item.contentField')}
          <textarea className="sn-self-input" rows={3} autoFocus value={editing} onChange={(e) => setEditing(e.target.value)} />
        </label>
        <div className="sn-g-actions">
          <button type="submit" className="primary" disabled={!editing.trim()}>{t('item.save')}</button>
          <button type="button" onClick={() => setEditing(null)}>{t('item.cancel')}</button>
        </div>
      </form>
    </li>
  )

  return (
    <li className="sn-self-item" data-claim-id={claim.id}>
      <div className="sn-g-prop-top">
        <b>{claim.text}</b>
        <span className={`sn-g-chip ib-${badge}`}>{t(`item.badge.${badge}`)}</span>
      </div>
      {item && (importOrigin(item) ? <ItemOrigin item={item} />
        : <p className="sn-g-meta">{sourceLine(t, item.source)}{item.created_at && ` · ${t('review.createdAt', { date: localDate(item.created_at) })}`}</p>)}
      {item && <Evidence source={item.source} />}
      <div className="sn-g-actions">
        {claim.status === 'candidate' && <button type="button" className="primary" onClick={() => void run('confirm', 'review.confirmed')}>{t('review.confirm')}</button>}
        <button type="button" onClick={() => setEditing(claim.text)}>{t('review.rewrite')}</button>
        <button type="button" onClick={() => void run('reject', 'claim.rejected')}>{t('review.notMe')}</button>
        <button type="button" onClick={() => void run('archive', 'item.archived')}>{t('review.putAway')}</button>
      </div>
    </li>
  )
}
