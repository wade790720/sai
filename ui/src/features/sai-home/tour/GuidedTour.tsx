import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useHighlights } from '../highlight/HighlightStore'
import { exitSandbox } from '../sandbox/mode'
import type { NextMode } from '../shell/Dock'
import { excerptSource } from '../video/model'
import { loadTour, saveTour, TOUR_QUESTION, TOUR_STEPS, tourReducer, type TourEvent } from './machine'
import './tour.css'

type Rect = { top: number; left: number; width: number; height: number }
const CARD_W = 340
const CARD_H = 230 // a safe estimate for placement; the card itself sizes to its text
const PAD = 8

const sameRect = (a: Rect | null, b: Rect | null) =>
  a === b || (!!a && !!b && a.top === b.top && a.left === b.left && a.width === b.width && a.height === b.height)

/** Below the target, else above it, else at the bottom center (a target that fills the screen).
 * On a phone the bottom holds the composer and the dock, so the fallback is the top, under the banner. */
function placeCard(r: Rect | null): React.CSSProperties {
  const vw = window.innerWidth
  const vh = window.innerHeight
  const w = Math.min(CARD_W, vw - 32)
  const left = r ? Math.min(Math.max(16, r.left), vw - w - 16) : (vw - w) / 2
  if (r && vh - (r.top + r.height + PAD) > CARD_H) return { width: w, left, top: r.top + r.height + PAD + 8 }
  if (r && r.top - PAD > CARD_H + 44) return { width: w, left, top: r.top - PAD - 8 - CARD_H }
  if (vw <= 640) return { width: w, left: (vw - w) / 2, top: (document.querySelector('.sn-sb-banner')?.getBoundingClientRect().bottom ?? 0) + 12 }
  return { width: w, left: (vw - w) / 2, bottom: 24 }
}

/**
 * The sandbox guided tour (M7): a step card with a spotlight on one element.
 * The page stays usable under it (the spotlight takes no clicks), so the person
 * does each action for real; a step with `doneWhen` moves on by itself.
 */
