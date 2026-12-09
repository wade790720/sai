import { expect, it } from 'vitest'
import { focusAfter, moveFocus, reviewKey } from './review'

it('maps the shortcut keys and ignores typing and modifier keys', () => {
  const at = (tagName: string, type = '') => ({ tagName, type, isContentEditable: false }) as unknown as EventTarget
  expect(['ArrowUp', 'ArrowDown', 'y', 'Y', 'n', 'N', 'e', 'E', 'x'].map((key) => reviewKey({ key })))
    .toEqual(['up', 'down', 'confirm', 'confirm', 'reject', 'reject', 'rewrite', 'rewrite', null])
  expect(reviewKey({ key: 'y', ctrlKey: true })).toBeNull()
  expect(reviewKey({ key: 'y', metaKey: true })).toBeNull()
  expect(reviewKey({ key: 'y', target: at('TEXTAREA') })).toBeNull()
  expect(reviewKey({ key: 'y', target: at('INPUT', 'text') })).toBeNull()
  expect(reviewKey({ key: 'y', target: at('INPUT', 'checkbox') })).toBe('confirm')
  expect(reviewKey({ key: 'n', target: at('BUTTON') })).toBe('reject')
})

it('moves focus inside the list', () => {
  const ids = ['a', 'b', 'c']
  expect(moveFocus(ids, 'b', 1)).toBe('c')
  expect(moveFocus(ids, 'c', 1)).toBe('c')
  expect(moveFocus(ids, 'a', -1)).toBe('a')
  expect(moveFocus(ids, null, 1)).toBe('a')
  expect(moveFocus(ids, 'gone', -1)).toBe('a')
  expect(moveFocus([], 'a', 1)).toBeNull()
})

it('after an action, focus goes to the item that took its place', () => {
  expect(focusAfter(['a', 'b', 'c'], ['a', 'c'], 'b')).toBe('c')
  expect(focusAfter(['a', 'b', 'c'], ['a', 'b'], 'c')).toBe('b')
  expect(focusAfter(['a'], [], 'a')).toBeNull()
})
