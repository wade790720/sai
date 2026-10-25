import docsBundle from '../../generated/docs.bundle.json'
import i18n from '../../i18n'
import { headingSlug } from '../docs/headingIds'
import type { DocsBundle } from '../docs/types'
import { v4DocsHref } from './devDocsPaths'
import { editorHref } from './editor'
import './devDocsLocales'

/** A Ctrl+K row for a docs page or heading (DEV-DOCS-PORTAL-001). */
export type DocsHit = { key: string; label: string; path: string; source: string; editor: string }

const VIEW_SOURCES: [string, string][] = [
  ['architecture', 'docs/source/SPEC.yaml'],
  ['spec', 'docs/source/SPEC.yaml'],
  ['decisions', 'docs/source/DECISIONS.json'],
  ['state', 'docs/source/CURRENT_STATE.json'],
  ['development', 'docs/source/LOG.jsonl'],
  ['learning', 'docs/source/LOG.jsonl'],
  ['packages', 'ui/package.json'],
]

const fileName = (path: string) => path.slice(path.lastIndexOf('/') + 1)

/**
 * Every docs view, handbook page and handbook heading. A heading's anchor is
 * the id HandbookView gives it (same slug and the same -1, -2 for repeats).
 */
export function docsHits(bundle = docsBundle as DocsBundle): DocsHit[] {
  const t = i18n.getFixedT(null, 'docs')
  const hits: DocsHit[] = VIEW_SOURCES.map(([view, source]) => ({
    key: `docs:${view}`,
    label: `${t('nav.' + view)}`,
    path: v4DocsHref(`/docs/${view}`),
    source: fileName(source),
    editor: editorHref({ source_path: source, line: 1 }),
  }))
  for (const page of Object.values(bundle.handbook?.pages ?? {})) {
    if (page.missing || !page.source_path) continue
    const source = page.source_path
    const pagePath = v4DocsHref(`/docs/handbook/${page.id}`)
    hits.push({ key: `docs:${page.id}`, label: page.title, path: pagePath, source: fileName(source), editor: editorHref({ source_path: source, line: 1 }) })
    const used = new Map<string, number>()
    for (const h of page.headings ?? []) {
      const base = headingSlug(h.title)
      const n = used.get(base) || 0
      used.set(base, n + 1)
      if (h.level < 2 || h.level > 3) continue
      hits.push({
        key: `docs:${page.id}:${h.line}`,
        label: `${page.title} › ${h.title}`,
        path: `${pagePath}#${encodeURIComponent(n ? `${base}-${n}` : base)}`,
        source: `${fileName(source)}:${h.line}`,
        editor: editorHref({ source_path: source, line: h.line }),
      })
    }
  }
  return hits
}

/** The footer hint for Ctrl+Enter. */
export const editorHint = () => i18n.t('devDocs:openInEditor')
