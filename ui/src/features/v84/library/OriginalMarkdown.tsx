import { memo, type ReactNode } from 'react'
import type { Components } from 'react-markdown'
import ReactMarkdown from 'react-markdown'
import remarkCjkFriendly from 'remark-cjk-friendly'
import remarkGfm from 'remark-gfm'
import { useTranslation } from 'react-i18next'
import { Link } from '../../../components/Link'
import { CodeBlock } from '../../home/CodeBlock'
import type { SourceText } from '../../../lib/runtimeApi'
import { HEADINGS_IN_SECTION, type OriginalLoad } from './originalText'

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
    if (!isBlock) return <code className="sai-prose__code" {...rest}>{children}</code>
    return <CodeBlock code={text} language={match?.[1]} />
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

const PLUGINS = [remarkGfm, remarkCjkFriendly]

/**
 * A stored Markdown upload, rendered. Raw HTML is left as text (no rehype-raw).
 * `components` adds to the ones here; pass a constant, a new object draws everything again.
 */
export const OriginalMarkdown = memo(function OriginalMarkdown({ content, components }: { content: string; components?: Components }) {
  return (
    <div className="lmd sai-prose" data-testid="lib-markdown">
      <ReactMarkdown remarkPlugins={PLUGINS} components={components ? { ...COMPONENTS, ...components } : COMPONENTS}>{content}</ReactMarkdown>
    </div>
  )
})

/** A longer plain text is drawn in parts (library.css). A shorter one stays whole, because copying across a part border can add an empty line. */
const DRAWN_WHOLE = 200_000
/** At most 5,000 characters, cut after a line end when there is one. */
const PARTS = /[^]{1,5000}(?<=\n)|[^]{1,5000}/gu

const OriginalText = memo(function OriginalText({ text, format }: Pick<SourceText, 'text' | 'format'>) {
  return (
    <div data-testid="v85-original-text">
      {format === 'markdown' ? <OriginalMarkdown content={text} components={HEADINGS_IN_SECTION} /> : <div className="lplain">{text.length > DRAWN_WHOLE ? text.match(PARTS)?.map((part, i) => <div key={i}>{part}</div>) : text}</div>}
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
