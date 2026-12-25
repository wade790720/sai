import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeLibraryPassage, type PassageSegment } from '../../../lib/runtimeApi'
import { DrawnInParts } from './OriginalMarkdown'
import { PlainText } from './PlainText'

/** Long text gets its real height only when it comes near the screen, and that moves the passage once more. */
const SETTLE_FRAMES = 5

function Passage({ s, onDrawn }: { s: PassageSegment; onDrawn: (id: string) => void }) {
  return <DrawnInParts content={s.text} onDrawn={useCallback(() => onDrawn(s.id), [onDrawn, s.id])} />
}

/** The passage a quote was taken from, marked between its neighbours. The page stops here and the focus moves here. Mount it again for another segment. */
export function QuotedPassage({ id, segmentId, markdown }: { id: string; segmentId: string; markdown?: boolean }) {
  const { t } = useTranslation('saiShell')
  const [near, setNear] = useState<PassageSegment[] | null | undefined>(undefined)
  const [drawn, setDrawn] = useState<string[]>([])
  const onDrawn = useCallback((id: string) => setDrawn((ids) => [...ids, id]), [])
  const stop = useRef<HTMLDivElement>(null)
  useEffect(() => {
    let live = true
    runtimeLibraryPassage(id, segmentId).then((rows) => { if (live) setNear(rows) }, () => { if (live) setNear(null) })
    return () => { live = false }
  }, [id, segmentId])
  // What stands above the passage moves it, so the page waits for that too.
  const above = near?.slice(0, near.findIndex((s) => s.id === segmentId) + 1) ?? []
  const ready = near !== undefined && (!markdown || above.every((s) => drawn.includes(s.id)))
  useEffect(() => {
    const el = stop.current
    if (!ready || !el) return
    const stopHere = () => {
      const tall = el.offsetHeight > (el.closest('.grid')?.clientHeight ?? Infinity)
      el.scrollIntoView?.({ block: tall ? 'start' : 'center' })
      return el.getBoundingClientRect().top
    }
    let at = stopHere(), frame = 0
    const settle = (left: number) => {
      if (el.getBoundingClientRect().top !== at) at = stopHere()
      if (left) frame = requestAnimationFrame(() => settle(left - 1))
    }
    settle(SETTLE_FRAMES)
    el.focus({ preventScroll: true })
    return () => cancelAnimationFrame(frame)
  }, [ready])
  const heading = t('library.src.passage')
  const page = near?.find((s) => s.id === segmentId)?.page
  return (
    <section className="sec" data-n="lpass" data-testid="v85-passage">
      <h3>{heading}{page ? ` · ${t('library.locator.page', { page })}` : ''}</h3>
      {near === undefined && <p className="lnone" role="status">{t('library.src.loading')}</p>}
      {near === null && <div ref={stop} tabIndex={-1} className="lerr" role="alert">{t('library.src.passageFailed')}</div>}
      {near?.map((s) => {
        const text = markdown ? <Passage s={s} onDrawn={onDrawn} /> : <PlainText className="locr" text={s.text} />
        return s.id === segmentId
          ? <div key={s.id} ref={stop} tabIndex={-1} className="lquoted" role="group" aria-label={heading} data-testid="v85-passage-quoted">{text}</div>
          : <div key={s.id}>{text}</div>
      })}
    </section>
  )
}
