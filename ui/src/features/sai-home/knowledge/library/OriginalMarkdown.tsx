import { useEffect, useState } from 'react'
import type { Components } from 'react-markdown'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { useTranslation } from 'react-i18next'
import { CodeBlock } from '../../../home/CodeBlock'
import { runtimeLibraryOriginal } from '../../../../lib/runtimeApi'

const SAFE_LINK = /^(https?:|mailto:)/i

/**
 * A stored Markdown upload, rendered. Raw HTML is left as text (no rehype-raw).
 * Links are only http, https or mailto. Images are not requested.
 */
export function OriginalMarkdown({ content }: { content: string }) {
  const components: Components = {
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
  return (
    <div className="lmd sai-prose" data-testid="lib-markdown">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>{content}</ReactMarkdown>
    </div>
  )
}

/** The upload's text when it is Markdown, null when this page should point at 開啟原件, undefined while it loads. */
function useMarkdownOriginal(id: string, markdown: boolean): string | null | undefined {
  const [loaded, setLoaded] = useState<{ id: string; text: string | null } | null>(null)
  useEffect(() => {
    if (!markdown) return
    let live = true
    runtimeLibraryOriginal(id).then(async ({ blob, name }) => {
      if (!live) return
      const text = /\.(md|markdown)$/i.test(name) ? await blob.text() : null
      setLoaded({ id, text })
    }, () => { if (live) setLoaded({ id, text: null }) })
    return () => { live = false }
  }, [id, markdown])
  if (!markdown) return null
  return loaded?.id === id ? loaded.text : undefined
}

/** Full Markdown when the upload is one, otherwise a line that points at 開啟原件. Never an error screen. */
export function OriginalBody({ id, markdown, className }: { id: string; markdown?: boolean; className?: string }) {
  const { t } = useTranslation('saiShell')
  const text = useMarkdownOriginal(id, Boolean(markdown))
  if (text) return <OriginalMarkdown content={text} />
  if (text === undefined) return <p className={className} role="status">{t('library.src.loading')}</p>
  return <p className={className} data-testid="lib-read-via-original">{t('library.readViaOriginal')}</p>
}
