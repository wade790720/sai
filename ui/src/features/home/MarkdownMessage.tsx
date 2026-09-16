import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { CodeBlock } from './CodeBlock'
import { remarkLiteralBreaks } from './markdownBreaks'

/**
 * Assistant prose (UI-HCI-002).
 *
 * Presentation only — ConversationMessage.content keeps the original raw
 * Markdown, and this component never writes back. Same stack the Docs portal
 * already uses (react-markdown + remark-gfm), so there is one Markdown
 * strategy in the project rather than two.
 *
 * Security: raw HTML is NOT enabled (no rehype-raw), which is react-markdown's
 * safe default — model output cannot inject markup or script. The one
 * exception is a literal `<br>`, converted to a break NODE in markdownBreaks.ts
 * rather than by letting HTML through. Links are
 * forced through noopener/noreferrer and limited to http(s)/mailto, so a
 * javascript: or data: URL in a response cannot become a live control.
 */
const SAFE_LINK = /^(https?:|mailto:)/i

export function MarkdownMessage({ content }: { content: string }) {
  return (
    <div className="sai-prose">
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkLiteralBreaks]}
        components={{
          // remark hands block code to `code` inside a `pre`; CodeBlock brings
          // its own surface, so the default wrapper is dropped to avoid
          // <pre><div><pre> nesting.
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
            const safe = href && SAFE_LINK.test(href) ? href : undefined
            return (
              <a href={safe} target="_blank" rel="noopener noreferrer nofollow" {...rest}>
                {children}
              </a>
            )
          },
          // A wide table scrolls inside itself; it must never widen the panel.
          table({ children, ...rest }) {
            return (
              <div className="sai-prose__table-scroll">
                <table {...rest}>{children}</table>
              </div>
            )
          },
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  )
}
