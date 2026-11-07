import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation } from 'react-router-dom'
import { failureKey, runtimeDeleteTranscript, runtimeTranscript, type Transcript, type VideoAnchor } from '../../../lib/runtimeApi'
import { followElement, followRange, locateQuote, quoteHash, rangeFor, textOffset } from '../highlight/anchor'
import { useHighlights } from '../highlight/HighlightStore'
import { MARK, paint, paintMarks, type HlName } from '../highlight/paint'
import { StickyEditor, type PendingHighlight } from '../highlight/Sticky'
import { useToast } from '../shell/Toast'
import { currentLineIndex, fmtTime, videoHighlights, videoTitle, youtubeWatchUrl } from './model'
import { loadYouTubeApi, PLAYER_HOST, PLAYING, type YTPlayer } from './youtube'
import '../highlight/highlight.css'
import './video.css'

/** SPEC excerpt.fields: a quote is the short passage only. */
const QUOTE_MAX = 500

type Selected = PendingHighlight & { range: Range; line: number }

/** The transcript list: its reflow (resize, wrap, new lines) moves a note's line. */
const LIST = '.x-lines'

/**
 * The in-Sai video page (decision G2, SPEC capture_surface.video_page):
 * the official YouTube player, the person-sent transcript beside it, and the
 * person's highlights of this video on the transcript and on a timeline.
 * Keyed by video id by the page, so another video starts from a clean state.
 */
