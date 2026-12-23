import { memo, use, useMemo } from 'react'
import type { Components } from 'react-markdown'
import ReactMarkdown from 'react-markdown'
import { useTranslation } from 'react-i18next'
import remarkCjkFriendly from 'remark-cjk-friendly'
import remarkGfm from 'remark-gfm'
import { CodeBlock } from './CodeBlock'
import { CitationMark } from './CitationMark'
import { Link } from '../../components/Link'
import { sourceRoute } from '../v84/library/model'
import { bySource, LibrarySourceContext, useCitationTitle } from './citationTitle'
import { remarkLiteralBreaks } from './markdownBreaks'
import { appearanceCiteNumbers, injectCitationLinks } from './citationText'
import type { Citation } from '../../lib/runtimeApi'

/* RUNTIME-CHAT-001: presentation only; ConversationMessage.content keeps the stored text. */

const SAFE_LINK = /^(https?:|mailto:)/i
const CITE_HREF = /^#sai-cite-(\d+)$/

function byId(citations: Citation[] | undefined): Map<string, Citation> {
  const map = new Map<string, Citation>()
  for (const c of citations || []) {
    const id = String(c.id || c.display_id || '')
    if (id) map.set(id, c)
  }
  return map
}

// Module level: react-markdown treats these as component types, so a new object per render
// remounts CodeBlock and CitationMark and drops their state (copied, open preview).
const PLUGINS = [remarkGfm, remarkCjkFriendly, remarkLiteralBreaks]

const STATIC: Components = {
  pre({ children }) {
    return <>{children}</>
  },
  code(props) {
    const { className, children, ...rest } = props
    const text = String(children).replace(/\n$/, '')
    const match = /language-([\w+-]+)/.exec(className || '')
    const isBlock = text.includes('\n') || Boolean(match)
    if (!isBlock) {
      return (
        <code className="sai-prose__code" {...rest}>
          {children}
        </code>
      )
    }
    return <CodeBlock code={text} language={match?.[1]} />
  },
  table({ children, ...rest }) {
    return (
      <div className="sai-prose__table-scroll">
        <table {...rest}>{children}</table>
      </div>
    )
  },
}

export const MarkdownMessage = memo(function MarkdownMessage({
  content,
  citations,
  catalogIds,
}: {
  content: string
  citations?: Citation[]
  catalogIds?: readonly string[]
}) {
  const catalog = useMemo(() => byId(citations), [citations])
  const draft = !citations?.length
  const prepared = injectCitationLinks(
    appearanceCiteNumbers(content || '', draft ? { catalogIds: catalogIds ?? [], draft: true } : undefined),
  )

  const components = useMemo<Components>(() => ({
    ...STATIC,
    a({ href, children, ...rest }) {
      const citeMatch = href ? CITE_HREF.exec(href) : null
      if (citeMatch) {
        const n = citeMatch[1]
        // RUNTIME-CHAT-003D: a marker this message's catalog does not know is
        // plain text, never a clickable guess at some other source.
        const citation = catalog.get(n)
        return citation ? <CitationMark n={n} citation={citation} /> : <>[{n}]</>
      }
      const safe = href && SAFE_LINK.test(href) ? href : undefined
      return (
        <a href={safe} target="_blank" rel="noopener noreferrer nofollow" {...rest}>
          {children}
        </a>
      )
    },
  }), [catalog])

  return (
    <div className="sai-prose">
      <ReactMarkdown remarkPlugins={PLUGINS} components={components}>
        {prepared}
      </ReactMarkdown>
      {catalog.size > 0 ? (
        <SourcesSummary citations={[...catalog.values()]} />
      ) : null}
    </div>
  )
})

function SourcesSummary({ citations }: { citations: Citation[] }) {
  const { t } = useTranslation('home')
  const titleOf = useCitationTitle()
  const inLibrary = use(LibrarySourceContext)
  return (
    <aside className="sai-cite-summary" aria-label={t('citation.sourcesLabel')}>
      <p className="sai-cite-summary__label">{t('citation.sourcesLabel')}</p>
      <ol>
        {[...bySource(citations)].map(([key, cited]) => {
          const [first] = cited
          const label = titleOf(...cited) || t('citation.unknownSource')
          return (
            <li key={key}>
              <span className="sai-cite-summary__n">{cited.map((c) => `[${c.id || c.display_id}]`).join(' ')}</span>{' '}
              {first.url && SAFE_LINK.test(first.url)
                ? <Link variant="plain" href={first.url} target="_blank" rel="noopener noreferrer nofollow">{label}</Link>
                : first.source_type === 'SOURCE' && first.source_id && inLibrary(first.source_id)
                  ? <Link variant="plain" data-go={sourceRoute(first.source_id, first.object_id)}>{label}</Link>
                  : label}
            </li>
          )
        })}
      </ol>
    </aside>
  )
}
