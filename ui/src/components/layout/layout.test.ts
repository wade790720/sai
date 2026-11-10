import { describe, expect, it } from 'vitest'
import { Card, DialogShell, Inset, Panel, Stack } from './index'
import { RADIUS_STEPS, SPACE_STEPS, radiusVar, spaceVar } from './space'

describe('layout space tokens (UIUX-LAYOUT-PRIMITIVES-001)', () => {
  it('maps every space step to a --sai-space-* var', () => {
    expect(spaceVar(12)).toBe('var(--sai-space-12)')
    expect(spaceVar(3)).toBe('var(--sai-space-3)')
    expect(SPACE_STEPS).toContain(96)
  })

  it('maps every radius step to a --sai-radius-* var', () => {
    expect(radiusVar(14)).toBe('var(--sai-radius-14)')
    expect(radiusVar('pill')).toBe('var(--sai-radius-pill)')
    expect(RADIUS_STEPS).toContain('round')
  })

  it('exports Stack, Inset, Card, Panel, and DialogShell', () => {
    expect(Stack).toBeTypeOf('function')
    expect(Inset).toBeTypeOf('function')
    expect(Card).toBeTypeOf('function')
    expect(Panel).toBeTypeOf('function')
    expect(DialogShell).toBeTypeOf('function')
    expect(DialogShell.Header).toBeTypeOf('function')
  })
})