export function VideoView({ videoId, t: startAt }: { videoId: string; t: number }) {
  const { t } = useTranslation('saiVideo')
  const toast = useToast()
  const { items, view, landed } = useHighlights()
  const location = useLocation()
  const seekNonce = (location.state as { seek?: number } | null)?.seek

  // ── Player ──
  const hostRef = useRef<HTMLDivElement>(null)
  const playerRef = useRef<YTPlayer | null>(null)
  const [player, setPlayer] = useState<'loading' | 'ready' | 'blocked'>('loading')
  const [time, setTime] = useState(startAt)
  const [duration, setDuration] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [playerTitle, setPlayerTitle] = useState('')
  const startRef = useRef(startAt)
  useEffect(() => { startRef.current = startAt })

  useEffect(() => {
    let alive = true
    let made: YTPlayer | null = null
    const host = hostRef.current
    loadYouTubeApi().then((YT) => {
      if (!alive || !host) return
      // The API replaces this element with its iframe; React never owns it.
      const el = document.createElement('div')
      host.replaceChildren(el)
      made = new YT.Player(el, {
        host: PLAYER_HOST,
        videoId,
        width: '100%',
        height: '100%',
        playerVars: { start: Math.floor(startRef.current), rel: 0, playsinline: 1, origin: window.location.origin },
        events: {
          onReady: (e) => {
            if (!alive) return
            playerRef.current = e.target
            setDuration(e.target.getDuration() || 0)
            try { setPlayerTitle(e.target.getVideoData?.().title ?? '') } catch { /* no title: keep the fallback */ }
            setPlayer('ready')
          },
          onStateChange: (e) => {
            if (!alive) return
            setPlaying(e.data === PLAYING)
            setTime(e.target.getCurrentTime())
            const d = e.target.getDuration()
            if (d) setDuration(d)
          },
          // 101/150: the owner refuses embedding. Other codes (removed, private, bad id) end the same way: say so, offer YouTube.
          onError: () => { if (alive) setPlayer('blocked') },
        },
      })
    }, () => { if (alive) setPlayer('blocked') })
    return () => {
      alive = false
      playerRef.current = null
      try { made?.destroy() } catch { /* the iframe may already be gone */ }
      host?.replaceChildren()
    }
  }, [videoId])

  // A new `t` (or a repeat link to the same second) seeks; the first load starts there through playerVars.
  const [seenSeek, setSeenSeek] = useState({ startAt, seekNonce })
  if (seenSeek.startAt !== startAt || seenSeek.seekNonce !== seekNonce) {
    setSeenSeek({ startAt, seekNonce })
    setTime(startAt)
  }
  useEffect(() => { playerRef.current?.seekTo(startAt, true) }, [startAt, seekNonce])

  // About four reads a second while playing, so the current line follows the voice.
  useEffect(() => {
    if (!playing) return
    const id = window.setInterval(() => { if (playerRef.current) setTime(playerRef.current.getCurrentTime()) }, 250)
    return () => window.clearInterval(id)
  }, [playing])

  const seek = useCallback((s: number) => {
    setTime(s)
    playerRef.current?.seekTo(s, true)
  }, [])

  // ── Transcript ──
  const [tr, setTr] = useState<Transcript | null | undefined>(undefined)
  // UIUX-FIX-COPY-001: the common:errors key that says why the transcript did not load.
  const [trFailed, setTrFailed] = useState<string | null>(null)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const fetchTranscript = useCallback(() => runtimeTranscript(videoId).then(setTr, (err) => setTrFailed(failureKey(err))), [videoId])
  useEffect(() => { void fetchTranscript() }, [fetchTranscript])
  const loadTranscript = () => { setTrFailed(null); void fetchTranscript() }
  const lines = useMemo(() => [...(tr?.lines ?? [])].sort((a, b) => a.t - b.t), [tr])
  const now = currentLineIndex(lines, time)

  const listRef = useRef<HTMLDivElement>(null)
  // Keep the current line in view, without moving anything outside the panel.
  useEffect(() => {
    const list = listRef.current, el = list?.querySelector<HTMLElement>(`[data-line="${now}"]`)
    if (!list || !el) return
    const top = el.offsetTop - list.offsetTop
    if (top < list.scrollTop || top + el.offsetHeight > list.scrollTop + list.clientHeight) {
      list.scrollTo({ top: top - list.clientHeight / 3, behavior: window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
    }
  }, [now, lines])

  const removeTranscript = async () => {
    try {
      await runtimeDeleteTranscript(videoId)
      setTr(null)
      setConfirmDelete(false)
      toast(t('transcript.deleted'))
    } catch {
      toast(t('transcript.deleteFailed'))
    }
  }

  // ── Highlights ──
  const mine = useMemo(() => videoHighlights(items, videoId), [items, videoId])
  const startOf = (ex: (typeof mine)[number]) => (ex.anchor as VideoAnchor).t_start
  const lineOf = useCallback((ex: (typeof mine)[number]) => {
    const at = currentLineIndex(lines, (ex.anchor as VideoAnchor).t_start)
    if (at >= 0 && locateQuote(lines[at].text, ex.quote)) return at
    return lines.findIndex((l) => locateQuote(l.text, ex.quote))
  }, [lines])

  const ranges = useRef(new Map<string, Range>())
  useLayoutEffect(() => {
    const map = new Map<string, Range>()
    const byName = new Map<HlName, Range[]>()
    for (const ex of mine) {
      const i = lineOf(ex)
      const el = i >= 0 ? listRef.current?.querySelector<HTMLElement>(`[data-tx="${i}"]`) : null
      const at = el && locateQuote(el.textContent ?? '', ex.quote)
      const r = el && at ? rangeFor(el, at.start, at.end) : null
      if (!r) continue
      map.set(ex.id, r)
      const name = MARK[ex.intent] ?? MARK.INSIGHT
      byName.set(name, [...(byName.get(name) ?? []), r])
    }
    ranges.current = map
    paintMarks(byName)
  }, [mine, lineOf, lines])

  const [pending, setPending] = useState<Selected | null>(null)
  const [editing, setEditing] = useState(false)
  useEffect(() => paint('sai-hl-pending', editing && pending ? [pending.range] : []), [editing, pending])
  useEffect(() => () => { paintMarks(new Map()); paint('sai-hl-pending', []) }, [])

  /** A selection inside one transcript line, or null. */
  const readSelection = (): Selected | null => {
    const sel = window.getSelection()
    if (!sel || sel.isCollapsed || !sel.rangeCount) return null
    const range = sel.getRangeAt(0)
    const elOf = (n: Node) => (n instanceof Element ? n : n.parentElement)
    const tx = elOf(range.startContainer)?.closest<HTMLElement>('[data-tx]')
    if (!tx || !tx.contains(range.endContainer)) return null
    const quote = sel.toString().trim()
    if (quote.length < 2) return null
    const line = Number(tx.dataset.tx)
    const at = locateQuote(tx.textContent ?? '', quote, textOffset(tx, range.startContainer, range.startOffset), textOffset(tx, range.endContainer, range.endOffset))
    if (!at) return null
    return { messageId: `line:${line}`, start: at.start, end: at.end, quote, rect: range.getBoundingClientRect(), range: range.cloneRange(), line }
  }
  const cancel = () => {
    setPending(null)
    setEditing(false)
    window.getSelection()?.removeAllRanges()
  }
  const hitTest = (x: number, y: number) => {
    for (const [id, r] of ranges.current) {
      const rects = r.getClientRects()
      for (let i = 0; i < rects.length; i++) {
        const rect = rects[i]
        if (x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom) return { id, rect, live: followRange(() => ranges.current.get(id), LIST, i) }
      }
    }
    return null
  }

  const tooLong = (pending?.quote.length ?? 0) > QUOTE_MAX
  const title = videoTitle(tr?.title, playerTitle, t('title'))
  const scale = duration || 0

  return (
    <div className="sn-v">
      <section className="sn-v-main">
        <header className="sn-v-head">
          <h1>{title}</h1>
          {tr?.channel && <span>{tr.channel}</span>}
          <a href={youtubeWatchUrl(videoId, time)} target="_blank" rel="noopener noreferrer">{t('openYoutube')} ↗</a>
        </header>
        <div className="sn-v-frame" aria-label={t('player.label')} role="region">
          <div ref={hostRef} className="sn-v-host" hidden={player === 'blocked'} />
          {player === 'loading' && <p className="sn-v-wait">{t('player.loading')}</p>}
          {player === 'blocked' && (
            <div className="sn-v-blocked" role="alert">
              <b>{t('player.blocked')}</b>
              <p>{t('player.blockedLead')}</p>
              <a href={youtubeWatchUrl(videoId, startAt)} target="_blank" rel="noopener noreferrer">{t('player.watch', { time: fmtTime(startAt) })} ↗</a>
            </div>
          )}
        </div>
        {scale > 0 && (
          <div className="sn-v-timeline" role="group" aria-label={t('timeline.label')}>
            <div className="track">
              <div className="fill" style={{ width: `${Math.min(100, (time / scale) * 100)}%` }} aria-hidden />
              {mine.map((ex) => (
                <button
                  key={ex.id}
                  type="button"
                  className={`tmark i-${ex.intent.toLowerCase()}`}
                  style={{ left: `${Math.min(100, (startOf(ex) / scale) * 100)}%` }}
                  aria-label={t('timeline.pin', { time: fmtTime(startOf(ex)), quote: ex.quote.slice(0, 60) })}
                  title={ex.note || ex.quote}
                  onClick={() => seek(startOf(ex))}
                />
              ))}
            </div>
            <span className="time">{fmtTime(time)} / {fmtTime(scale)}</span>
          </div>
        )}
      </section>

      <aside className="sn-v-sheet" aria-label={t('transcript.title')}>
        <div className="x-head">
          <span className="orb" aria-hidden />
          {t('transcript.title')}
          {tr && <em>{t('transcript.origin')}</em>}
        </div>
        {tr === undefined && !trFailed && <p className="sn-v-empty">{t('transcript.loading')}</p>}
        {trFailed && (
          <p className="sn-v-empty">{t('transcript.failed')} {t(`common:${trFailed}`)} <button type="button" className="sn-v-link" onClick={loadTranscript}>{t('transcript.retry')}</button></p>
        )}
        {tr === null && (
          <div className="sn-v-empty">
            <b>{t('transcript.emptyTitle')}</b>
            <p>{t('transcript.emptyBody')}</p>
          </div>
        )}
        {tr && (
          <>
            <div
              className="x-lines"
              ref={listRef}
              onMouseUp={() => { if (!editing) window.setTimeout(() => setPending(readSelection()), 0) }}
              onKeyUp={(e) => { if (!editing && e.shiftKey) window.setTimeout(() => setPending(readSelection()), 0) }}
              onClick={(e) => {
                if (!window.getSelection()?.isCollapsed) return
                const hit = hitTest(e.clientX, e.clientY)
                if (hit) view(hit)
              }}
              onScroll={() => { if (pending && !editing) setPending(null) }}
            >
              {lines.map((l, i) => {
                const pins = mine.filter((ex) => lineOf(ex) === i)
                return (
                  <div key={`${l.t}:${i}`} className={`x-line${i === now ? ' is-now' : ''}`} data-line={i} aria-current={i === now ? 'time' : undefined}>
                    <button type="button" className="ts" onClick={() => seek(l.t)} aria-label={t('transcript.seek', { time: fmtTime(l.t) })}>{fmtTime(l.t)}</button>
                    <span className="tx" data-tx={i}>{l.text}</span>
                    <span className="pins">
                      {pins.map((ex) => (
                        <button
                          key={ex.id}
                          type="button"
                          className={`pin i-${ex.intent.toLowerCase()}`}
                          aria-label={t('transcript.pin', { quote: ex.quote.slice(0, 60) })}
                          onClick={(e) => { seek(startOf(ex)); view({ id: ex.id, rect: e.currentTarget.getBoundingClientRect(), live: followElement(e.currentTarget, LIST) }) }}
                        />
                      ))}
                    </span>
                  </div>
                )
              })}
            </div>
            <div className="x-foot">
              {confirmDelete ? (
                <>
                  <span>{t('transcript.deleteAsk')}</span>
                  <button type="button" onClick={() => setConfirmDelete(false)}>{t('transcript.cancel')}</button>
                  <button type="button" className="danger" onClick={() => void removeTranscript()}>{t('transcript.deleteConfirm')}</button>
                </>
              ) : (
                <>
                  <span className="pen" aria-hidden />
                  <span>{t('transcript.hint')}</span>
                  <button type="button" onClick={() => setConfirmDelete(true)}>{t('transcript.delete')}</button>
                </>
              )}
            </div>
          </>
        )}
      </aside>

      {pending && !editing && (
        <button
          type="button"
          className="sn-hl-btn"
          style={{ left: Math.min(Math.max(12, pending.rect.left + pending.rect.width / 2 - 66), window.innerWidth - 144), top: pending.rect.top - 10, transform: 'translateY(-100%)' }}
          disabled={tooLong}
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => setEditing(true)}
        >
          <span className="pen" aria-hidden />
          {tooLong ? t('saiHighlight:button.tooLong') : t('saiHighlight:button.highlight')}
        </button>
      )}
      {pending && editing && (
        <StickyEditor
          pending={pending}
          live={followRange(() => pending.range, LIST)}
          source={title}
          refused={t('transcript.refused')}
          anchor={async (): Promise<VideoAnchor> => ({
            kind: 'video',
            source_ref: `youtube:${videoId}`,
            t_start: lines[pending.line].t,
            ...(lines[pending.line + 1] ? { t_end: lines[pending.line + 1].t } : {}),
            quote_hash: await quoteHash(pending.quote),
          })}
          onCancel={cancel}
          onSaved={(ex, from) => {
            cancel()
            landed(ex, from)
          }}
        />
      )}
    </div>
  )
}
