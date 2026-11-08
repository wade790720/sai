import { expect, it } from 'vitest'
import en from '../../locales/en/saiWorkspace.json'
import zh from '../../locales/zh-TW/saiWorkspace.json'
import zhShell from '../../locales/zh-TW/saiShell.json'

const leaves = (o: object, at = ''): [string, string][] =>
  Object.entries(o).flatMap(([k, v]) => (v && typeof v === 'object' ? leaves(v, `${at}${k}.`) : [[`${at}${k}`, String(v)] as [string, string]]))
const keys = (o: object) => leaves(o).map(([k]) => k).sort()

const LATIN_ALLOWED_IN_ZH = new Set<string>(['Sai'])
const shownText = (value: string) => value.replace(/\{\{.*?\}\}|<[^>]+>|\$t\(.*?\)/g, '')
const isLatinOnly = (text: string) => /[A-Za-z]/.test(text) && !/[㐀-鿿]/.test(text)

it('saiWorkspace has the same keys in en and zh-TW', () => expect(keys(zh)).toEqual(keys(en)))

it.each([['saiWorkspace', zh], ['saiShell', zhShell]] as const)('%s has no untranslated Latin-only value in zh-TW', (_, dict) => {
  const hits = leaves(dict).filter(([, v]) => isLatinOnly(shownText(v)) && !LATIN_ALLOWED_IN_ZH.has(shownText(v).trim()))
  expect(hits).toEqual([])
})
