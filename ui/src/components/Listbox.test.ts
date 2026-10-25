import { describe, expect, it } from 'vitest'
import { placePop } from './Listbox'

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
    // Right half: the list ends at the trigger's right edge.
    expect(placePop(rect(850, 880, 230), 1440, 900, 'up', 340)).toMatchObject({ left: 1110 - 340, width: 340 })
    // A list wider than the screen is clamped to the margins.
    expect(placePop(rect(100, 10, 100), 300, 900, 'down', 500)).toMatchObject({ left: 8, width: 284 })
  })
})
