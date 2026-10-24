import type { NextMode } from '../shell/Dock'

/** The demo provider answers this question with recalled highlights (coordinated with sai/sandbox). */
export const TOUR_QUESTION = 'What did I note about pricing?'

export type TourStep = {
  id: string
  /** Where the spotlight goes; none = a centered card. */
  target?: string
  /** The mode the step opens when it starts. */
  mode?: NextMode
  /** The step moves on by itself once this appears (the person did the action). Next always works too. */
  doneWhen?: string
  /** A button on the card that does the step's action for the person. */
  action?: 'ask' | 'video'
}

export const TOUR_STEPS: TourStep[] = [
  { id: 'orbit', mode: 'home', target: '.sn-core-canvas' },
  { id: 'ask', mode: 'home', target: '.sn-composer', action: 'ask', doneWhen: '.sn-chat-turn' },
  { id: 'highlight', mode: 'chat', target: '.sn-chat-stream', doneWhen: '.sn-hl-pins .pin' },
  { id: 'used', mode: 'chat', target: '.sn-chat-used-toggle.is-hl' },
  { id: 'knowledge', mode: 'knowledge', target: '.k2-viewport' },
  { id: 'daily', mode: 'home', target: '.sn-d-island' },
  { id: 'review', mode: 'home', target: '.sn-d-island', doneWhen: '.sn-d-journal' },
  { id: 'profile', mode: 'profile', target: '.sn-d-p-grid' },
  { id: 'video', target: '.sn-v', action: 'video' },
  { id: 'skills', mode: 'skills', target: '.sn-s' },
  { id: 'growth', mode: 'growth', target: '.sn-g' },
  { id: 'end' },
]

export type TourState = { step: number; done: boolean }
export type TourEvent = 'next' | 'back' | 'skip' | 'restart'

const LAST = TOUR_STEPS.length - 1

export function tourReducer(s: TourState, e: TourEvent): TourState {
  switch (e) {
    case 'next': return s.step >= LAST ? { step: LAST, done: true } : { step: s.step + 1, done: false }
    case 'back': return { step: Math.max(0, s.step - 1), done: false }
    case 'skip': return { ...s, done: true }
    case 'restart': return { step: 0, done: false }
  }
}

const KEY = 'sai.sandbox.tour'

/** The saved step, so a reload resumes where the person was. */
export function loadTour(): TourState {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? 'null') as Partial<TourState> | null
    const step = Number(v?.step)
    return { step: Number.isInteger(step) && step >= 0 && step <= LAST ? step : 0, done: v?.done === true }
  } catch {
    return { step: 0, done: false }
  }
}

export function saveTour(s: TourState): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(s))
  } catch {
    /* storage blocked: the tour starts over next visit */
  }
}

export function clearTour(): void {
  try {
    localStorage.removeItem(KEY)
  } catch {
    /* nothing saved */
  }
}
