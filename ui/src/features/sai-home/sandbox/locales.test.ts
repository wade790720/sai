import { expect, it } from 'vitest'
import en from '../../../locales/en/saiSandbox.json'
import zh from '../../../locales/zh-TW/saiSandbox.json'
import { TOUR_STEPS } from '../tour/machine'

const keys = (o: object, at = ''): string[] =>
  Object.entries(o).flatMap(([k, v]) => (v && typeof v === 'object' ? keys(v, `${at}${k}.`) : [`${at}${k}`])).sort()

it('saiSandbox has the same keys in en and zh-TW', () => {
  expect(keys(zh)).toEqual(keys(en))
})

it('every tour step has a title and a body', () => {
  for (const s of TOUR_STEPS) {
    expect(en.tour.steps).toHaveProperty(`${s.id}.title`)
    expect(en.tour.steps).toHaveProperty(`${s.id}.body`)
  }
})
