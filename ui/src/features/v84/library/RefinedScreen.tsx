import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { Link } from '../../../components/Link'
import {
  runtimeLibraryRefined, runtimeLibraryRefinedDelete, type RefinedDocument, type RefinedParagraph,
} from '../../../lib/runtimeApi'
import { monthDay, routeKey } from './model'
import { Concepts } from './rows'

export function RemoveRefined({ id, onRemoved }: { id: string; onRemoved: (now: RefinedDocument | null) => void }) {
  const { t } = useTranslation('saiShell')
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const remove = async () => {
    setBusy(true); setFailed(false)
    try {
      const { refined } = await runtimeLibraryRefinedDelete(id)
      setAsking(false)
      window.dispatchEvent(new Event('sai:library'))
      onRemoved(refined)
    } catch { setFailed(true) } finally { setBusy(false) }
  }
  if (!asking) return <Button variant="text" data-testid="v85-refined-remove" onClick={() => setAsking(true)}>{t('library.src.removeRefined')}</Button>
  return (
    <span className="lkeep lask" role="group" data-testid="v85-refined-remove-confirm">
      <span>{t('library.src.removeRefinedAsk')}</span>
      <Button data-testid="v85-refined-remove-yes" disabled={busy} onClick={() => void remove()}>{t('library.src.removeRefinedYes')}</Button>
      <Button variant="text" disabled={busy} onClick={() => setAsking(false)}>{t('library.cancel')}</Button>
      {failed && <span className="lerr" role="alert">{t('library.src.removeRefinedFailed')}</span>}
    </span>
  )
}

const removedRefined = new Map<string, string>()

