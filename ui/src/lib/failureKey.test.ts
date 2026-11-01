import { describe, expect, it } from 'vitest'
import en from '../locales/en/common.json'
import zh from '../locales/zh-TW/common.json'
import { RuntimeHttpError, failureKey } from './runtimeApi'

// UIUX-FIX-COPY-001 (audit C-2): an HTTP answer is not "unreachable".
describe('failureKey', () => {
  it('names what went wrong', () => {
    expect(failureKey(new TypeError('Failed to fetch'))).toBe('errors.unreachable')
    expect(failureKey(new RuntimeHttpError(403, 'forbidden_origin'))).toBe('errors.forbidden')
    expect(failureKey(new RuntimeHttpError(404, null))).toBe('errors.notFound')
    expect(failureKey(new RuntimeHttpError(500, null))).toBe('errors.failed')
  })
  it('every key has zh-TW and en copy', () => {
    for (const k of ['unreachable', 'forbidden', 'notFound', 'failed'] as const) {
      expect(zh.errors[k]).toBeTruthy()
      expect(en.errors[k]).toBeTruthy()
    }
  })
})
