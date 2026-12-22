/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import '../../i18n'
import * as api from '../../lib/runtimeApi'
import { ClaimEvidence } from './ResearchEvidence'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const run = { research_run_id: 'r1', state: 'COMPLETED', request: 'q', limitations: [], sources: [],
  claims: [{ claim: 'MOCK claim', status: 'SUPPORTED' }] } as unknown as api.ResearchSummary
const preview = { wording: 'MOCK claim', status: 'SUPPORTED', edited: false, can_save: true, provenance: { origin: 'MODEL_DERIVED' },
  supporting: [], challenging: [], unresolved: [], limitations: [], reasons: [] } as unknown as api.ResearchClaimPreview

let root: Root
let host: HTMLElement
const button = (label: string) => [...document.querySelectorAll('button')].find((b) => b.textContent === label)!
const press = (label: string) => act(async () => { button(label).click() })
const alert = () => document.querySelector('[role="alert"]')

beforeEach(async () => {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.restoreAllMocks()
})

async function openProposal() {
  await act(async () => { root.render(<ClaimEvidence run={run} />) })
  await act(async () => { host.querySelector<HTMLElement>('.sai-research__claim-head')!.click() })
  await act(async () => { host.querySelector<HTMLElement>('.sai-research__propose')!.click() })
}

it('drops the error once the next preview or save works', async () => {
  const read = vi.spyOn(api, 'runtimeResearchClaimPreview').mockResolvedValue(preview)
  const save = vi.spyOn(api, 'runtimeResearchClaimPropose').mockRejectedValueOnce(new TypeError('Failed to fetch'))
  await openProposal()
  read.mockRejectedValueOnce(new TypeError('Failed to fetch'))
  await press('更新預覽')
  expect(alert()).not.toBeNull()
  await press('更新預覽')
  expect(alert()).toBeNull()

  await press('存為知識候選')
  expect(alert()).not.toBeNull()
  save.mockResolvedValue({ existing: false } as Awaited<ReturnType<typeof api.runtimeResearchClaimPropose>>)
  await press('存為知識候選')
  expect(alert()).toBeNull()
})

it('sends one save however often the button is pressed', async () => {
  vi.spyOn(api, 'runtimeResearchClaimPreview').mockResolvedValue(preview)
  const save = vi.spyOn(api, 'runtimeResearchClaimPropose').mockReturnValue(new Promise(() => undefined))
  await openProposal()
  const target = button('存為知識候選')
  await press('存為知識候選')
  await act(async () => { target.click() })
  expect(save).toHaveBeenCalledTimes(1)
  expect(target.disabled).toBe(true)
})
