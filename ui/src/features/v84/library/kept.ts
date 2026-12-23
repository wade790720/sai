import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'

type Kept = Record<string, unknown>

/** The list a kept value belongs to: the same claim can sit in two lists, and a new page opens before its own history entry exists. */
export const KeptScope = createContext('')

export const useKeptKey = (name: string) => `${useContext(KeptScope)}|${name}`

export const kept = (key: string): unknown => (history.state?.saiKept as Kept | undefined)?.[key]

/** Written on the page's history entry, so going back finds it, also after a reload, and a fresh visit does not. */
export function keep(key: string, value: unknown): void {
  history.replaceState({ ...history.state, saiKept: { ...history.state?.saiKept, [key]: value } }, '')
}

/** `to` is the address the link led to, known once the page is left. */
type Left = { key: string; top: number; windowHeight: number; to?: string }
const keptLeft = () => kept('left') as Left | undefined

let pressed = ''
let cameFrom = ''

/** The link being pressed, and its height on the screen. */
export function keepLeft(key: string, link: HTMLElement): void {
  pressed = link.dataset.go ?? ''
  keep('left', { key, top: link.getBoundingClientRect().top, windowHeight: innerHeight } satisfies Left)
}

/** The engine says so just before it adds the next page to the history, whatever led there. Any way but the pressed link drops the link kept earlier. */
export function leavePage(route: string, to: string): void {
  const left = keptLeft()
  if (left) keep('left', pressed === route ? { ...left, to } : undefined)
  pressed = ''
  cameFrom = ''
}

/** The engine says so on Back and Forward, with the address of the page that was showing. A link pressed just before was not followed. */
export function returnFrom(address: string): void {
  cameFrom = address
  pressed = ''
}

/** When the page's links are drawn after a return from the page a kept link opened, puts that link where it was, with the focus.
 * A page can have two lists that draw at different times: the one that holds the link ends the return. */
export function useReturnToLeft(drawn: boolean): void {
  const done = useRef(false)
  useEffect(() => {
    if (!drawn || done.current) return
    done.current = true
    const left = keptLeft()
    const returned = left?.to !== undefined && left.to === cameFrom
    const link = returned && [...document.querySelectorAll<HTMLElement>('[data-kept]')].find((el) => el.dataset.kept === left.key)
    if (!link) return
    cameFrom = ''
    const page = link.closest('.grid')
    // In a shorter window the old height can be off the screen or behind the message box.
    if (innerHeight < left.windowHeight) link.scrollIntoView({ block: 'center' })
    else if (page) page.scrollTop += link.getBoundingClientRect().top - left.top
    link.focus({ preventScroll: true })
  }, [drawn])
}

export function useKeptFlag(name: string): [boolean, (on: boolean) => void] {
  const key = useKeptKey(name)
  const [on, setOn] = useState(() => kept(key) === true)
  return [on, (next) => { keep(key, next); setOn(next) }]
}

export function useKeptText(name: string, first = ''): [string, (text: string) => void] {
  const key = useKeptKey(name)
  const [text, setText] = useState(() => String(kept(key) ?? first))
  return [text, useCallback((next: string) => { keep(key, next); setText(next) }, [key])]
}
