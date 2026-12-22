import type { Camera, View } from './camera.ts'

/** The four zoom levels, from a page of text out to the whole star map. */
export type Level = 'doc' | 'topic' | 'district' | 'city'
const ORDER: Level[] = ['doc', 'topic', 'district', 'city']

export interface TransitionHost {
  level(): Level
  setLevel(lv: Level): void
  views: { doc: HTMLElement; topic: HTMLElement; map: HTMLElement }
  camera: Pick<Camera, 'at' | 'tween'>
  /** Camera targets: the whole map, the focused region, and the focused concept (null when there is none). */
  fitCity(): View
  fitRegion(): View
  fitTopic(): View | null
  hasTopic(): boolean
  hasRegion(): boolean
  /** Moves the region focus to the focused concept's region, when a concept is focused. */
  focusTopicRegion(): void
  /** The element of the open document that the concept page grows out of. */
  topicAnchor(): Element | null
  /** True when the map restarts on `lv` and this engine must not draw it. */
  restart(lv: Level): boolean
  enteringRegion(): void
  draw(): void
  drawTopic(): void
  applyCamera(): void
  /** A transition ended, or was not needed. */
  settled(): void
  /** Resolves after `ms`, and never once the engine is destroyed. */
  sleep(ms: number): Promise<void>
  dead(): boolean
}

export type Transition = ReturnType<typeof createTransition>

function enter(v: HTMLElement, from?: string) {
  v.style.transition = 'none'
  v.style.transform = from || 'none'
  v.style.opacity = '0'
  // A layout read, so the transition starts from `from`.
  v.getBoundingClientRect()
  v.style.transition = ''
  v.style.transform = 'none'
  v.style.opacity = '1'
  v.style.pointerEvents = 'auto'
  v.inert = false
}

function leave(v: HTMLElement, to?: string, origin?: string) {
  v.style.transformOrigin = origin || '50% 45%'
  v.style.transform = to || 'none'
  v.style.opacity = '0'
  v.style.pointerEvents = 'none'
  v.inert = true
}

function originOf(e: Element | null, v: HTMLElement) {
  if (!e) return '50% 40%'
  const r = e.getBoundingClientRect(), q = v.getBoundingClientRect()
  return `${r.left + r.width / 2 - q.left}px ${r.top + Math.min(r.height, 40) / 2 - q.top}px`
}

/** Level changes, one at a time: the only place that knows whether one is running. */
export function createTransition(h: TransitionHost) {
  const { doc, topic, map } = h.views, cam = h.camera
  let busy = false

  /** One step between neighbouring levels. In a change of two steps each runs faster. */
  async function step(a: Level, b: Level, fast: boolean) {
    const T = fast ? .6 : 1
    if (a === 'doc' && b === 'topic') {
      h.focusTopicRegion()
      const o = originOf(h.topicAnchor(), doc)
      leave(doc, 'scale(.9)', o)
      h.drawTopic()
      topic.style.transformOrigin = o
      enter(topic, 'scale(1.06)')
      h.setLevel('topic'); h.draw()
      await h.sleep(650 * T)
    } else if (a === 'topic' && b === 'district') {
      h.focusTopicRegion()
      leave(topic, 'scale(.5)')
      Object.assign(cam.at, h.fitTopic() ?? h.fitRegion())
      h.setLevel('district'); h.draw()
      h.applyCamera()
      enter(map, 'none')
      await cam.tween(h.fitRegion(), 1150 * T)
    } else if (a === 'district' && b === 'city') {
      h.setLevel('city'); h.draw()
      await cam.tween(h.fitCity(), 950 * T)
    } else if (a === 'city' && b === 'district') {
      h.setLevel('district'); h.draw()
      await cam.tween(h.fitRegion(), 950 * T)
    } else if (a === 'district' && b === 'topic') {
      const zoom = cam.tween(h.fitTopic()!, 800 * T)
      await h.sleep(430 * T)
      leave(map, 'none')
      h.drawTopic()
      topic.style.transformOrigin = '50% 45%'
      enter(topic, 'scale(.86)')
      h.setLevel('topic'); h.draw()
      await zoom
    } else if (a === 'topic' && b === 'doc') {
      leave(topic, 'scale(1.06)')
      enter(doc, 'scale(.92)')
      h.setLevel('doc'); h.draw()
      await h.sleep(620 * T)
    }
  }

  return {
    busy: () => busy,
    /** Resolves once no level change is running, or after about 2 s. */
    async idle() {
      let n = 0
      while (busy && !h.dead() && n++ < 70) await new Promise((r) => setTimeout(r, 30))
    },
    /** Runs `task` now, or once the level change that is running has ended. Map gestures that move the camera go through here, so they cannot cut into a change. */
    whenIdle(task: () => void) {
      if (!busy) task()
      else void this.idle().then(() => { if (!h.dead()) task() })
    },
    /** Changes the level. A call during another change does nothing: wait for `idle` first. */
    async go(lv: Level) {
      if (lv === 'topic' && !h.hasTopic()) lv = 'city'
      else if (lv === 'district' && !h.hasRegion()) lv = 'city'
      if (busy || lv === h.level()) return
      if (h.level() === 'doc' && h.restart(lv)) return
      busy = true
      if (lv === 'district') h.enteringRegion()
      try {
        const a = ORDER.indexOf(h.level()), b = ORDER.indexOf(lv)
        if (a >= 2 && b === 0) {
          leave(map, 'scale(1.04)')
          enter(doc, 'scale(.92)')
          h.setLevel('doc'); h.draw()
          await h.sleep(620)
        } else if (b - a >= 2) {
          leave(a === 0 ? doc : topic, 'scale(.94)')
          h.setLevel(lv); h.draw()
          Object.assign(cam.at, lv === 'city' ? h.fitCity() : h.fitRegion())
          h.applyCamera()
          enter(map, 'scale(1.04)')
          await h.sleep(650)
        } else {
          const dir = b > a ? 1 : -1
          for (let i = a; i !== b; i += dir) await step(ORDER[i], ORDER[i + dir], Math.abs(b - a) > 1)
        }
      } finally {
        busy = false
        h.settled()
      }
    },
  }
}
