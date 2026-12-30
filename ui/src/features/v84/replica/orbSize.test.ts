/** @vitest-environment happy-dom */
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

let frames: FrameRequestCallback[]
let resized: (() => void)[]
let root: HTMLElement, reads: number, width: number

/** One drawing round, as requestAnimationFrame gives it. */
const frame = (now: number) => { const due = frames; frames = []; due.forEach((step) => step(now)) }
const dot = () => root.querySelector<HTMLElement>('.dot')!.style.transform
const farthest = () => Math.max(...Array.from({ length: 200 }, (_, i) => { frame(i * 100); return Math.abs(Number.parseFloat(dot().slice('translate('.length))) }))

beforeEach(async () => {
  frames = []; resized = []; reads = 0; width = 30
  vi.stubGlobal('ResizeObserver', class {
    targets: Element[] = []
    constructor(told: (entries: { target: Element }[]) => void) { resized.push(() => told(this.targets.map((target) => ({ target })))) }
    observe(target: Element) { this.targets.push(target) }
    unobserve(target: Element) { this.targets = this.targets.filter((x) => x !== target) }
    disconnect() { this.targets = [] }
  })
  vi.resetModules() // the module keeps one ResizeObserver, and each test has its own
  const { createOrb, orbHTML } = await import('./orb')
  root = document.createElement('div')
  root.innerHTML = `<div id="map"><svg><defs></defs></svg></div><p id="pstat"></p>${orbHTML('')}`
  Object.defineProperty(root.querySelector('.orbx'), 'clientWidth', { configurable: true, get: () => { reads++; return width } })
  document.body.append(root)
  const orb = createOrb({ root, stateText: (s) => s, reducedMotion: () => false, mapShown: () => false, frame: (step) => frames.push(step) })
  orb.set('think')
})
afterEach(() => { root.remove(); vi.unstubAllGlobals() })

it('ten seconds of a moving orb read its width once, and once more after its size changed', () => {
  for (let i = 0; i < 600; i++) frame(i * 16.7)
  expect(reads).toBe(1)
  const small = farthest()
  width = 60
  resized.forEach((tell) => tell())
  expect(farthest()).toBeCloseTo(small * 2, 0)
  expect(reads).toBe(2)
})

it('an orb that was hidden when it was first drawn moves once it shows', () => {
  width = 0
  frame(0)
  expect(dot()).toBe('')
  width = 30
  resized.forEach((tell) => tell())
  frame(100)
  expect(dot()).not.toBe('')
})
