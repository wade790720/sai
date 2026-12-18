import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { Link } from '../../../components/Link'
import {
  runtimeLibraryRefined, runtimeLibraryRefinedDelete, runtimeLibrarySource, runtimeProviders,
  type RefinedDocument, type RefinedParagraph, type RefinedSection,
} from '../../../lib/runtimeApi'
import { monthDay, routeKey } from './model'
import { OriginalMarkdown } from './OriginalMarkdown'
import { Concepts } from './rows'

// The subscription stores this when Settings named no model. It is not a display name.
const HIDDEN_MODEL = 'codex-default'

function withoutSelfMarks(text: string, citations: number[]): string {
  const marks = citations.map((n) => `[${n}]`).join('')
  return marks && text.endsWith(marks) ? text.slice(0, -marks.length).trimEnd() : text
}

function markdownList(ordered: boolean, items: RefinedParagraph[]): string {
  return items.map((item, i) => {
    const prefix = ordered ? `${i + 1}. ` : '- '
    const text = withoutSelfMarks(item.text, item.citations)
    return text.split('\n').map((line, k) => (k === 0 ? prefix + line : `${' '.repeat(prefix.length)}${line}`)).join('\n')
  }).join('\n')
}

function markdownTable(headerRows: number, rows: { cells: string[] }[]): string {
  if (!rows.length) return ''
  const width = Math.max(...rows.map((r) => r.cells.length))
  const cell = (value: string) => value.replace(/\|/g, '\\|').replace(/\n/g, ' ')
  const line = (cells: string[]) => `| ${Array.from({ length: width }, (_, i) => cell(cells[i] ?? '')).join(' | ')} |`
  const head = headerRows > 0 ? rows[0].cells : Array.from({ length: width }, () => '')
  const body = rows.slice(headerRows > 0 ? headerRows : 0)
  const sep = `| ${Array.from({ length: width }, () => '---').join(' | ')} |`
  return [line(head), sep, ...body.map((r) => line(r.cells))].join('\n')
}

// as_is keeps the source Markdown inside the block text.
function asIsMarkdown(sections: RefinedSection[], paragraphs: RefinedParagraph[]): string {
  if (!sections.length) return paragraphs.map((p) => withoutSelfMarks(p.text, p.citations)).filter((t) => t.trim()).join('\n\n')
  const chunks: string[] = []
  for (const s of sections) {
    if (s.heading) chunks.push(`${s.under ? '###' : '##'} ${s.heading}`)
    for (const b of s.blocks) {
      if (b.kind === 'list') chunks.push(markdownList(b.ordered, b.items))
      else if (b.kind === 'table') chunks.push(markdownTable(b.header_rows, b.rows))
      else chunks.push(withoutSelfMarks(b.text, b.citations))
    }
  }
  return chunks.filter((c) => c.trim()).join('\n\n')
}

function providerName(provider: string | null, model: string | null, cards: { id: string; label: string }[] | null): string {
  if (!provider || !cards) return ''
  const label = cards.find((c) => c.id === provider)?.label
  if (!label) return ''
  const shown = model && model !== HIDDEN_MODEL ? model : ''
  return shown ? `${label} · ${shown}` : label
}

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
  const [titleFor, setTitleFor] = useState<{ id: string; title: string } | null>(null)
  const [cards, setCards] = useState<{ id: string; label: string }[] | null>(null)
  const sourceId = doc?.sources?.[0]?.id || doc?.source_id || ''

  useEffect(() => {
    if (!refinedId || removedRefined.has(refinedId)) return
    let live = true
    runtimeLibraryRefined(refinedId).then((next) => { if (live) setDoc(next) }, () => { if (live) setFailed(true) })
    return () => { live = false }
  }, [refinedId])

  useEffect(() => {
    if (!sourceId) return
    let live = true
    runtimeLibrarySource(sourceId).then(
      (page) => { if (live) setTitleFor({ id: sourceId, title: page.title || '' }) },
      () => { if (live) setTitleFor({ id: sourceId, title: '' }) },
    )
    return () => { live = false }
  }, [sourceId])

  useEffect(() => {
    if (!doc?.provider) return
    let live = true
    runtimeProviders().then(
      (view) => {
        if (!live) return
        setCards((view.providers ?? []).map((c) => ({ id: c.id, label: c.label })))
      },
      () => { if (live) setCards([]) },
    )
    return () => { live = false }
  }, [doc?.provider])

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

  const sourceTitle = titleFor?.id === sourceId && titleFor.title ? titleFor.title : null
  const asIs = doc.mode === 'as_is'
  const sections = doc.body?.sections ?? []
  const reading = asIs ? asIsMarkdown(sections, doc.body?.paragraphs ?? []) : ''
  const paras = doc.body?.paragraphs ?? []
  const points = doc.key_points ?? []
  const refs = doc.references ?? []
  const omitted = doc.omitted ?? []
  const cite = (n: number) => (
    asIs ? null : <Link key={`c${n}`} data-testid={`v85-cite-${n}`} onClick={() => setOpenRef(n)}>[{n}]</Link>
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
      {sourceTitle && <h1 className="ttl" data-testid="v85-refined-title">{sourceTitle}</h1>}
      <div className="meta" data-testid="v85-refined-meta">
        {[
          providerName(doc.provider, doc.model, cards),
          doc.at ? monthDay(doc.at) : '',
          doc.stale ? t('library.src.refineStale') : '',
          doc.partial ? t('library.src.refinePartial') : '',
        ].filter(Boolean).join(' · ')}
      </div>
      {asIs && <p className="why" data-testid="v85-refined-as-is">{t('library.src.asIsNote')}</p>}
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
      {asIs ? (
        <div className="rread" data-testid="v85-refined-body">
          {reading ? <OriginalMarkdown content={reading} /> : <p className="lnone">{t('library.src.refinedEmpty')}</p>}
        </div>
      ) : (
      <section className="sec" data-testid="v85-refined-body">
        <h3>{t('library.src.refinedBody')}</h3>
        {!sections.length && !paras.length && <p className="lnone">{t('library.src.refinedEmpty')}</p>}
        {sections.map((s, i) => (
          <div key={i} className="rsec" data-testid="v85-refined-section">
            {s.heading && (s.under
              ? <h5>{s.heading}{insuf(s.label)}</h5>
              : <h4>{sections[i - 1]?.under === s.heading ? t('library.src.headingContinued', { heading: s.heading }) : s.heading}{insuf(s.label)}</h4>)}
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
      )}
      {!!doc.concepts?.length && (
        <section className="sec" data-testid="v85-refined-concepts">
          <h3>{t('library.src.grown')}</h3>
          <div className="lchips"><Concepts concepts={doc.concepts} /></div>
        </section>
      )}
      {!asIs && refs.length > 0 && (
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
      )}
      {omitted.length > 0 && (
        <section className="sec" data-testid="v85-refined-omitted">
          <h3>{t('library.src.omitted')}</h3>
          <ul className="lrev">{omitted.map((o) => <li key={o.segment_id}><span>{o.text}</span></li>)}</ul>
        </section>
      )}
    </div>
  )
}
