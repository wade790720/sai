import { expect, it } from 'vitest'

// docs.json is the handbook bundle, read by developers; every other namespace is screen text.
const screens = import.meta.glob<{ default: object }>(['./*/*.json', '!./*/docs.json'], { eager: true })

const INTERNAL = /codex_subscription|codex-default|local_openai_compatible|\bJev\b|TypeSafe|TYPESAFE_API_KEY/i

const leaves = (o: object, at = ''): [string, string][] =>
  Object.entries(o).flatMap(([k, v]) => (v && typeof v === 'object' ? leaves(v, `${at}${k}.`) : [[`${at}${k}`, String(v)] as [string, string]]))

it('screen text names no provider id, model placeholder or internal service', () => {
  const hits = Object.entries(screens).flatMap(([file, mod]) =>
    leaves(mod.default).filter(([, v]) => INTERNAL.test(v)).map(([k, v]) => `${file} ${k}: ${v}`))
  expect(Object.keys(screens).length).toBeGreaterThan(10)
  expect(hits).toEqual([])
})
