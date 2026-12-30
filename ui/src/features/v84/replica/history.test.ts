/** @vitest-environment happy-dom */
import { expect, it } from 'vitest'
import { createTrail } from './history'
import type { Snapshot } from './routes'

it('the page of a typed address is drawn with the very entry the history holds, so a wrong address right after it adds no page', () => {
  const page = (doc: string) => ({ kind: 'doc', doc }) as Snapshot
  const trail = createTrail({ url: (s) => `#/${s.kind === 'doc' ? s.doc : ''}`, known: (s) => s, portable: (s) => s })
  trail.start(page('lib'))
  const typed = trail.popped(null, () => page('settings'), trail.current())
  expect(typed).toEqual(trail.current())
})
