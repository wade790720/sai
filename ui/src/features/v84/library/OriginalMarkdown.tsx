import { createContext, memo, useContext, useEffect, type ReactNode } from 'react'
import type { ElementContent } from 'hast'
import type { Components } from 'react-markdown'
import ReactMarkdown from 'react-markdown'
import { useTranslation } from 'react-i18next'
import { Link } from '../../../components/Link'
import { CodeBlock } from '../../home/CodeBlock'
import type { SourceText } from '../../../lib/runtimeApi'
import { PLUGINS } from './originalParts'
import { HEADINGS_IN_SECTION, type OriginalLoad } from './originalText'
import { Pieces, PlainText } from './PlainText'
import { useCopyWithoutCuts } from './textPieces'
import { useDrawing } from './useDrawing'

const SAFE_LINK = /^(https?:|mailto:)/i

const COMPONENTS: Components = {
  pre({ children }) {
    return <>{children}</>
  },
  code(props) {
    const { className, children, ...rest } = props
    const text = String(children).replace(/\n$/, '')
    const match = /language-([\w+-]+)/.exec(className || '')
    const isBlock = text.includes('\n') || Boolean(match)
    if (!isBlock) return <code className="sai-prose__code" {...rest}>{typeof children === 'string' ? <Pieces text={children} /> : children}</code>
    return <CodeBlock code={text} language={match?.[1]}><Pieces text={text} /></CodeBlock>
  },
  a({ href, children }) {
    const safe = href && SAFE_LINK.test(href) ? href : undefined
    if (!safe) return <span>{children}</span>
    return <a href={safe} target="_blank" rel="noopener noreferrer nofollow">{children}</a>
  },
  img({ alt, src }) {
    const safe = src && SAFE_LINK.test(src) ? src : undefined
    return (
      <span className="lmd-img">
        {alt || ''}
        {safe && <> <a href={safe} target="_blank" rel="noopener noreferrer nofollow">{safe}</a></>}
      </span>
    )
  },
  table({ children, ...rest }) {
    return (
      <div className="sai-prose__table-scroll">
        <table {...rest}>{children}</table>
      </div>
    )
  },
}

/**
 * Short Markdown that Sai made, rendered at once. Raw HTML is left as text (no rehype-raw).
 * A file of the person goes through `DrawnInParts`: one line of it can stop the page for minutes.
 * `components` adds to the ones here; pass a constant, a new object draws everything again.
 */
export const OriginalMarkdown = memo(function OriginalMarkdown({ content, components }: { content: string; components?: Components }) {
  return (
    <div className="lmd sai-prose" data-testid="lib-markdown">
      <ReactMarkdown remarkPlugins={PLUGINS} components={components ? { ...COMPONENTS, ...components } : COMPONENTS}>{content}</ReactMarkdown>
    </div>
  )
})

/** The only `div` in the elements: a block that `partsOf` left as its text. */
function TooDeep({ children }: { children?: ReactNode }) {
  return <PlainText text={String(children)} />
}

const Places = createContext<{ places: ElementContent[][][]; components?: Components }>({ places: [] })

/** The parts of one place that came so far, one after the other. See `Part`. */
function Place({ id }: { id?: string }) {
  const { places, components } = useContext(Places)
  return places[Number(id)]?.map((nodes, i) => <MarkdownElements key={i} nodes={nodes} components={components} />)
}

/** Elements a worker read from Markdown, drawn as `OriginalMarkdown` draws them. */
const MarkdownElements = memo(function MarkdownElements({ nodes, components }: { nodes: ElementContent[]; components?: Components }) {
  return <ReactMarkdown rehypePlugins={[() => () => ({ type: 'root', children: nodes })]} components={{ ...COMPONENTS, div: TooDeep, slot: Place, ...components }}>{''}</ReactMarkdown>
})

const WHY = { length: 'library.src.textLong', table: 'library.src.textManyCells', failed: 'library.src.textNotDrawn' } as const

/**
 * Markdown somebody else wrote. A worker reads it, and the page draws one part after the other, so no file stops the page.
 * Mount it again for another `content`. `onDrawn` runs when all of it is on the page.
 */
export const DrawnInParts = memo(function DrawnInParts({ content, components, onDrawn }: { content: string; components?: Components; onDrawn?: () => void }) {
  const { t } = useTranslation('saiShell')
  const { places, done, deep, plain } = useDrawing(content)
  // Each part is laid out on its own, so a new one does not make the browser go through all the blocks before it.
  const inParts = !done || places.length > 1 || places[0]?.length > 1
  useCopyWithoutCuts()
  useEffect(() => { if (done) onDrawn?.() }, [done, onDrawn])
  const why = plain ? WHY[plain] : deep && 'library.src.textDeep'
  return <>
    {why && <p className="why" data-testid="v85-original-plain">{t(why)}</p>}
    {plain ? <PlainText text={content} /> : places.length > 0 && (
      <div className="lmd sai-prose" data-testid="lib-markdown"><Places value={{ places, components }}>{inParts
        ? places[0].map((nodes, i) => <div key={i} className="lpart"><MarkdownElements nodes={nodes} components={components} /></div>)
        : <Place id="0" />}</Places></div>
    )}
    {!done && <p className="lnone" role="status">{t('library.src.loading')}</p>}
  </>
})

const OriginalText = memo(function OriginalText({ text, format }: Pick<SourceText, 'text' | 'format'>) {
  return (
    <div data-testid="v85-original-text">
      {format === 'markdown' ? <DrawnInParts content={text} components={HEADINGS_IN_SECTION} /> : <PlainText text={text} />}
    </div>
  )
})

/** Import records at most this many pages without text, so a list this long may not be all of them. */
const PAGES_LISTED = 50

/** The 原文 section: `load` for a source with text of its own, `children` for what was read from an image. No picture is drawn: every address in a source is another site's. Nothing to show, no section. */
export function OriginalBody({ load, children }: { load: OriginalLoad | null; children?: ReactNode }) {
  const { t } = useTranslation('saiShell')
  const text = load?.text
  const pages = text?.pages_without_text ?? []
  const empty = !load || (text !== undefined && text !== null && !text.text.trim())
  if (empty && !children) return null
  return (
    <section className="sec" data-n="lorig">
      <h3>{t('library.originalText')}</h3>
      {load && text === undefined && <p className="lnone" role="status">{t('library.src.loading')}</p>}
      {load && text === null && <p className="lerr" role="alert">{t('library.src.textFailed')} <Link onClick={load.retry}>{t('library.retry')}</Link></p>}
      {text?.cut && <p className="why" data-testid="v85-original-cut">{t('library.src.textCut')}</p>}
      {pages.length > 0 && <p className="why" data-testid="v85-original-no-text-pages">{pages.length < PAGES_LISTED ? t('library.src.textNoPages', { pages: pages.join(t('library.src.pageComma')) }) : t('library.src.textManyNoPages', { count: PAGES_LISTED })}</p>}
      {text?.too_big_to_draw && <p className="why" data-testid="v85-original-plain">{t(text.too_big_to_draw === 'length' ? 'library.src.textLong' : 'library.src.textManyCells')}</p>}
      {text?.kept_at_import && !empty && <p className="why" data-testid="v85-original-kept">{t('library.src.textKept')}</p>}
      {text && !empty && <OriginalText text={text.text} format={text.format} />}
      {children}
    </section>
  )
}
