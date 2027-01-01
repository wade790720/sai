import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Badge } from '../../../components/Badge'
import { Button } from '../../../components/Button'
import { Checkbox } from '../../../components/Checkbox'
import { Link } from '../../../components/Link'
import { RowButton } from '../../../components/RowButton'
import { whereTo } from '../../../lib/engineName'
import { runtimeEssence, runtimeEssenceReach, runtimeEssenceSaved, runtimeRenameRegion, runtimeStanding, RuntimeHttpError, type EssenceReach, type EssenceResult, type StandingState } from '../../../lib/runtimeApi'
import { arrivedAtEssence } from './arrival'
import { ModelSwitchLines } from '../../sai-home/chat/ModelSwitchLines'
import { quoteLocator, reasonKey } from '../../sai-home/knowledge/library/model'
import { EVIDENCE, byFolder, essenceCallCeiling, findPlace, inPlace, monthDay, placeName, regionsOf, sourceRoute } from './model'
import { EssenceProse } from './EssenceProse'
import { Handbook } from './Handbook'
import { SummaryVersions, TopicClaims } from './TopicReview'
import type { LibraryContext } from './LibraryScreens'
import { RenameTitle } from './RenameTitle'
import { KeepPlaceAsIs, Loading, SourceRows } from './rows'
import { StandingPaused } from './Standing'

export function RegionScreen({ placeKey, ctx }: { placeKey: string | null; ctx: LibraryContext }) {
  const { t } = useTranslation('saiShell')
  const { lib, atlas } = ctx
  const [made, setMade] = useState(0)
  if (!lib.tree || !lib.sources) return <Loading failed={lib.failed} onRetry={lib.refresh} />
  const place = findPlace(lib.tree, placeKey)
  if (!place) return <><div className="over">{t('library.paneLibrary')}</div><p className="lnone" role="alert">{t('library.region.notFound')}</p><Link data-go="doc:lib">{t('library.region.back')}</Link></>
  const list = inPlace(lib.sources, place.region, new Set(lib.tree.regions.map((g) => g.region.id)))
  const active = list.filter((s) => s.active).length
  const cited = list.reduce((n, s) => n + s.citation_count, 0)
  const regions = regionsOf(lib.tree)
  const name = placeName(t, place)

  return (
    <div data-testid="v85-lib-region-page" data-region-id={place.region?.id ?? ''}>
      {place.region
        ? <RenameTitle key={place.region.id} name={name} maxLength={40} note={place.group.nameFromPersonal ? t('library.region.nameFromPersonal') : undefined}
            save={(next) => runtimeRenameRegion(place.region?.id ?? '', next)} onRenamed={() => window.dispatchEvent(new Event('sai:library'))} />
        : <h1 className="ttl">{name}</h1>}
      <div className="meta">{t('library.count.sourcesFull', { count: list.length })} · {active === list.length ? t('library.region.allActive') : t('library.region.someActive', { count: active })} · {t('library.region.cited', { count: cited })}</div>
      {place.region && atlas.has(place.region.id) && <div className="libacts"><Link data-testid="v85-region-on-map" data-go={`district:${place.region.id}`}>{t('library.region.onMap')}</Link></div>}
      {!place.region && list.length > 0 && <div className="libacts"><Link data-testid="v85-region-reorg-open" data-go="doc:reorg">{t('library.reorg')}</Link></div>}
      {!place.region && <p className="why" data-testid="v85-unplaced-no-record">{t('library.region.unplacedNoRecord')}</p>}
      <section className="sec" data-n="lsrcs">
        <h3>{t('library.region.sourcesHeading')}</h3>
        {!list.length && <p className="lnone">{t('library.region.noSources')}</p>}
        <KeepPlaceAsIs list={list} />
        {place.region
          ? <SourceRows list={list} regions={regions} onMoved={lib.refresh} />
          : byFolder(list).map(({ folder, sources: rows }) => (
            <div key={folder} className="lfolder" data-testid="v85-lib-folder" data-folder={folder}>
              <p className="dom">{folder || t('library.noFolder')} <span className="n">{t('library.count.sources', { count: rows.length })}</span></p>
              <SourceRows list={rows} regions={regions} onMoved={lib.refresh} />
            </div>
          ))}
      </section>
      {place.region && <Handbook regionId={place.region.id} ctx={ctx} onMade={() => setMade((n) => n + 1)} />}
      {place.region && <Essence regionId={place.region.id} placeKey={place.key} count={list.length} ctx={ctx} />}
      {place.region && <RegionRecord regionId={place.region.id} ctx={ctx} made={made} />}
    </div>
  )
}

