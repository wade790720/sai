import { useCallback, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeClaimAct, type ClaimAction, type Portrait, type PortraitSection } from '../../../lib/runtimeApi'
import { MoreHorizontal } from 'lucide-react'
import { Badge } from '../../../components/Badge'
import { Button } from '../../../components/Button'
import { Menu } from '../../../components/Menu'
import { Textarea } from '../../../components/Textarea'
import { PALETTES, readTheme } from '../shell/orbitTheme'
import { useToast } from '../../../components/Toast'
import { claimErrorKey, LAYERS, loadSelfModel, PERIODS, type SelfModel, type Statement } from './claims'
import { Evidence } from './Evidence'
import { ITEM_BADGE, itemBadge, localDate } from './model'
import { importOrigin, ItemOrigin } from './ReviewView'
import { PortraitArticle } from './PortraitArticle'
import { ChangeList, sourceLine, type Act } from './changes'
import '../growth/growth.css'
import './selfDocument.css'

/**
 * 「Sai 認識的你」, the first tab of 關於你: the article Sai writes (ADR-120), each section followed by the claims it
 * rests on (依據), then every other claim, grouped by layer, category and time. The person confirms, corrects,
 * crosses out or puts away each claim.
 */
export function SelfModelView({ onStart, onOpenNote, onOpenSettings }: { onStart?: () => void; onOpenNote?: () => void; onOpenSettings?: () => void }) {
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
      toast(t(fail ?? claimErrorKey(e)), 'error')
      await reload()
      return false
    }
  }, [reload, t, toast])

  const pal = PALETTES[readTheme()]
  const [portrait, setPortrait] = useState<Portrait | null>(null)
  const all = model?.statements
  const cited = useMemo(() => new Set(portrait?.sections.flatMap((s) => s.items) ?? []), [portrait])
  // Claims a section cites sit under that section; the rest stay below, as 其他依據.
  const statements = useMemo(() => (all ?? []).filter((s) => !s.item || !cited.has(s.item.id)), [all, cited])
  const basis = useCallback((section: PortraitSection) => {
    const mine = (all ?? []).filter((s) => s.item && section.items.includes(s.item.id))
    return mine.length > 0 && (
      <div className="sn-portrait-basis">
        <h4>{t('portrait.basisTitle')}</h4>
        <ul className="sn-self-items">{mine.map((s) => <StatementRow key={s.claim.id} statement={s} act={act} />)}</ul>
      </div>
    )
  }, [all, act, t])

  return (
    <div className="sn-g sn-self sn-self-model" style={{ ['--ce' as string]: pal.memory }}>
      <header className="sn-g-head sn-self-head">
        <div>
          <p>{t('model.subtitle')}</p>
        </div>
        {model && (
          <div className="sn-g-actions">
            <Button aria-expanded={showChanges} onClick={() => setShowChanges((s) => !s)}>{t('model.changes')}</Button>
          </div>
        )}
      </header>

      {failed && <p className="sn-g-empty" role="alert">{t('loadFailed')}</p>}
      {!model && !failed && <p className="sn-g-empty">{t('loading')}</p>}
      {model && showChanges && <ChangeList changes={model.doc.changes} />}

      <PortraitArticle basis={basis} onOpenNote={onOpenNote} onOpenSettings={onOpenSettings} onStart={onStart} onChange={reload} onPortrait={setPortrait} />

      {model && portrait && statements.length > 0 && <h2 className="sn-portrait-rest">{t('portrait.otherBasis')}</h2>}

      {model && statements.length > 0 && LAYERS.map(({ layer, categories }) => {
        const shown = categories.filter((c) => statements.some((s) => s.category === c))
        if (shown.length === 0 && layer === 'other') return null
        return (
          <section key={layer} className="sn-self-layer" aria-label={t(`model.layer.${layer}`)}>
            <h2>{t(`model.layer.${layer}`)}</h2>
            {shown.length === 0 && <p className="sn-g-empty">{t(`model.layerEmpty.${layer}`)}</p>}
            {shown.map((category) => {
              const mine = statements.filter((s) => s.category === category)
              return (
                <section key={category} className="sn-g-card sn-self-sec" aria-label={ts(`category.${category}`)}>
                  <h3>{ts(`category.${category}`)}</h3>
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
  const run = (action: ClaimAction, done: string, text?: string) =>
    act(() => runtimeClaimAct(claim.id, action, claim.version, text), done)
  const badge = item ? itemBadge(item) : claim.status === 'candidate' ? 'inferred' : 'confirmed'

  if (editing !== null) return (
    <li className="sn-self-item">
      <form onSubmit={(e) => { e.preventDefault(); void run('correct', 'item.corrected', editing.trim()).then((ok) => ok && setEditing(null)) }}>
        <label className="sn-self-field">{t('item.contentField')}
          <Textarea className="sn-self-input" rows={3} autoFocus value={editing} onChange={(e) => setEditing(e.target.value)} />
        </label>
        <div className="sn-g-actions">
          <Button type="submit" variant="primary" disabled={!editing.trim()}>{t('item.save')}</Button>
          <Button variant="text" onClick={() => setEditing(null)}>{t('item.cancel')}</Button>
        </div>
      </form>
    </li>
  )

  return (
    <li className="sn-self-item" data-claim-id={claim.id}>
      <div className="sn-g-prop-top">
        <b>{claim.text}</b>
        <Badge {...ITEM_BADGE[badge]}>{t(`item.badge.${badge}`)}</Badge>
      </div>
      {item && (importOrigin(item) ? <ItemOrigin item={item} />
        : <p className="sn-g-meta">{sourceLine(t, item.source)}{item.created_at && ` · ${t('review.createdAt', { date: localDate(item.created_at) })}`}</p>)}
      {item && <Evidence source={item.source} />}
      <div className="sn-g-actions">
        {claim.status === 'candidate' && <Button variant="primary" onClick={() => void run('confirm', 'review.confirmed')}>{t('review.confirm')}</Button>}
        <Button onClick={() => setEditing(claim.text)}>{t('review.rewrite')}</Button>
        {/* 劃掉 and 收起來 sit in 「⋯」 so the row stays one line at 1024 with 32px buttons. */}
        <Menu icon label={t('item.actions', { title: claim.text })} items={[
          { key: 'reject', label: t('review.notMe'), onSelect: () => void run('reject', 'claim.rejected') },
          { key: 'archive', label: t('review.putAway'), onSelect: () => void run('archive', 'item.archived') },
        ]}>
          <MoreHorizontal size={16} aria-hidden="true" />
        </Menu>
      </div>
    </li>
  )
}
