import { useMemo } from 'react'
import { Link, useOutletContext, useParams } from 'react-router-dom'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { DocsBundle, HandbookBundle } from '../types'

function MermaidSource({ source }: { source: string }) {
  return (
    <figure className="handbook-mermaid">
      <figcaption>Mermaid 圖（語法供 GitHub / Mermaid 檢視器渲染）</figcaption>
      <pre className="handbook-mermaid-fallback">
        <code className="language-mermaid">{source}</code>
      </pre>
    </figure>
  )
}

export function HandbookView() {
  const bundle = useOutletContext<DocsBundle>()
  const handbook = (bundle.handbook || {
    sections: [],
    pages: {},
    landing: 'what-is-sai',
  }) as HandbookBundle
  const { pageId } = useParams()
  const activeId = pageId || handbook.landing || 'what-is-sai'

  const page = handbook.pages?.[activeId]
  const body = page?.body || (page?.missing ? '_（頁面檔案缺失）_' : '_請從左側選擇章節。_')

  const nav = useMemo(() => handbook.sections || [], [handbook.sections])

  return (
    <div className="handbook">
      <aside className="handbook__nav" aria-label="Handbook sections">
        <p className="handbook__eyebrow">{handbook.title || 'Sai 手冊'}</p>
        <p className="handbook__note">
          敘事解說 · 權威狀態仍是{' '}
          <Link to="/docs/state">/docs/state</Link>
        </p>
        {nav.map((sec) => (
          <div key={String(sec.id)} className="handbook__section">
            <h3>{sec.title}</h3>
            <ul>
              {(sec.pages || []).map((p) => (
                <li key={p.id}>
                  <Link
                    to={`/docs/handbook/${p.id}`}
                    className={p.id === activeId ? 'is-active' : undefined}
                  >
                    {p.title}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </aside>
      <article className="handbook__article">
        {page?.missing && (
          <p className="handbook__banner">此頁在 index 中登記，但 Markdown 檔不存在。</p>
        )}
        <ReactMarkdown
          remarkPlugins={[remarkGfm]}
          components={{
            code(props) {
              const { className, children, ...rest } = props
              const text = String(children).replace(/\n$/, '')
              const isMermaid = (className || '').includes('language-mermaid')
              if (isMermaid) {
                return <MermaidSource source={text} />
              }
              const inline = !text.includes('\n')
              if (inline) {
                return (
                  <code className={className} {...rest}>
                    {children}
                  </code>
                )
              }
              return (
                <pre className="handbook-code">
                  <code className={className} {...rest}>
                    {children}
                  </code>
                </pre>
              )
            },
          }}
        >
          {body}
        </ReactMarkdown>
      </article>
    </div>
  )
}
