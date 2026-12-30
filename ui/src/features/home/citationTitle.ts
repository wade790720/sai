import { createContext, use } from 'react'
import { useTranslation } from 'react-i18next'
import type { Citation } from '../../lib/runtimeApi'
import { sourceRoute } from '../v84/library/model'

/** The Library's source by id. `title` is the name the person sees there, `original_title` the one it came with. */
export const LibrarySourceContext = createContext<(id: string) => { title: string; original_title?: string } | undefined>(() => undefined)

/** The source a passage, or a concept or case taken from that source, belongs to. */
const sourceIdOf = (c: Citation) => (c.source_type === 'WEB' ? null : c.source_id)

/** One key per source: citations with the same key are passages of one source. An image's transcription and the
 *  model's description of it are two sources, because only the first is what the image says. */
export const citationSource = (c: Citation): string => {
  const id = sourceIdOf(c)
  return (id && `${id} ${(c.attachment && c.representation) || ''}`) || c.url || c.title
}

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

/** What the runtime writes after the file name of an image it read, in Chinese in every stored answer. */
const IMAGE_REP = / · (?:模型文字辨識|模型視覺解析)$/

/** A citation as the source's name and the place in it: the source's own heading, chapter or page, or ''. The name
 *  is the one in the Library now, so an old answer follows a rename; without the source it is the name saved with
 *  the answer. */
export function useCitationPlace(): (c: Citation) => { name: string; place: string } {
  const { t } = useTranslation('home')
  const source = use(LibrarySourceContext)
  return (c) => {
    const page = c.page ? t('citation.page', { page: c.page }) : ''
    if (c.attachment) {
      const title = c.title.replace(IMAGE_REP, () => ` · ${t(`citation.rep.${c.representation}`)}`)
      return { name: page ? title.replace(` · 第 ${c.page} 頁`, '') : title, place: page }
    }
    const id = sourceIdOf(c)
    const inLibrary = id ? source(id) : undefined
    const doc = inLibrary?.title || c.document || ''
    const title = c.title.replace(MADE_UP, '')
    const isName = title === doc || title === c.document || title === inLibrary?.original_title
    return { name: doc, place: [isName ? '' : title, page].filter(Boolean).join(t('citation.placeSep')) }
  }
}

/** The source's name, then every place these passages of it stand in. */
export function useCitationTitle(): (...passages: Citation[]) => string {
  const { t } = useTranslation('saiShell')
  const placeOf = useCitationPlace()
  return (...passages) => {
    const places = new Set(passages.map((c) => placeOf(c).place).filter(Boolean))
    return [placeOf(passages[0]).name, [...places].join(t('library.listSep'))].filter(Boolean).join(' › ')
  }
}

/** Where these passages of one source open in the Library: at the first passage of its text. Null when it is not there. */
export function useCitationRoute(): (...passages: Citation[]) => string | null {
  const inLibrary = use(LibrarySourceContext)
  return (...passages) => {
    const text = passages.find((c) => c.source_type === 'SOURCE')
    const id = sourceIdOf(text ?? passages[0])
    return id && inLibrary(id) ? sourceRoute(id, text?.object_id) : null
  }
}
