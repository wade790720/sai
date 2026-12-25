import { PIECE, piecesOf, useCopyWithoutCuts } from './textPieces'

/** Text in pieces the browser can lay out. The ones off the screen wait until they come near (library.css). */
export function Pieces({ text }: { text: string }) {
  return text.length > PIECE ? piecesOf(text).map((piece, i) => <span key={i} className="lpiece">{piece}</span>) : text
}

/** Text with its own spaces and line ends. */
export function PlainText({ text, className = 'lplain' }: { text: string; className?: string }) {
  useCopyWithoutCuts()
  return <div className={className}><Pieces text={text} /></div>
}
