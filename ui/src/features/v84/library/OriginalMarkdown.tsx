import { memo, type ReactNode, useEffect, useState } from 'react'
import type { Components } from 'react-markdown'
import ReactMarkdown from 'react-markdown'
import remarkCjkFriendly from 'remark-cjk-friendly'
import remarkGfm from 'remark-gfm'
import { useTranslation } from 'react-i18next'
import { CodeBlock } from '../../home/CodeBlock'
import { runtimeLibraryOriginal } from '../../../lib/runtimeApi'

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

/** The 原文 section: the stored Markdown, then whatever else the page has (OCR, figures). Nothing to show, no section. */
export function OriginalBody({ id, markdown, title, children }: { id: string; markdown?: boolean; title: string; children?: ReactNode }) {
  const { t } = useTranslation('saiShell')
  const text = useMarkdownOriginal(id, Boolean(markdown))
  if (!text && text !== undefined && !children) return null
  return (
    <section className="sec" data-n="lorig">
      <h3>{title}</h3>
      {text === undefined ? <p role="status">{t('library.src.loading')}</p> : text && <OriginalMarkdown content={text} />}
      {children}
    </section>
  )
}