export function RefinedScreen({ refinedId }: { refinedId: string | null }) {
  const { t } = useTranslation('saiShell')
  const [doc, setDoc] = useState<RefinedDocument | null>(null)
  const [failed, setFailed] = useState(false)
  const [openRef, setOpenRef] = useState<number | null>(null)
  const [, setRemoved] = useState(false)

  useEffect(() => {
    if (!refinedId || removedRefined.has(refinedId)) return
    let live = true
    setFailed(false)
    runtimeLibraryRefined(refinedId).then((next) => { if (live) setDoc(next) }, () => { if (live) setFailed(true) })
    return () => { live = false }
  }, [refinedId])

  if (!refinedId) return <p className="lnone" role="alert">{t('library.src.refinedNotFound')}</p>
  const removedFrom = removedRefined.get(refinedId)
  if (removedFrom !== undefined) {
    return (
      <div data-testid="v85-refined-removed">
        <div className="over">{t('library.paneLibrary')} · {t('library.crumb.refined')}</div>
        <p className="why" role="status">{t('library.src.removedRefined')}</p>
        {removedFrom && <div className="opts"><Button data-go={`src:${routeKey(removedFrom)}`}>{t('library.src.seeOriginal')}</Button></div>}
      </div>
    )
  }
  if (failed) return <p className="lnone" role="alert">{t('library.failed')}</p>
  if (!doc) return <p className="lnone" role="status">{t('library.src.refinedLoading')}</p>

  const sourceId = doc.sources?.[0]?.id || doc.source_id || ''
  const sections = doc.body?.sections ?? []
  const paras = doc.body?.paragraphs ?? []
  const points = doc.key_points ?? []
  const refs = doc.references ?? []
  const omitted = doc.omitted ?? []
  const cite = (n: number) => (
    <Link key={`c${n}`} data-testid={`v85-cite-${n}`} onClick={() => setOpenRef(n)}>[{n}]</Link>
  )
  const marked = ({ text, citations }: RefinedParagraph) => {
    const marks = citations.map((n) => `[${n}]`).join('')
    return marks && text.endsWith(marks) ? <>{text.slice(0, -marks.length)}{citations.map(cite)}</> : text
  }
  const insuf = (label?: string) => label === 'INSUFFICIENT' && <em> {t('library.src.insufficient')}</em>
  const unit = (u: RefinedParagraph & { place?: string[] }, key: number) => (
    <li key={key} className={u.label === 'INSUFFICIENT' ? 'insuf' : undefined}>{!!u.place?.length && <b>{u.place.join(' › ')}：</b>}{u.text} {u.citations.map(cite)}{insuf(u.label)}</li>
  )

  return (
    <div data-testid="v85-refined-page" data-refined-id={doc.id}>
      <div className="over">{t('library.paneLibrary')} · {t('library.crumb.refined')}</div>
      <h1 className="ttl">{t('library.src.refinedTitle')}</h1>
      <div className="meta">
        {doc.provider}{doc.model ? ` · ${doc.model}` : ''}{doc.at ? ` · ${monthDay(doc.at)}` : ''}
        {doc.stale ? ` · ${t('library.src.refineStale')}` : ''}
        {doc.partial ? ` · ${t('library.src.refinePartial')}` : ''}
      </div>
      {doc.mode === 'as_is' && <p className="why" data-testid="v85-refined-as-is">{t('library.src.asIsNote')}</p>}
      {doc.stale && (
        <div className="opts" data-testid="v85-refined-stale">
          {sourceId && <Button data-testid="v85-refined-again" data-go={`src:${routeKey(sourceId)}`}>{t('library.src.reRefine')}</Button>}
          <RemoveRefined id={doc.id} onRemoved={() => { removedRefined.set(refinedId, sourceId); setRemoved(true) }} />
        </div>
      )}
      <div className="libacts">
        {sourceId && (
          <Button variant="primary" data-testid="v85-refined-see-original" data-go={`src:${routeKey(sourceId)}`}>
            {t('library.src.seeOriginal')}
          </Button>
        )}
      </div>
      {points.length > 0 && (
        <section className="sec" data-testid="v85-refined-points">
          <h3>{t('library.src.keyPoints')}</h3>
          <ul className="rlist">{points.map(unit)}</ul>
        </section>
      )}
      <section className="sec" data-testid="v85-refined-body">
        <h3>{t('library.src.refinedBody')}</h3>
        {!sections.length && !paras.length && <p className="lnone">{t('library.src.refinedEmpty')}</p>}
        {sections.map((s, i) => (
          <div key={i} className="rsec" data-testid="v85-refined-section">
            {s.heading && (s.under
              ? <h5>{s.heading}{insuf(s.label)}</h5>
              : <h4>{sections[i - 1]?.under === s.heading ? t('library.src.headingContinued', { heading: s.heading }) : s.heading}{insuf(s.label)}</h4>)}
            {s.heading_from === 'source' && !s.blocks.length && sections[i + 1]?.under !== s.heading
              && <p className="lnone">{t('library.src.headingOnly')}</p>}
            {s.blocks.map((b, j) => {
              if (b.kind === 'list') {
                const items = b.items.map(unit)
                return b.ordered
                  ? <ol key={j} className="rlist" data-testid="v85-refined-list">{items}</ol>
                  : <ul key={j} className="rlist" data-testid="v85-refined-list">{items}</ul>
              }
              if (b.kind === 'table') {
                const row = (r: (typeof b.rows)[number], k: number, Cell: 'th' | 'td') => (
                  <tr key={k} className={r.label === 'INSUFFICIENT' ? 'insuf' : undefined}>
                    {r.cells.map((c, x) => <Cell key={x}>{c}{x === r.cells.length - 1 && <> {r.citations.map(cite)}{insuf(r.label)}</>}</Cell>)}
                  </tr>
                )
                return (
                  <div key={j} className="rtable">
                    <table data-testid="v85-refined-table">
                      {b.header_rows > 0 && <thead>{b.rows.slice(0, b.header_rows).map((r, k) => row(r, k, 'th'))}</thead>}
                      <tbody>{b.rows.slice(b.header_rows).map((r, k) => row(r, k, 'td'))}</tbody>
                    </table>
                  </div>
                )
              }
              return <p key={j} className={b.label === 'INSUFFICIENT' ? 'ess insuf' : 'ess'}>{marked(b)}{insuf(b.label)}</p>
            })}
          </div>
        ))}
        {paras.map((p, i) => (
          <p key={i} className={p.label === 'INSUFFICIENT' ? 'ess insuf' : 'ess'}>{marked(p)}{insuf(p.label)}</p>
        ))}
      </section>
      {!!doc.concepts?.length && (
        <section className="sec" data-testid="v85-refined-concepts">
          <h3>{t('library.src.grown')}</h3>
          <div className="lchips"><Concepts concepts={doc.concepts} /></div>
        </section>
      )}
      <section className="sec" data-testid="v85-refined-notes">
        <h3>{t('library.src.editorNotes')}</h3>
        <p className="lnone">{t('library.src.noEditorNotes')}</p>
      </section>
      <section className="sec" data-testid="v85-refined-refs">
        <h3>{t('library.src.references')}</h3>
        <ol className="lrev">
          {refs.map((r) => (
            <li key={r.n} className={openRef === r.n ? 'cur' : ''} id={`ref-${r.n}`}>
              <b>[{r.n}]</b> <span>{r.text}</span>
            </li>
          ))}
        </ol>
      </section>
      <section className="sec" data-testid="v85-refined-omitted">
        <h3>{t('library.src.omitted')}</h3>
        {omitted.length
          ? <ul className="lrev">{omitted.map((o) => <li key={o.segment_id}><span>{o.text}</span></li>)}</ul>
          : <p className="lnone">{t('library.src.noOmitted')}</p>}
      </section>
    </div>
  )
}
