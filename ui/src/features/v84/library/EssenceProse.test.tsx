/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { describe, expect, it } from 'vitest'
import { EssenceProse } from './EssenceProse'
import { plainEssence } from './model'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

describe('EssenceProse', () => {
  it('reads a summary as paragraphs, the first as the lead, each with its marked phrase', async () => {
    const host = document.createElement('div')
    await act(async () => { createRoot(host).render(<EssenceProse text={'先選**顧客**。\n\n再把資源放在**差異**上。\n\n'} />) })
    const paragraphs = [...host.querySelectorAll('p')]
    expect(paragraphs.map((p) => p.textContent)).toEqual(['先選顧客。', '再把資源放在差異上。'])
    expect(paragraphs.map((p) => p.className)).toEqual(['ess lfirst', 'ess'])
    expect([...host.querySelectorAll('mark')].map((m) => m.textContent)).toEqual(['顧客', '差異'])
  })

  it('shows an old one-paragraph summary as it was, with no marks', async () => {
    const host = document.createElement('div')
    await act(async () => { createRoot(host).render(<EssenceProse text="一段沒有標記的舊摘要。" />) })
    expect(host.querySelectorAll('p')).toHaveLength(1)
    expect(host.querySelector('mark')).toBeNull()
  })

  it('drops the marks for a diff and keeps the paragraphs', () => {
    expect(plainEssence('a **b** c\n\n**d**')).toBe('a b c\n\nd')
  })
})
