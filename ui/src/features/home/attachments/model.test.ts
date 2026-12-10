import { describe, expect, it } from 'vitest'
import { approvedRoutes, displayName, routeChanged, routeKey, routeName } from './model'

describe('displayName', () => {
  it('drops C0 controls and DEL, and keeps every other character', () => {
    for (let code = 0; code <= 0xff; code += 1) {
      const c = String.fromCharCode(code)
      const control = code <= 0x1f || code === 0x7f
      const separator = c === '/' || c === '\\'
      expect(displayName(`a${c}b`), `U+${code.toString(16)}`).toBe(control ? 'ab' : separator ? 'b' : `a${c}b`)
    }
    expect(displayName('照片\u0000😀.png')).toBe('照片😀.png')
  })

  it('keeps the last path part only', () => {
    expect(displayName('C:\\Users\\me\\notes.txt')).toBe('notes.txt')
  })
})

describe('routeName', () => {
  it('names the provider alone when the model is the provider default', () => {
    expect(routeName({ provider: 'codex_subscription', model: '' })).toBe('codex_subscription')
    expect(routeName({ provider: 'groq', model: 'qwen/qwen3.8-27b' })).toBe('groq · qwen/qwen3.8-27b')
  })
})

describe('approvedRoutes', () => {
  it('sends only the routes ticked one by one, in route order', () => {
    const codex = { provider: 'codex_subscription', model: '', egress_host: 'chatgpt.com' }
    const groq = { provider: 'groq', model: 'qwen/qwen3.8-27b', egress_host: 'api.groq.com' }
    const qwen = { provider: 'qwen', model: 'qwen3-vl-plus', egress_host: 'dashscope.aliyuncs.com' }
    const routes = [codex, groq, qwen]
    expect(approvedRoutes(routes, new Set([routeKey(qwen), routeKey(codex)]))).toEqual([codex, qwen])
    expect(approvedRoutes(routes, new Set([routeKey({ ...groq, egress_host: 'other.example' })]))).toEqual([])
  })

  it('calls a route changed only when it replaces an earlier approval of the same provider', () => {
    const prim = { provider: 'local', model: 'a', egress_host: '127.0.0.1' }
    const back = { provider: 'local', model: 'b', egress_host: '127.0.0.1' }
    expect(routeChanged([prim, back], new Set([routeKey(prim)]))).toBe(false)
    expect(routeChanged([prim, back], new Set([routeKey(prim), 'local|old|127.0.0.1']))).toBe(true)
    expect(routeChanged([prim], new Set())).toBe(false)
  })
})
