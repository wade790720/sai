import { expect, it } from 'vitest'
import enChat from '../../locales/en/saiChat.json'
import enHighlight from '../../locales/en/saiHighlight.json'
import enSetup from '../../locales/en/saiSetup.json'
import enShell from '../../locales/en/saiShell.json'
import zhChat from '../../locales/zh-TW/saiChat.json'
import zhHighlight from '../../locales/zh-TW/saiHighlight.json'
import zhSetup from '../../locales/zh-TW/saiSetup.json'
import zhShell from '../../locales/zh-TW/saiShell.json'

const keys = (o: object, at = ''): string[] =>
  Object.entries(o).flatMap(([k, v]) => (v && typeof v === 'object' ? keys(v, `${at}${k}.`) : [`${at}${k}`])).sort()

it.each([
  ['saiChat', zhChat, enChat],
  ['saiShell', zhShell, enShell],
  ['saiSetup', zhSetup, enSetup],
  ['saiHighlight', zhHighlight, enHighlight],
] as const)('%s has the same keys in en and zh-TW', (_, zh, en) => expect(keys(zh)).toEqual(keys(en)))
