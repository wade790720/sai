import { useEffect } from 'react'

/**
 * The longest run of text the browser lays out in one go. Its work grows with the square of the run
 * when Chinese, Latin and spaces mix: 180,000 characters in one paragraph stop the page for over 25 seconds.
 */
export const PIECE = 5000
const PIECES = new RegExp(`[^]{1,${PIECE}}(?<=\\n)|[^]{1,${PIECE}}(?<=[。！？])|[^]{1,${PIECE}}`, 'gu')

/** Cut after a line end, or else after a sentence. */
export const piecesOf = (text: string): string[] => text.match(PIECES) ?? []

/** The browser copies the border between two `.lpiece` as a line end. Where the text has none there, the copy gets none. */
function copyWithoutCuts(e: ClipboardEvent) {
  const selection = window.getSelection()
  if (e.defaultPrevented || !selection?.rangeCount) return
  const { anchorNode, anchorOffset, focusNode, focusOffset } = selection
  const range = selection.getRangeAt(0).cloneRange()
  const cuts = [...document.querySelectorAll('.lpiece + .lpiece')].filter((next) =>
    selection.containsNode(next, true) && range.comparePoint(next, 0) === 0 && !next.previousElementSibling?.textContent?.endsWith('\n'))
  if (!cuts.length || !anchorNode || !focusNode) return
  let text = ''
  const add = (part: Range) => { selection.removeAllRanges(); selection.addRange(part); text += String(selection) }
  const part = range.cloneRange()
  for (const next of cuts) {
    const before = next.previousElementSibling!
    part.setEnd(before, before.childNodes.length)
    add(part)
    // Outside of plain text the browser drops a space at the end of a line.
    const space = /\s$/.exec(before.textContent ?? '')?.[0]
    if (space && !text.endsWith(space)) text += space
    part.setStart(next, 0)
  }
  part.setEnd(range.endContainer, range.endOffset)
  add(part)
  selection.setBaseAndExtent(anchorNode, anchorOffset, focusNode, focusOffset)
  e.clipboardData?.setData('text/plain', text)
  e.preventDefault()
}

/** On the document, because a selection can start and end outside the text. The first listener answers for all. */
export function useCopyWithoutCuts() {
  useEffect(() => {
    document.addEventListener('copy', copyWithoutCuts)
    return () => document.removeEventListener('copy', copyWithoutCuts)
  }, [])
}
