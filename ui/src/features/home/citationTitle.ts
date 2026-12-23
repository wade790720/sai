import { createContext, use } from 'react'
import { useTranslation } from 'react-i18next'
import type { Citation } from '../../lib/runtimeApi'

/** The Library's source by id. The title is the one the person sees there. */
export const LibrarySourceContext = createContext<(id: string) => { title: string } | undefined>(() => undefined)

/** One key per source: citations with the same key are passages of one source. An image's transcription and the
 *  model's description of it are two sources, because only the first is what the image says. */
export const citationSource = (c: Citation): string =>
  (c.source_type === 'SOURCE' && c.source_id && `${c.source_id} ${(c.attachment && c.representation) || ''}`) || c.url || c.title

export function bySource<T extends Citation>(citations: readonly T[]): Map<string, T[]> {
  const rows = new Map<string, T[]>()
  for (const c of citations) {
    const key = citationSource(c)
    rows.set(key, [...(rows.get(key) ?? []), c])
  }
  return rows
}

/** Headings the HTML reader made up. Answers saved before the runtime left them out still carry them. */
const MADE_UP = /^網頁互動內容 \d+(?:：(?:測驗$)?|$)/

/** A citation as the source's name and the place in it: the source's own heading, chapter or page, or ''. */
function useCitationPlace(): (c: Citation) => { name: string; place: string } {
  const { t } = useTranslation('home')
  const source = use(LibrarySourceContext)
  return (c) => {
    const page = c.page ? t('citation.page', { page: c.page }) : ''
    if (c.attachment) return { name: page ? c.title.replace(` · 第 ${c.page} 頁`, '') : c.title, place: page }
    const doc = (c.source_type === 'SOURCE' && c.source_id && source(c.source_id)?.title) || c.document
    const title = c.title.replace(MADE_UP, '')
    if (!doc) return { name: title, place: page }
    return { name: doc, place: [title === doc || title === c.document ? '' : title, page].filter(Boolean).join('，') }
  }
}

/** The source's name, then every place these passages of it stand in. */
export function useCitationTitle(): (...passages: Citation[]) => string {
  const placeOf = useCitationPlace()
  return (...passages) => {
    const places = new Set(passages.map((c) => placeOf(c).place).filter(Boolean))
    return [placeOf(passages[0]).name, [...places].join('、')].filter(Boolean).join(' › ')
  }
}