/** `made`: handbook runs that ended on this page. Each may have written claims, so the lists are read again. */
function RegionRecord({ regionId, ctx, made }: { regionId: string; ctx: LibraryContext; made: number }) {
  const { i18n } = useTranslation('saiShell')
  const at = ctx.lib.essences.get(regionId)?.at ?? undefined
  const stamp = made ? `${at ?? ''}#${made}` : at
  return <>
    <SummaryVersions regionId={regionId} language={i18n.language} stamp={stamp} />
    <TopicClaims regionId={regionId} title={(id) => ctx.lib.source(id)?.title ?? id} stamp={`${stamp ?? ''}|${ctx.lib.tree?.unreadFiles?.join() ?? ''}`} />
  </>
}

type Ess = EssenceResult | null

function Essence({ regionId, placeKey, count, ctx }: { regionId: string; placeKey: string; count: number; ctx: LibraryContext }) {
  const { t, i18n } = useTranslation('saiShell')
  const { lib } = ctx
  const saved = lib.essences.get(regionId)
  const [essence, setEssence] = useState<Ess | undefined>(saved)
  const [asking, setAsking] = useState(false)
  const [agree, setAgree] = useState(false)
  const [needAgree, setNeedAgree] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState<Set<number>>(() => new Set())
  const [left, setLeft] = useState<{ id: string; title?: string }[]>([])
  const section = useRef<HTMLElement>(null)
  useLayoutEffect(() => {
    if (section.current && arrivedAtEssence(placeKey)) section.current.scrollIntoView?.({ block: 'start' })
  }, [placeKey, essence, busy])

  useEffect(() => {
    let live = true
    runtimeEssenceSaved({ region_id: regionId, language: i18n.language })
      .then((found) => { if (live) setEssence(found) }, () => { if (live) setEssence((prev) => prev ?? null) })
    return () => { live = false }
  }, [regionId, i18n.language])

  const [standing, setStanding] = useState<StandingState | null>(null)
  const [reach, setReach] = useState<EssenceReach | null>(null)
  const readReach = async () => setReach(await runtimeEssenceReach().catch(() => null))
  const title = (id: string) => lib.source(id)?.title ?? t('library.reorgNoTitle')
  const run = async (covered = false) => {
    if (!covered && !agree) { setNeedAgree(true); return }
    setBusy(true); setError(null); setAsking(false)
    try {
      const result = await runtimeEssence({ region_id: regionId, language: i18n.language, ...(covered ? { standing: true } : { egress_hosts: reach?.egress_hosts ?? [] }) })
      if (result.error === 'standing_stopped') window.dispatchEvent(new Event('sai:library'))
      // The grant went off, or covers none of these sources: this run asks for its own consent.
      if (covered && (result.error === 'standing_off' || result.error === 'standing_uncovered')) { setStanding(null); setAsking(true); return }
      setLeft(result.unread ?? [])
      if (!result.ok || !Array.isArray(result.logic) || result.logic.length === 0) { setError(result.error || 'failed'); return }
      const next = { ...result, stale: false }
      setEssence(next)
      lib.setEssence(regionId, next)
    } catch (err) {
      const changed = err instanceof RuntimeHttpError && err.code === 'consent_mismatch'
      if (changed) { await readReach(); setAsking(true) }
      setError(changed ? 'consent_mismatch' : 'failed')
    } finally {
      setBusy(false); setAgree(false)
    }
  }
  // The standing grant, read on the press: on, the run starts at once; paused, one line says why instead of a consent.
  const ask = async () => {
    const [now] = await Promise.all([runtimeStanding().catch(() => null), readReach()])
    setStanding(now)
    if (now?.on && !now.paused) void run(true)
    else setAsking(true)
  }
  const consent = standing?.on && standing.paused ? (
    <div>
      <StandingPaused problem={standing.problem} />
      <div className="opts"><Button variant="text" onClick={() => setAsking(false)}>{t('library.cancel')}</Button></div>
    </div>
  ) : !reach ? (
    <div className="lconsent" data-testid="v85-essence-no-reach">
      <p className="lerr" role="alert">{t('library.ess.noReach')} <Link onClick={() => void readReach()}>{t('library.retry')}</Link></p>
      <div className="opts"><Button variant="text" onClick={() => setAsking(false)}>{t('library.cancel')}</Button></div>
    </div>
  ) : (
    <div className="lconsent" data-testid="v85-essence-consent">
      <small>{whereTo(reach.local)}</small>
      <p data-testid="v85-essence-consent-body">{t('library.ess.consentBody', { count, calls: essenceCallCeiling(count) })}</p>
      <label className="tg"><Checkbox data-testid="v85-essence-agree" checked={agree} onChange={(on) => { setAgree(on); setNeedAgree(false) }} /> {t('library.ess.agree')}</label>
      {needAgree && <p className="lerr" role="alert">{t('library.ess.needAgree')}</p>}
      <div className="opts">
        <Button variant="primary" data-testid="v85-essence-go" onClick={() => void run()}>{t('library.ess.send')}</Button>
        <Button variant="text" onClick={() => { setAsking(false); setAgree(false); setNeedAgree(false) }}>{t('library.cancel')}</Button>
      </div>
    </div>
  )
  const err = error && <p className="lerr" data-testid="v85-essence-error" data-error={error} role="alert">{t([`library.essenceError.${error}`, 'library.essenceFailed'])}</p>
  const has = essence && essence.logic?.length > 0
  const unreadRows = left.length ? left : (essence?.unread ?? [])
  const unreadNote = unreadRows.length > 0
    ? <p className="why" data-testid="v85-essence-unread">{t('library.ess.unread', { titles: unreadRows.map((row) => row.title || t('library.reorgNoTitle')).join(i18n.language.startsWith('en') ? ', ' : '、') })}</p>
    : null
  const coverage = essence && typeof essence.chars_total === 'number'
    ? <p className="why" data-testid="v85-essence-coverage">{t('library.ess.coverage', { read: essence.chars_read ?? 0, total: essence.chars_total })}</p>
    : null

  if (busy) return <section ref={section} className="sec" data-n="less"><h3>{t('library.ess.heading')}</h3><p className="lnone" role="status">{t('library.essenceRunning')}</p></section>
  if (essence === undefined) return null
  if (essence?.stale_reason === 'source_personal') return (
    <section ref={section} className="sec" data-n="less" data-testid="v85-essence">
      <h3>{t('library.ess.heading')}</h3>
      {!asking && (
        <div className="lstale" data-testid="v85-essence-personal">
          <p>{t(count > 0 ? 'library.ess.personalAgain' : 'library.ess.personalNote')}</p>
          {count > 0 && <Button onClick={() => void ask()}>{t('library.ess.again')}</Button>}
        </div>
      )}
      {err}
      {asking && consent}
    </section>
  )
  if (!has) return (
    <section ref={section} className="lone" data-n="less" data-testid="v85-essence">
      {!asking && count > 0 && <Button data-testid="v85-essence-ask" onClick={() => void ask()}>{t('library.ess.extract', { count })}</Button>}
      {err}
      {unreadNote}
      {asking && consent}
    </section>
  )
  const stale = Boolean(essence.stale)
  const at = monthDay(essence.at)
  return (
    <section ref={section} className="sec" data-n="less" data-testid="v85-essence">
      <h3>{t('library.ess.heading')}{at && ` · ${t('library.ess.extractedOn', { day: at })}`}</h3>
      {essence.question && <p className="why">{t('library.essenceQuestion', { question: essence.question })}</p>}
      {stale && !asking && (
        <div className="lstale" data-testid="v85-essence-stale">
          <p>{t('library.ess.staleNote')}</p>
          <Button onClick={() => void ask()}>{t('library.ess.again')}</Button>
        </div>
      )}
      {asking && consent}
      {err}
      {(essence.conflicts ?? []).map((c, i) => (
        <div key={`${i}:${c.about}`} className="lconf" data-n={i === 0 ? 'lconf' : undefined} data-testid="v85-essence-conflict" data-status={c.status}>
          <h4><i />{t('library.ess.conflictHead', { kind: c.status === 'CONFLICTED' ? t('library.evidence.conflicts') : t('library.evidence.UNCONFIRMED'), about: c.about })}</h4>
          {c.sides.map((side, j) => (
            <div key={`${side.source_id}:${j}`} className="lside">
              <b><Link data-go={sourceRoute(side.source_id, side.segment_id)}>{title(side.source_id)}</Link> · {side.position}</b>
              {side.quote && <blockquote>{t('library.quote', { text: side.quote })}</blockquote>}
              {!side.ok && <p className="why">{t(`library.evidence.reason.${reasonKey(side.reason)}`)}</p>}
            </div>
          ))}
          <p className="why">{c.status === 'CONFLICTED' ? t('library.ess.conflictSides') : t('library.ess.conflictUnconfirmed')}</p>
        </div>
      ))}
      {essence.summary && <EssenceProse text={essence.summary} dim={stale} />}
      {coverage}
      <ModelSwitchLines raw={essence.model_switches} className="why" />
      {unreadNote}
      <h4 className="lpoints">{t('library.ess.points')}</h4>
      <div className="llogic">
        {essence.logic.map((sentence, i) => {
          const ev = essence.evidence?.[i]
          const look = ev ? EVIDENCE[ev.label] : null
          const isOpen = open.has(i)
          return (
            <div key={`${i}:${sentence.text}`} className={`lsent${look ? ` k-${look.tone}` : ''}${isOpen ? ' open' : ''}`} data-testid="v85-essence-sentence" data-label={ev?.label ?? ''}>
              <RowButton aria-expanded={isOpen} onClick={() => setOpen((prev) => toggle(prev, i))}>
                <span className="lhead">
                  <span className="lsay">{look && <Badge className="lev" tone={look.tone === 'ok' ? 'accent' : 'neutral'} dashed={look.tone === 'pen'}>{t(look.labelKey)}</Badge>}{sentence.text}</span>
                  {sentence.source_ids.length > 0 && <span className="lsrc">{sentence.source_ids.map(title).join(' · ')}</span>}
                </span>
              </RowButton>
              <div className="lwhy">
                <small>{t('library.evidence.why')}</small>
                {ev && ev.checks.length > 0
                  ? ev.checks.map((check, j) => (
                    <blockquote key={`${check.source_id}:${j}`}>
                      <b>{title(check.source_id)}{quoteLocator(check, t) && ` · ${quoteLocator(check, t)}`}</b>
                      {check.quote ? t('library.quote', { text: check.quote }) : ''}
                      {!check.ok && (check.quote || ev.label !== 'INFERRED') && <em>{t(`library.evidence.reason.${reasonKey(check.reason)}`)}</em>}
                    </blockquote>
                  ))
                  : <p>{ev ? t('library.ess.noQuote') : t('library.ess.noBasis')}</p>}
                {look && <em>{t(look.hintKey)}</em>}
              </div>
            </div>
          )
        })}
      </div>
      {!stale && !asking && <div className="opts opts--after"><Button variant="text" data-testid="v85-essence-again" onClick={() => void ask()}>{t('library.ess.again')}</Button></div>}
    </section>
  )
}

function toggle(set: Set<number>, i: number) {
  const next = new Set(set)
  if (next.has(i)) next.delete(i)
  else next.add(i)
  return next
}
