/** Where the map looks: the world point at the centre of the frame, and the zoom. */
export interface View { x: number; y: number; k: number }

export interface CameraHost {
  reducedMotion(): boolean
  /** A requestAnimationFrame that stops when the engine is destroyed. */
  frame(step: FrameRequestCallback): number
  dead(): boolean
  /** Draws the map at the current view. */
  apply(): void
  /** A tween reached its target. */
  settled(): void
}

export type Camera = ReturnType<typeof createCamera>

export function createCamera(host: CameraHost) {
  const at: View = { x: 0, y: 0, k: 1 }
  let raf = 0, moving = false, settle: (() => void) | null = null
  return {
    /** The live view. A drag writes x and y; call the host's `apply` after a write. */
    at,
    moving: () => moving,
    /** Moves the view to `to` in `dur` ms, zooming on a log scale so the speed looks even. A new tween replaces the one running, whose promise settles at once. */
    tween(to: View, dur: number): Promise<void> {
      if (host.reducedMotion()) dur = 1
      cancelAnimationFrame(raf)
      // The cancelled frame was the only thing that would settle the tween before this one, and a level change may be awaiting it.
      settle?.()
      moving = true
      return new Promise((done) => {
        settle = done
        const from = { ...at }, t0 = performance.now(), lk0 = Math.log(from.k), lk1 = Math.log(to.k)
        const step = (now: number) => {
          if (host.dead()) return
          const p = Math.min(1, (now - t0) / dur), e = p < .5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2
          at.x = from.x + (to.x - from.x) * e
          at.y = from.y + (to.y - from.y) * e
          at.k = Math.exp(lk0 + (lk1 - lk0) * e)
          host.apply()
          if (p < 1) raf = host.frame(step)
          else { moving = false; settle = null; done(); host.settled() }
        }
        raf = host.frame(step)
      })
    },
  }
}
