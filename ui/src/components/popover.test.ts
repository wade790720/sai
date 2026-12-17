import { describe, expect, it } from 'vitest'
import { closeOnShortcut, placePop } from './popover'

describe('closeOnShortcut', () => {
  const key = (init: Partial<KeyboardEvent>) => Object.assign(new Event('keydown', { cancelable: true }), init)

  it('closes the open list on Ctrl+K and Meta+K, not on a plain arrow, and lets the event go on', () => {
    const target = new EventTarget()
    let closes = 0
    let reached = 0
    const stop = closeOnShortcut(target, () => { closes += 1 })
    target.addEventListener('keydown', () => { reached += 1 })
    target.dispatchEvent(key({ key: 'ArrowDown' }))
    expect(closes).toBe(0)
    const ctrlK = key({ key: 'k', ctrlKey: true })
    target.dispatchEvent(ctrlK)
    expect(closes).toBe(1)
    expect(ctrlK.defaultPrevented).toBe(false)
    target.dispatchEvent(key({ key: 'k', metaKey: true }))
    expect(closes).toBe(2)
    expect(reached).toBe(3)
    stop()
    target.dispatchEvent(key({ key: 'k', ctrlKey: true }))
    expect(closes).toBe(2)
  })
})

const rect = (top: number, left: number, width = 200, height = 36) => ({ top, bottom: top + height, left, right: left + width, width })

describe('placePop', () => {
  it('opens down with the room below as its height', () => {
    const s = placePop(rect(100, 50), 1440, 900, 'down')
    expect(s).toMatchObject({ top: 142, bottom: 'auto', left: 50, width: 200, maxHeight: 900 - 136 - 14 })
  })

  it('opens up near the bottom edge, even when asked to open down', () => {
    const s = placePop(rect(840, 50), 1440, 900, 'down')
    expect(s).toMatchObject({ top: 'auto', bottom: 900 - 840 + 6, maxHeight: 840 - 14 })
  })

  it('keeps "up" when there is room above', () => {
    expect(placePop(rect(850, 900, 230), 1440, 900, 'up')).toMatchObject({ top: 'auto', bottom: 56 })
  })

  it('opens down from the top edge, even when asked to open up', () => {
    expect(placePop(rect(20, 50), 1440, 900, 'up')).toMatchObject({ top: 62, bottom: 'auto' })
  })

  it('grows a wide list toward the middle and keeps it inside the viewport', () => {
    expect(placePop(rect(850, 880, 230), 1440, 900, 'up', 340)).toMatchObject({ left: 1110 - 340, width: 340 })
    expect(placePop(rect(100, 10, 100), 300, 900, 'down', 500)).toMatchObject({ left: 8, width: 284 })
  })

  it('with startFirst, grows rightward while it fits and ends at the trigger\'s right edge only when it does not', () => {
    expect(placePop(rect(100, 600), 1024, 900, 'down', 300, true)).toMatchObject({ left: 600, width: 300 })
    expect(placePop(rect(100, 700), 1024, 900, 'down', 500, true)).toMatchObject({ left: 400, width: 500 })
    expect(placePop(rect(100, 100), 1024, 900, 'down', 1100, true)).toMatchObject({ left: 8, width: 1008 })
  })
})
