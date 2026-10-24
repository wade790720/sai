import { expect, it } from 'vitest'
import enChat from '../../../locales/en/saiChat.json'
import enShell from '../../../locales/en/saiShell.json'
import en from '../../../locales/en/saiSkills.json'
import zhChat from '../../../locales/zh-TW/saiChat.json'
import zhShell from '../../../locales/zh-TW/saiShell.json'
import zh from '../../../locales/zh-TW/saiSkills.json'
import { KNOWN_ERRORS } from './model'

const keys = (o: object, at = ''): string[] =>
  Object.entries(o).flatMap(([k, v]) => (v && typeof v === 'object' ? keys(v, `${at}${k}.`) : [`${at}${k}`])).sort()

it('saiSkills, saiChat and saiShell have the same keys in en and zh-TW', () => {
  expect(keys(zh)).toEqual(keys(en))
  expect(keys(zhChat)).toEqual(keys(enChat))
  expect(keys(zhShell)).toEqual(keys(enShell))
})

it('every known runtime error code has its own sentence', () => {
  for (const code of KNOWN_ERRORS) expect(en.errors).toHaveProperty(code)
})
