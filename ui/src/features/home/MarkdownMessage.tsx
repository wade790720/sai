import type { Components } from 'react-markdown'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { CodeBlock } from './CodeBlock'
import { CitationMark } from './CitationMark'
import { remarkLiteralBreaks } from './markdownBreaks'
import type { Citation } from '../../lib/runtimeApi'

/**
 * Assistant prose with claim-level citations (RUNTIME-CHAT-001).
 *
 * Presentation only — ConversationMessage.content keeps the stored text
 * (already cleaned of [SOURCE | …] by the runtime). Citation markers [n]
 * become quiet interactive marks that resolve against metadata.citations.
 */

const SAFE_LINK = /^(https?:|mailto:)/i
const CITE_HREF = /^#sai-cite-(\d+)$/
/** Numeric citation not already a markdown link (with the spaces before it). */
const BARE_CITE = /([ \t]*)\[(\d+)\](?!\()/g
/** Legacy / model leftovers the runtime should have stripped — belt and braces. */
const INTERNAL_LEAK =
  /\[(?:SOURCE|EVIDENCE|CLAIM|CONCEPT|CASE|PRINCIPLE)\s*\|\s*[^\]]*\]/gi

function sanitizeLeaks(text: string): string {
  return text.replace(INTERNAL_LEAK, '').replace(/[ \t]{2,}/g, ' ')
}

/** Turn bare [1] into markdown links the custom `a` renderer intercepts.
 *  A space before a mark becomes a no-break space and U+2060 WORD JOINER
 *  glues the mark on, so it never wraps away from the text it cites (001.1). */
function injectCitationLinks(text: string): string {
  return sanitizeLeaks(text).replace(
    BARE_CITE,
    (_, sp: string, n: string) => `${sp ? '\u00a0' : ''}\u2060[${n}](#sai-cite-${n})`,
  )
}

function byId(citations: Citation[] | undefined): Map<string, Citation> {
  const map = new Map<string, Citation>()
  for (const c of citations || []) {
    const id = String(c.id || c.display_id || '')
    if (id) map.set(id, c)
  }
  return map
}

export function MarkdownMessage({
  content,
  citations,
}: {
  content: string
  citations?: Citation[]
}) {
  const catalog = byId(citations)
  const prepared = injectCitationLinks(content || '')

  const components: Components = {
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
    a({ href, children, ...rest }) {
      const citeMatch = href ? CITE_HREF.exec(href) : null
      if (citeMatch) {
        const n = citeMatch[1]
        // RUNTIME-CHAT-003D: a marker this message's catalog does not know is
        // plain text — never a clickable guess at some other source.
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
    table({ children, ...rest }) {
      return (
        <div className="sai-prose__table-scroll">
          <table {...rest}>{children}</table>
        </div>
      )
    },
  }

  return (
    <div className="sai-prose">
      <ReactMarkdown remarkPlugins={[remarkGfm, remarkLiteralBreaks]} components={components}>
        {prepared}
      </ReactMarkdown>
      {catalog.size > 0 ? (
        <SourcesSummary citations={[...catalog.values()]} />
      ) : null}
    </div>
  )
}

/** Secondary end-of-answer list — does not replace claim-level marks. */
function SourcesSummary({ citations }: { citations: Citation[] }) {
  // Only show sources that were actually cited in the answer (catalog is
  // already filtered to used citations by the runtime).
  if (citations.length === 0) return null
  return (
    <aside className="sai-cite-summary" aria-label="Sources">
      <p className="sai-cite-summary__label">Sources</p>
      <ol>
        {citations.map((c) => (
          <li key={c.id || c.display_id}>
            <span className="sai-cite-summary__n">[{c.id || c.display_id}]</span>{' '}
            {c.title}
          </li>
        ))}
      </ol>
    </aside>
  )
}
