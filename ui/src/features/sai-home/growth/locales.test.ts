import { expect, it } from 'vitest'
import en from '../../../locales/en/saiGrowth.json'
import zh from '../../../locales/zh-TW/saiGrowth.json'

const keys = (o: object, at = ''): string[] =>
  Object.entries(o).flatMap(([k, v]) => (v && typeof v === 'object' ? keys(v, `${at}${k}.`) : [`${at}${k}`])).sort()

it('saiGrowth has the same keys in en and zh-TW', () => expect(keys(zh)).toEqual(keys(en)))
