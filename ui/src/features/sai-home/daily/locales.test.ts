import { expect, it } from 'vitest'
import en from '../../../locales/en/saiDaily.json'
import zh from '../../../locales/zh-TW/saiDaily.json'

const keys = (o: object, at = ''): string[] =>
  Object.entries(o).flatMap(([k, v]) => (v && typeof v === 'object' ? keys(v, `${at}${k}.`) : [`${at}${k}`])).sort()

it('saiDaily has the same keys in en and zh-TW', () => expect(keys(zh)).toEqual(keys(en)))
