/**
 * @vitest-environment happy-dom
 */
import { describe, expect, it, vi } from 'vitest'
import { onPageReturn } from './model'

function setVisibility(state: 'visible' | 'hidden') {
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state })
  document.dispatchEvent(new Event('visibilitychange'))
}

describe('onPageReturn', () => {
  it('reloads when the tab becomes visible again, not when it hides, and stops after cleanup', () => {
    const reload = vi.fn()
    const stop = onPageReturn(reload)
    setVisibility('hidden')
    expect(reload).not.toHaveBeenCalled()
    setVisibility('visible')
    expect(reload).toHaveBeenCalledTimes(1)
    stop()
    setVisibility('visible')
    expect(reload).toHaveBeenCalledTimes(1)
  })
})
