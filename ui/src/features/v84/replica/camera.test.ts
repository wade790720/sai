/** @vitest-environment happy-dom */
import { expect, it } from 'vitest'
import { createCamera } from './camera'

const later = (ms: number) => new Promise((r) => setTimeout(r, ms))
const host = { reducedMotion: () => false, frame: (f: FrameRequestCallback) => requestAnimationFrame(f), dead: () => false, apply: () => undefined, settled: () => undefined }

it('settles a tween that a newer one replaces, and ends where the newer one points', async () => {
  const cam = createCamera(host)
  const first = cam.tween({ x: 100, y: 0, k: 2 }, 400)
  await later(40)
  const second = cam.tween({ x: -50, y: 20, k: 1 }, 80)
  expect(await Promise.race([first.then(() => 'settled'), later(1_000).then(() => 'pending')])).toBe('settled')
  await second
  expect(cam.at).toEqual({ x: -50, y: 20, k: 1 })
  expect(cam.moving()).toBe(false)
})
