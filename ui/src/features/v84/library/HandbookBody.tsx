import { Children, createContext, isValidElement, memo, useCallback, useContext, useMemo, type ComponentProps, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Info } from 'lucide-react'
import type { Components, ExtraProps } from 'react-markdown'
import { Badge } from '../../../components/Badge'
import { IconButton } from '../../../components/IconButton'
import { Link } from '../../../components/Link'
import type { HandbookCitation, HandbookDocument, HandbookPassage } from '../../../lib/runtimeApi'
import { blocksOf, isRemoved, isStructure, type HandbookBlock } from './handbookBlocks'
import { keepLeft, useKeptKey, useKeptText, useReturnToLeft } from './kept'
import { sourceRoute } from './model'
import { OriginalMarkdown } from './OriginalMarkdown'

interface Block { at: HandbookBlock['at']; /** The id of the open passage, or ''. */ open: string; onOpen: (id: string) => void; panel: (p: HandbookPassage) => ReactNode }
const BlockContext = createContext<Block | null>(null)

function useRow(node: ExtraProps['node'], ...kinds: HandbookPassage['kind'][]) {
  const block = useContext(BlockContext)
  const p = block?.at.get(node?.position?.start.line ?? 0)
  return block && p && kinds.includes(p.kind) ? { block, p, open: block.open === p.id } : null
}

function Why({ p, open, onOpen }: { p: HandbookPassage; open: boolean; onOpen: (id: string) => void }) {
  const { t } = useTranslation('saiShell')
  if (isRemoved(p)) return null
  return <span className="hbwhy"><IconButton label={t('handbook.passage')} aria-expanded={open} data-testid="v85-handbook-why" data-passage-id={p.id} onClick={() => onOpen(open ? '' : p.id)}><Info size={14} aria-hidden="true" /></IconButton></span>
}

function Item({ node, children, ...rest }: ComponentProps<'li'> & ExtraProps) {
  const row = useRow(node, 'list')
  if (!row) return <li {...rest}>{children}</li>
  // The panel belongs to this item, so it stands before the items nested under it.
  const parts = Children.toArray(children)
  const nested = parts.findIndex((c) => isValidElement(c) && (c.type === 'ul' || c.type === 'ol'))
  const own = nested < 0 ? parts : parts.slice(0, nested)
  return <li {...rest}><Why p={row.p} open={row.open} onOpen={row.block.onOpen} />{own}{row.open && row.block.panel(row.p)}{nested < 0 ? null : parts.slice(nested)}</li>
}

function Row({ node, children, ...rest }: ComponentProps<'tr'> & ExtraProps) {
  const row = useRow(node, 'table', 'table_head')
  if (!row) return <tr {...rest}>{children}</tr>
  if (row.p.kind === 'table_head') return <tr {...rest}>{children}<th aria-hidden="true" /></tr>
  return <>
    <tr {...rest}>{children}<td className="hbcell"><Why p={row.p} open={row.open} onOpen={row.block.onOpen} /></td></tr>
    {row.open && <tr><td colSpan={Children.toArray(children).filter(isValidElement).length + 1}>{row.block.panel(row.p)}</td></tr>}
  </>
}

/** Rows with their button, and headings below the h3 of the section. */
const PARTS: Components = { li: Item, tr: Row, h1: 'h4', h2: 'h5', h3: 'h6', h4: 'h6', h5: 'h6' }

/** `open` is the open passage when it is in this block, so opening one panel draws only the blocks that change. */
const BlockView = memo(function BlockView({ block, open, onOpen, panel }: Omit<Block, 'at'> & { block: HandbookBlock }) {
  const value = useMemo(() => ({ at: block.at, open, onOpen, panel }), [block, open, onOpen, panel])
  const [first] = block.rows
  if (block.rows.length === 1 && isRemoved(first)) return <p className="hbgone" data-testid="v85-handbook-removed">{block.content}</p>
  if (first.kind === 'list' || first.kind === 'table_head') {
    return <div className="hbp"><BlockContext value={value}><OriginalMarkdown content={block.content} components={PARTS} /></BlockContext></div>
  }
  return (
    <div className={first.kind === 'heading' ? 'hbp hbhead' : 'hbp'}>
      {!isStructure(first) && <Why p={first} open={open === first.id} onOpen={onOpen} />}
      <OriginalMarkdown content={block.content} components={PARTS} />
      {open === first.id && panel(first)}
    </div>
  )
})

