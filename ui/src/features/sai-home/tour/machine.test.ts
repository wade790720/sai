import { beforeEach, expect, it, vi } from 'vitest'
import { clearTour, loadTour, saveTour, TOUR_STEPS, tourReducer } from './machine'

const LAST = TOUR_STEPS.length - 1

const store = new Map<string, string>()
vi.stubGlobal('localStorage', {
  getItem: (k: string) => store.get(k) ?? null,
  setItem: (k: string, v: string) => void store.set(k, String(v)),
  removeItem: (k: string) => void store.delete(k),
})

beforeEach(() => store.clear())

it('has the 12 steps of the M7 tour', () => {
  expect(TOUR_STEPS).toHaveLength(12)
})

it('next and back move one step and stay in range', () => {
  expect(tourReducer({ step: 0, done: false }, 'next')).toEqual({ step: 1, done: false })
  expect(tourReducer({ step: 3, done: false }, 'back')).toEqual({ step: 2, done: false })
  expect(tourReducer({ step: 0, done: false }, 'back')).toEqual({ step: 0, done: false })
  expect(tourReducer({ step: LAST, done: false }, 'next')).toEqual({ step: LAST, done: true })
})

it('skip ends the tour where it is; restart goes to the first step', () => {
  expect(tourReducer({ step: 4, done: false }, 'skip')).toEqual({ step: 4, done: true })
  expect(tourReducer({ step: 4, done: true }, 'restart')).toEqual({ step: 0, done: false })
})

it('resumes the saved step and ignores a broken one', () => {
  expect(loadTour()).toEqual({ step: 0, done: false })
  saveTour({ step: 5, done: false })
  expect(loadTour()).toEqual({ step: 5, done: false })
  localStorage.setItem('sai.sandbox.tour', JSON.stringify({ step: 99, done: 'yes' }))
  expect(loadTour()).toEqual({ step: 0, done: false })
  localStorage.setItem('sai.sandbox.tour', '{not json')
  expect(loadTour()).toEqual({ step: 0, done: false })
  saveTour({ step: 2, done: true })
  clearTour()
  expect(loadTour()).toEqual({ step: 0, done: false })
})
