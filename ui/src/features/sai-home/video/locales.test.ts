import { expect, it } from 'vitest'
import enV from '../../../locales/en/saiVideo.json'
import zhV from '../../../locales/zh-TW/saiVideo.json'
import enS from '../../../locales/en/saiSetup.json'
import zhS from '../../../locales/zh-TW/saiSetup.json'
import enH from '../../../locales/en/saiHighlight.json'
import zhH from '../../../locales/zh-TW/saiHighlight.json'

const keys = (o: object, at = ''): string[] =>
  Object.entries(o).flatMap(([k, v]) => (v && typeof v === 'object' ? keys(v, `${at}${k}.`) : [`${at}${k}`])).sort()

it('saiVideo, saiSetup and saiHighlight have the same keys in en and zh-TW', () => {
  expect(keys(zhV)).toEqual(keys(enV))
  expect(keys(zhS)).toEqual(keys(enS))
  expect(keys(zhH)).toEqual(keys(enH))
})
