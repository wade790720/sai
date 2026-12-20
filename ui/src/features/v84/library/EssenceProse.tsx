/** An essence summary: paragraphs apart by a blank line, and the one phrase of each the model wrapped in **…** marked. */
export function EssenceProse({ text, dim }: { text: string; dim?: boolean }) {
  return <div className="lprose" data-testid="v85-essence-prose">
    {text.split(/\n\s*\n/).filter((p) => p.trim()).map((paragraph, i) => (
      <p key={i} className={`ess${i === 0 ? ' lfirst' : ''}${dim ? ' dim' : ''}`}>
        {paragraph.split(/\*\*(.+?)\*\*/).map((part, j) => (j % 2 ? <mark key={j}>{part}</mark> : part))}
      </p>
    ))}
  </div>
}

