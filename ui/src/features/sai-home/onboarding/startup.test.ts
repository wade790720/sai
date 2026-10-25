import { expect, it, vi } from 'vitest'
import { ensureThenStatus } from './startup'

const deps = (over: Partial<Parameters<typeof ensureThenStatus>[0]> = {}) => ({
  dev: true,
  sandbox: false,
  ensure: vi.fn().mockResolvedValue({ ok: false, runtime: { detail: 'spawned' } }),
  status: vi.fn().mockRejectedValueOnce(new Error('down')).mockResolvedValue({ ok: true }),
  wait: vi.fn().mockResolvedValue(undefined),
  ...over,
})

it('in dev asks the dev server once, then waits for Sai to answer', async () => {
  const d = deps()
  expect(await ensureThenStatus(d)).toBe(true)
  expect(d.ensure).toHaveBeenCalledTimes(1)
  expect(d.status).toHaveBeenCalledTimes(2)
})

it('in prod never asks', async () => {
  const d = deps({ dev: false })
  expect(await ensureThenStatus(d)).toBe(false)
  expect(d.ensure).not.toHaveBeenCalled()
  expect(d.status).not.toHaveBeenCalled()
})

it('in the sandbox never asks', async () => {
  const d = deps({ sandbox: true })
  expect(await ensureThenStatus(d)).toBe(false)
  expect(d.ensure).not.toHaveBeenCalled()
})

it('stays quiet when the server has no /__sai, and never retries ensure', async () => {
  const d = deps({ ensure: vi.fn().mockRejectedValue(new Error('ensure 404')) })
  expect(await ensureThenStatus(d)).toBe(false)
  expect(d.ensure).toHaveBeenCalledTimes(1)
  expect(d.status).not.toHaveBeenCalled()
})

it('gives up after the bounded wait', async () => {
  const d = deps({ status: vi.fn().mockRejectedValue(new Error('down')), waitMs: 3000, stepMs: 1000 })
  expect(await ensureThenStatus(d)).toBe(false)
  expect(d.ensure).toHaveBeenCalledTimes(1)
  expect(d.status).toHaveBeenCalledTimes(3)
})
