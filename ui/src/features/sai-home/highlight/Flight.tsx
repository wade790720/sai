import { useEffect, useRef } from 'react'

export interface FlightState { id: string; quote: string; from: DOMRect; to: { x: number; y: number } }

const trunc = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s)

/**
 * Landing animation (ported from the V4 prototype): the saved note collapses
 * into an amber orb where it was written, then arcs with a short trail into
 * the Knowledge dock icon. The caller skips it under prefers-reduced-motion.
 */
export function Flight({ f, onDone }: { f: FlightState; onDone: () => void }) {
  const card = useRef<HTMLDivElement>(null)
  const orb = useRef<HTMLDivElement>(null)
  const ghosts = useRef<HTMLDivElement[]>([])
  const cx = f.from.left + f.from.width / 2, cy = f.from.top + f.from.height / 2
  const done = useRef(onDone)
  useEffect(() => { done.current = onDone })

  useEffect(() => {
    const dx = f.to.x - cx, dy = f.to.y - cy, dist = Math.hypot(dx, dy) || 1
    const bend = Math.min(220, dist * 0.35)
    const c = { x: dx / 2 + (-dy / dist) * bend, y: dy / 2 + (dx / dist) * bend - 60 }
    const frames = Array.from({ length: 31 }, (_, i) => {
      const t = i / 30
      const x = 2 * (1 - t) * t * c.x + t * t * dx, y = 2 * (1 - t) * t * c.y + t * t * dy
      return { transform: `translate(calc(-50% + ${x}px), calc(-50% + ${y}px)) scale(${1 - 0.5 * t})` }
    })
    const fly = { duration: 1000, delay: 750, easing: 'cubic-bezier(.45,0,.2,1)', fill: 'forwards' as FillMode }
    const anims = [
      card.current?.animate(
        [{ opacity: 1, transform: 'scale(1)' }, { opacity: 0.9, transform: 'scale(0.6)', offset: 0.5 }, { opacity: 0, transform: 'scale(0.12)' }],
        { duration: 650, easing: 'cubic-bezier(.6,0,.4,1)', fill: 'forwards' },
      ),
      orb.current?.animate(
        [{ opacity: 0, transform: 'translate(-50%,-50%) scale(0.2)' }, { opacity: 1, transform: 'translate(-50%,-50%) scale(1.8)', offset: 0.6 }, { opacity: 1, transform: 'translate(-50%,-50%) scale(1)' }],
        { duration: 500, delay: 250, easing: 'ease-out', fill: 'forwards' },
      ),
      ...ghosts.current.map((g, i) => g.animate(frames.map((fr) => ({ ...fr, opacity: 0.5 - 0.1 * i })), { ...fly, delay: fly.delay + 50 * (i + 1) })),
    ]
    const main = orb.current?.animate(frames, fly)
    if (main) main.onfinish = () => done.current()
    else done.current()
    // StrictMode mounts twice: the first run's animations must not finish and report.
    return () => {
      if (main) main.onfinish = null
      ;[main, ...anims].forEach((a) => a?.cancel())
    }
  }, [cx, cy, f.to.x, f.to.y])

  return (
    <div aria-hidden>
      <div ref={card} className="sn-fly-card" style={{ left: f.from.left, top: f.from.top, width: Math.min(f.from.width, 360) }}>"{trunc(f.quote, 140)}"</div>
      {[0, 1, 2, 3].map((i) => (
        <div key={i} ref={(el) => { if (el) ghosts.current[i] = el }} className={`sn-fly-ghost g${i}`} style={{ left: cx, top: cy }} />
      ))}
      <div ref={orb} className="sn-fly-orb" style={{ left: cx, top: cy }} />
    </div>
  )
}