export function HandbookBody({ handbook }: { handbook: HandbookDocument }) {
  const { t } = useTranslation('saiShell')
  const [open, setOpen] = useKeptText(`passage:${handbook.id}`)
  const removed = t('handbook.mark.removed')
  const blocks = useMemo(() => blocksOf(handbook.passages, removed), [handbook.passages, removed])
  useReturnToLeft(true)
  const panel = useCallback((p: HandbookPassage) => <PassagePanel p={p} handbook={handbook} />, [handbook])
  return (
    <div data-testid="v85-handbook-body">
      <p className="why">{t('handbook.hint')}</p>
      <article className="hbtext">
        {blocks.map((b) => <BlockView key={b.id} block={b} open={b.rows.some((p) => p.id === open) ? open : ''} onOpen={setOpen} panel={panel} />)}
      </article>
    </div>
  )
}

/** What one passage carries. It says what was checked (the source holds this sentence) and never that it supports the passage. */
function PassagePanel({ p, handbook }: { p: HandbookPassage; handbook: HandbookDocument }) {
  const { t } = useTranslation('saiShell')
  const has = (mark: HandbookPassage['marks'][number]) => p.marks.includes(mark)
  const quotes = p.citations.filter((c) => c.by === 'source')
  const own = p.citations.filter((c) => c.by === 'person')
  return (
    <div className="lwhy" data-testid="v85-handbook-panel" data-marks={p.marks.join(' ')}>
      {has('unchecked') && <p>{t('handbook.mark.unchecked')}</p>}
      {has('quotes_source') && <><Badge>{t('handbook.mark.quotes_source')}</Badge><p>{t('handbook.quoteNote')}</p></>}
      {quotes.map((c, i) => <SourceQuote key={i} name={`${p.id}:${i}`} c={c} source={handbook.sources.find((s) => s.id === c.source_id)} />)}
      {has('quotes_person') && <Badge tone="accent">{t('handbook.mark.quotes_person')}</Badge>}
      {own.map((c, i) => {
        const question = handbook.answers.find((a) => a.question_id === c.question_id)?.question
        return <blockquote key={i}>{question && <b>{question}</b>}{t('library.quote', { text: c.quote })}</blockquote>
      })}
      {has('sai') && <p>{t(p.marks.length > 1 ? 'handbook.mark.saiAlso' : 'handbook.mark.sai')}</p>}
    </div>
  )
}

function SourceQuote({ c, source, name }: { c: Extract<HandbookCitation, { by: 'source' }>; source: HandbookDocument['sources'][number] | undefined; name: string }) {
  const { t } = useTranslation('saiShell')
  const key = useKeptKey(`quote:${name}`)
  const at = c.context.indexOf(c.quote)
  // The runtime gives no position, so the place that was checked is not known here.
  const twice = at >= 0 && c.context.includes(c.quote, at + 1)
  return (
    <div className="hbquote" data-testid="v85-handbook-quote">
      <b>{source?.title ?? t('handbook.sourceRemoved')}{c.page ? ` · ${t('library.locator.page', { page: c.page })}` : ''}</b>
      {c.lead_in && <div data-testid="v85-handbook-lead-in"><small>{t('handbook.leadIn')}</small>{c.lead_in.split('\n').map((line, i) => <p key={i}>{line}</p>)}</div>}
      <blockquote>{c.quote}</blockquote>
      {at >= 0 && c.context.trim() !== c.quote.trim() && (
        <div data-testid="v85-handbook-context"><small>{t('handbook.context')}</small><p>{c.context.slice(0, at)}<mark>{c.quote}</mark>{c.context.slice(at + c.quote.length)}</p>{twice && <small>{t('handbook.contextTwice')}</small>}</div>
      )}
      {source?.available && <Link data-testid="v85-handbook-open-source" data-go={sourceRoute(c.source_id, c.segment_id)} data-kept={key} onClick={(e) => keepLeft(key, e.currentTarget)}>{t('handbook.openSource')}</Link>}
    </div>
  )
}
