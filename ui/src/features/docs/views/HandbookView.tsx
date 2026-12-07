import { useMemo, useState } from 'react'
import { Link, useLocation, useOutletContext, useParams } from 'react-router-dom'
import { ArrowLeft, ArrowRight } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkCjkFriendly from 'remark-cjk-friendly'
import remarkGfm from 'remark-gfm'
import { SaiFlow } from '../SaiFlow'
import { ArchitectureAtlas } from '../ArchitectureAtlas'
import { isFlowKind } from '../flowModel'
import { focusedDocs } from '../focusedDocs'
import { MermaidDiagram } from '../MermaidDiagram'
import { documentOutline, headingIds } from '../headingIds'
import { resolveHandbookLink } from '../handbookLinks'
import type { DocsBundle, HandbookBundle } from '../types'
import { useDocsHref, useDocsSourceActions } from '../docsLinks'

const remarkPlugins = [remarkGfm, remarkCjkFriendly]
const rehypePlugins = [headingIds]
// The code renderer draws the <pre> itself.
const Bare: Components['pre'] = ({ children }) => <>{children}</>

export function HandbookView() {
  const { t, i18n } = useTranslation('docs')
  const bundle = useOutletContext<DocsBundle>()
  const docsHref = useDocsHref()
  const sourceActions = useDocsSourceActions()
  const handbook = (bundle.handbook || { sections: [], pages: {}, landing: 'what-is-sai' }) as HandbookBundle
  const { pageId } = useParams()
  const location = useLocation()
  const activeId = pageId || handbook.landing || 'what-is-sai'
  const page = handbook.pages?.[activeId]
  const english = i18n.resolvedLanguage?.startsWith('en') ?? false
  const translation = english ? focusedDocs[activeId] : undefined
  const body = translation?.en || page?.body || ''
  const articleLanguage = translation ? 'en' : 'zh-TW'
  const sourcePath = translation?.source || page?.source_path
  const [chaptersOpen, setChaptersOpen] = useState(false)
  const pages = useMemo(() => handbook.sections.flatMap(section => section.pages), [handbook.sections])
  const index = pages.findIndex(p => p.id === activeId)
  const outline = useMemo(() => documentOutline(body).filter(h => h.level > 1 && h.level <= 3), [body])
  const pagePath = page?.path
  // Stable while nothing it reads changes: a new renderer type would remount the article, re-running
  // MermaidDiagram and resetting ArchitectureAtlas each time a chapter list opens.
  const components = useMemo<Components>(() => {
    const at = (line: number | undefined) => (sourceActions && sourcePath && line ? sourceActions({ source_path: sourcePath, line }) : null)
    const source = <div className="reader-provenance" lang={i18n.resolvedLanguage}><span>{t('reading.narrative')} · <code>{sourcePath || `docs/handbook/${pagePath}`}</code></span><p>{t('reading.originalLanguage', { locale: articleLanguage })}</p><details><summary>{t('reading.originalText')}</summary><pre className="handbook-code" lang={articleLanguage} tabIndex={0}>{body}</pre></details></div>
    return {
      h1({ children, id, node }) { return <><h1 id={id} tabIndex={-1} data-reading-heading>{children}{at(node?.position?.start.line)}</h1>{source}</> },
      h2({ children, id, node }) { return <h2 id={id}>{children}{at(node?.position?.start.line)}</h2> },
      h3({ children, id, node }) { return <h3 id={id}>{children}{at(node?.position?.start.line)}</h3> },
      h4({ children, id, node }) { return <h4 id={id}>{children}{at(node?.position?.start.line)}</h4> },
      a({ href, children, node: _node, ...props }) {
        const resolved = resolveHandbookLink(href, translation ? `en/${activeId}.md` : pagePath, handbook.pages)
        if (resolved.kind === 'route') return <Link {...props} to={docsHref(resolved.to)} state={{ docsFocus: true }}>{children}</Link>
        if (resolved.kind === 'unavailable') return <a {...props} role="link" tabIndex={0} aria-disabled="true" aria-description={t('reading.missing')} title={t('reading.missing')}>{children}</a>
        return <a {...props} href={href}>{children}</a>
      },
      table({ children }) { return <div className="reader-table" tabIndex={0} aria-label={t('reading.table')}><table>{children}</table></div> },
      pre: Bare,
      code(props) {
        const { className, children } = props
        const text = String(children).replace(/\n$/, '')
        if ((className || '').includes('language-sai-atlas') && text === 'architecture-atlas') return <ArchitectureAtlas bundle={bundle} english={english} />
        if ((className || '').includes('language-sai-flow') && isFlowKind(text)) return <SaiFlow kind={text} english={english} />
        if ((className || '').includes('language-mermaid')) return <MermaidDiagram source={text} />
        if (!text.includes('\n') && !className) return <code className={className}>{children}</code>
        return <pre className="handbook-code" tabIndex={0} aria-label={t('reading.code')}><code className={className}>{children}</code></pre>
      },
    }
  }, [t, i18n.resolvedLanguage, sourceActions, sourcePath, pagePath, articleLanguage, body, translation, activeId, handbook.pages, docsHref, bundle, english])
  return <div className="handbook">
    <div className="reader-controls">
      <details open={chaptersOpen} onToggle={e => setChaptersOpen(e.currentTarget.open)}><summary>{t('reading.chapters')}</summary><nav className="reader-index" aria-label={t('reading.chapters')}>{handbook.sections.map(section => <section key={section.id}><h3 lang="zh-TW">{section.title}</h3>{section.pages.map(p => <Link key={p.id} lang="zh-TW" to={docsHref(`/docs/handbook/${p.id}`)} aria-current={p.id === activeId ? 'page' : undefined} state={{ docsFocus: true }} onClick={() => setChaptersOpen(false)}>{p.title}</Link>)}</section>)}</nav></details>
      <details><summary>{t('reading.inChapter')}</summary><nav className="reader-index" aria-label={t('reading.inChapter')}>{outline.map(h => <Link key={h.id} lang={articleLanguage} to={docsHref(`${location.pathname}#${encodeURIComponent(h.id)}`)}>{h.title}</Link>)}</nav></details>
      {index >= 0 && <span>{t('reading.chapterPosition', { index: index + 1, total: pages.length })}</span>}
    </div>
    <article className="handbook__article" lang={articleLanguage} data-focused-doc={Boolean(focusedDocs[activeId])} data-testid="handbook-article" data-source-path={page?.path}>
      {!page || page.missing ? <h1 tabIndex={-1} data-reading-heading>{t('reading.missing')}</h1> : <ReactMarkdown remarkPlugins={remarkPlugins} rehypePlugins={rehypePlugins} components={components}>{body}</ReactMarkdown>}
      <nav className="reader-pagination" lang={i18n.resolvedLanguage} aria-label={t('reading.chapters')}>{index > 0 && <Link to={docsHref(`/docs/handbook/${pages[index - 1].id}`)} state={{ docsFocus: true }}><ArrowLeft size={16} aria-hidden />{t('reading.previous')} · <span lang="zh-TW">{pages[index - 1].title}</span></Link>}{index >= 0 && index < pages.length - 1 && <Link to={docsHref(`/docs/handbook/${pages[index + 1].id}`)} state={{ docsFocus: true }}>{t('reading.next')} · <span lang="zh-TW">{pages[index + 1].title}</span><ArrowRight size={16} aria-hidden /></Link>}</nav>
    </article>
  </div>
}


