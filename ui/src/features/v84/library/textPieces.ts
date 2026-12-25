import { useEffect } from 'react'

/**
 * The longest run of text the browser lays out in one go. Its work grows with the square of the run
 * when Chinese, Latin and spaces mix: 180,000 characters in one paragraph stop the page for over 25 seconds.
 */
export const PIECE = 5000
/** Best place first. The one before the last keeps together what shows as one character, such as a letter with its accent, a flag or a family emoji. */
const CUTS = ['(?<=\\n)', '(?<=[。！？]|[.!?]\\s)', '(?<=\\s)', '(?<!\\u200d)(?![\\u200d\\p{M}\\p{Emoji_Modifier}\\u{e0020}-\\u{e007f}])(?<!\\p{RI}(?=\\p{RI}))', '']
const PIECES = new RegExp(CUTS.map((cut) => `[^]{1,${PIECE}}${cut}`).join('|'), 'gu')

/** Cut after a line end, or else after a sentence, or else after a space. The page starts a new line at each cut. */
export const piecesOf = (text: string): string[] => text.match(PIECES) ?? []

const STARTS_BLANK = /^[ \t\r\n\f]/
const ENDS_BLANK = /[ \t\r\n\f]$/
/** Whether the page shows the line ends and spaces of the text as they are. In a Markdown paragraph a line end shows as a space. */
const keepsBlanks = (el: Element) => getComputedStyle(el).whiteSpace.startsWith('pre')

/** The browser copies the border between two `.lpiece` as a line end, without the space on either side of it. The copy gets what the text has there. */
function copyWithoutCuts(e: ClipboardEvent) {
  const selection = window.getSelection()
  if (e.defaultPrevented || !selection?.rangeCount) return
  const { anchorNode, anchorOffset, focusNode, focusOffset } = selection
  const range = selection.getRangeAt(0).cloneRange()
  const cuts = [...document.querySelectorAll('.lpiece + .lpiece')].filter((next) =>
    selection.containsNode(next, true) && range.comparePoint(next, 0) === 0 && !(next.previousElementSibling?.textContent?.endsWith('\n') && keepsBlanks(next)))
  if (!cuts.length || !anchorNode || !focusNode) return
  let text = ''
  let blank = false
  const add = (part: Range, afterCut: boolean) => {
    selection.removeAllRanges()
    selection.addRange(part)
    const shown = String(selection)
    const whole = String(part)
    if (afterCut && (blank || STARTS_BLANK.test(whole)) && !ENDS_BLANK.test(text) && !STARTS_BLANK.test(shown)) text += ' '
    text += shown
    blank = ENDS_BLANK.test(whole)
  }
  const part = range.cloneRange()
  for (const [i, next] of cuts.entries()) {
    const before = next.previousElementSibling!
    part.setEnd(before, before.childNodes.length)
    add(part, i > 0)
    part.setStart(next, 0)
  }
  part.setEnd(range.endContainer, range.endOffset)
  add(part, true)
  selection.setBaseAndExtent(anchorNode, anchorOffset, focusNode, focusOffset)
  e.clipboardData?.setData('text/plain', text)
  e.preventDefault()
}

/** On the document, because a selection can start and end outside the text. The first listener answers for all. */
export function useCopyWithoutCuts() {
  useEffect(() => {
    // A function of its own for each text: the browser keeps a shared one once, and the first text to leave would take it away.
    const copy = (e: ClipboardEvent) => copyWithoutCuts(e)
    document.addEventListener('copy', copy)
    return () => document.removeEventListener('copy', copy)
  }, [])
}