export function GuidedTour({ onMode, onAsk, onVideo, onClose }: {
  onMode: (mode: NextMode) => void
  onAsk: (text: string) => void
  onVideo: (videoId: string) => void
  onClose: () => void
}) {
  const { t } = useTranslation('saiSandbox')
  const { items } = useHighlights()
  const [state, setState] = useState(loadTour)
  const [rect, setRect] = useState<Rect | null>(null)
  const [noVideo, setNoVideo] = useState(false)
  const card = useRef<HTMLDivElement>(null)
  const step = TOUR_STEPS[state.step]
  const total = TOUR_STEPS.length

  const send = (e: TourEvent) => {
    const next = tourReducer(state, e)
    saveTour(next)
    setState(next)
    setNoVideo(false)
    if (next.done) onClose()
  }
  const sendRef = useRef(send)
  useEffect(() => { sendRef.current = send })

  // Each step opens its own mode once, when it starts.
  const onModeRef = useRef(onMode)
  useEffect(() => { onModeRef.current = onMode })
  useEffect(() => {
    if (step.mode) onModeRef.current(step.mode)
    card.current?.focus()
  }, [step])

  // Follow the target, and notice the step's action. The count is taken after a short
  // settle, so what a fresh mode renders on its own does not count as the person's action.
  // The tour's own action button counts from the moment it is pressed: a fast reply can land inside the settle.
  const actedAt = useRef<number | null>(null)
  const lastMode = useRef<NextMode | undefined>(undefined)
  useEffect(() => {
    actedAt.current = null
    // Only a step that switches screens needs the settle; on the same screen the first count is the baseline.
    const settleMs = lastMode.current === step.mode ? 0 : 800
    lastMode.current = step.mode
    const started = Date.now()
    let baseline = Infinity
    const tick = () => {
      const el = step.target ? document.querySelector(step.target) : null
      const r = el?.getBoundingClientRect()
      const next = r && r.width > 0 ? { top: r.top, left: r.left, width: r.width, height: r.height } : null
      setRect((p) => (sameRect(p, next) ? p : next))
      if (!step.doneWhen) return
      const n = document.querySelectorAll(step.doneWhen).length
      if (actedAt.current !== null) { if (n > actedAt.current) sendRef.current('next') }
      else if (baseline === Infinity || Date.now() - started < settleMs) baseline = n
      else if (n > baseline) sendRef.current('next')
    }
    tick()
    const id = window.setInterval(tick, 300)
    return () => window.clearInterval(id)
  }, [step])

  // Re-place the card when the window changes size.
  const [, setTick] = useState(0)
  useLayoutEffect(() => {
    const on = () => setTick((n) => n + 1)
    window.addEventListener('resize', on)
    return () => window.removeEventListener('resize', on)
  }, [])

  const openVideo = () => {
    const src = items.map(excerptSource).find((s) => s?.kind === 'video')
    if (src?.kind === 'video') onVideo(src.videoId)
    else setNoVideo(true)
  }

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') { e.preventDefault(); send('skip') }
    else if (e.key === 'ArrowRight') { e.preventDefault(); send('next') }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); send('back') }
    else if (e.key === 'Tab') {
      // Tab stays inside the card while focus is in it.
      const f = [...(card.current?.querySelectorAll<HTMLElement>('button:not(:disabled)') ?? [])]
      if (!f.length) return
      const first = f[0]
      const last = f[f.length - 1]
      if (e.shiftKey && (document.activeElement === first || document.activeElement === card.current)) { e.preventDefault(); last.focus() }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
    }
  }

  const isEnd = step.id === 'end'
  return (
    <>
      {rect && (
        <div className="sn-tour-spot" aria-hidden style={{ top: rect.top - PAD, left: rect.left - PAD, width: rect.width + PAD * 2, height: rect.height + PAD * 2 }} />
      )}
      <div ref={card} className="sn-tour-card" role="dialog" aria-modal="false" aria-labelledby="sn-tour-title" aria-describedby="sn-tour-body" tabIndex={-1} style={placeCard(rect)} onKeyDown={onKeyDown}>
        <div className="sn-tour-top">
          <span className="sn-tour-kicker">{t('tour.label')} · {t('tour.progress', { n: state.step + 1, total })}</span>
          {!isEnd && <button type="button" className="sn-tour-skip" onClick={() => send('skip')}>{t('tour.skip')}</button>}
        </div>
        <h2 id="sn-tour-title">{t(`tour.steps.${step.id}.title`)}</h2>
        <p id="sn-tour-body">{t(`tour.steps.${step.id}.body`)}</p>
        {step.action === 'ask' && <button type="button" className="sn-tour-do" onClick={() => { actedAt.current = step.doneWhen ? document.querySelectorAll(step.doneWhen).length : null; lastMode.current = 'chat'; onAsk(TOUR_QUESTION) }}>{t('tour.ask')}: “{TOUR_QUESTION}”</button>}
        {step.action === 'video' && <button type="button" className="sn-tour-do" onClick={openVideo}>{t('tour.openVideo')}</button>}
        {noVideo && <p className="sn-tour-note" role="status">{t('tour.noVideo')}</p>}
        {step.doneWhen && <p className="sn-tour-note">{t('tour.waiting')}</p>}
        <div className="sn-tour-dots" aria-hidden>
          {TOUR_STEPS.map((s, i) => <i key={s.id} className={i === state.step ? 'is-on' : i < state.step ? 'is-past' : undefined} />)}
        </div>
        <div className="sn-tour-acts">
          {state.step > 0 && <button type="button" onClick={() => send('back')}>{t('tour.back')}</button>}
          {isEnd ? (
            <>
              <button type="button" onClick={() => void exitSandbox()}>{t('tour.exit')}</button>
              <button type="button" className="is-primary" onClick={() => send('next')}>{t('tour.keep')}</button>
            </>
          ) : (
            <button type="button" className="is-primary" onClick={() => send('next')}>{t('tour.next')}</button>
          )}
        </div>
      </div>
    </>
  )
}
